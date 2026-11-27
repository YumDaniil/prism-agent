"""Global Prism switch that auto-approves confirmation-gated model actions.

Prism normally shows an inline confirmation card for every state-changing tool
call (files, skills, memory, terminal, browser).  The owner can explicitly turn
that off in Settings: while the switch is on, each Prism confirmation surface
returns "allowed" immediately, without a card, and records the tool name in the
Core journal so every automatic decision stays auditable.

The switch has a hard floor.  Irreversible actions — deleting a file or folder,
a destructive shell command (``rm -rf`` and peers), killing a process, and a
git rollback — require the inline card unless the owner separately enables the
second, off-by-default switch :func:`auto_approve_irreversible_actions_enabled`.
With only the main switch on, their answer can only name ``user_once`` or
``denied``, never ``auto``.  Reversible writes (creating or editing a file,
notifications, clipboard writes) may still skip the card.

The two switches are deliberately independent: the main one keeps the 0.1.6.5
floor, and full automatic approval is an explicit second opt-in.  Only when
both are on can an irreversible call be approved with ``auto``; it is journaled
with the irreversible reason so the decision stays auditable.

Both switches are process-global and fail-open only through these explicit
settings: with them off, every caller keeps the previous fail-closed
behaviour.  The native app sends the values to Core on connect and on every
change; Core never persists its own copy, so a restart always starts from the
UI preferences.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import threading
import time
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

logger = logging.getLogger("prism.approvals.auto")

_LOCK = threading.RLock()
_enabled = False
#: Second, off-by-default switch: the main one keeps the 0.1.6.5 hard floor.
_irreversible_enabled = False
#: Who last changed a switch (``prism-ui``, ``core``, ``test``, ...).  This is
#: audit data only: it never changes whether a call is allowed, but it lets an
#: automatic decision say "the owner's setting" instead of guessing.
_enabled_source = "core"
_journal: deque[dict[str, Any]] = deque(maxlen=500)

# Explicit runtime homes only: tests and previews must not append to a real
# installation's log tree just by exercising an approval path.
_HOME_ENV_NAMES = ("PRISM_PRIVATE_BETA_RUNTIME_HOME", "PRISM_HOME", "HERMES_HOME")

# ---------------------------------------------------------------------------
# Hard floor: actions the global switch may never auto-approve
# ---------------------------------------------------------------------------

#: Reason labels returned by :func:`irreversible_action_reason`.  They are
#: stable English keys for logs and tests, never part of the user-facing card.
IRREVERSIBLE_DELETE = "delete"
IRREVERSIBLE_DESTRUCTIVE_COMMAND = "destructive_command"
IRREVERSIBLE_PROCESS_KILL = "process_kill"
IRREVERSIBLE_GIT_ROLLBACK = "git_rollback"

IRREVERSIBLE_ACTION_KINDS = (
    IRREVERSIBLE_DELETE,
    IRREVERSIBLE_DESTRUCTIVE_COMMAND,
    IRREVERSIBLE_PROCESS_KILL,
    IRREVERSIBLE_GIT_ROLLBACK,
)

# ---------------------------------------------------------------------------
# Audit vocabulary: why an action ran without a confirmation card
# ---------------------------------------------------------------------------
#
# ``approval="auto"`` alone answers "was there a card?" but not "who decided?".
# The user's complaint — "where does auto come from for delete_file / rollback /
# notes purge?" — is exactly that gap.  Every card-free decision therefore also
# carries one of these three sources plus a human sentence:
#
# * ``user_setting`` — the owner switched auto-approval on in Prism Settings.
# * ``test_mode``    — a test/preview harness switched it on (never a person).
# * ``policy``       — a confirmation policy proved the call needs no card
#                      (read-only, allowlisted, or an explicit rule).
#
# The labels are diagnostic only.  They never grant an approval: the decision
# still comes from :func:`auto_approve_if_enabled` and its two switches.
APPROVAL_SOURCE_USER_SETTING = "user_setting"
APPROVAL_SOURCE_TEST_MODE = "test_mode"
APPROVAL_SOURCE_POLICY = "policy"
APPROVAL_SOURCES = (
    APPROVAL_SOURCE_USER_SETTING,
    APPROVAL_SOURCE_TEST_MODE,
    APPROVAL_SOURCE_POLICY,
)

APPROVAL_REASON_USER_SETTING = "включено автоодобрение действий в настройках"
APPROVAL_REASON_USER_SETTING_IRREVERSIBLE = (
    "включено полное автоодобрение необратимых действий в настройках"
)
APPROVAL_REASON_TEST_MODE = (
    "автоодобрение включено тестовым режимом, а не настройками пользователя"
)
APPROVAL_REASON_TEST_MODE_IRREVERSIBLE = (
    "тестовый режим разрешил необратимое действие без карточки"
)
APPROVAL_REASON_POLICY = "действие разрешено политикой подтверждений без карточки"

#: ``source`` values that mean "a harness flipped the switch", not the owner.
_TEST_MODE_SOURCES = frozenset({
    "test", "tests", "pytest", "harness", "selftest", "self-test", "preview",
})


@dataclass(frozen=True)
class AutoApprovalDecision:
    """One explained automatic-approval decision.

    ``allowed`` mirrors the boolean :func:`auto_approve_if_enabled` has always
    returned.  ``source``/``reason`` are present only for a card-free allow, so
    a caller can merge :meth:`result_fields` into a tool answer without ever
    turning a refusal into a consent.
    """

    allowed: bool
    source: str | None = None
    reason: str | None = None
    irreversible: str | None = None
    tool_name: str = ""

    def result_fields(self) -> dict[str, str]:
        """``approval_source`` / ``approval_reason`` for a tool result."""
        if not self.allowed or self.source not in APPROVAL_SOURCES:
            return {}
        fields = {"approval_source": self.source}
        if self.reason:
            fields["approval_reason"] = self.reason
        return fields


#: The last decision made in this execution context.  Tool results are built in
#: the same thread/context that asked for approval, so this is what lets
#: ``irreversible_approval_source()`` report the real source instead of
#: inferring "auto" from the switch values (which lied when a person pressed
#: "once" while full auto-approval happened to be on).
_LAST_DECISION: ContextVar[AutoApprovalDecision | None] = ContextVar(
    "prism_auto_approval_decision", default=None
)


def _source_kind(source: str) -> str:
    """Map a switch-change source to the user-facing audit label."""
    return (
        APPROVAL_SOURCE_TEST_MODE
        if str(source or "").strip().lower() in _TEST_MODE_SOURCES
        else APPROVAL_SOURCE_USER_SETTING
    )


def _reason_for(source: str, irreversible: str | bool | None) -> str:
    """One Russian sentence naming why the card was skipped."""
    if source == APPROVAL_SOURCE_TEST_MODE:
        return (
            APPROVAL_REASON_TEST_MODE_IRREVERSIBLE
            if irreversible
            else APPROVAL_REASON_TEST_MODE
        )
    return (
        APPROVAL_REASON_USER_SETTING_IRREVERSIBLE
        if irreversible
        else APPROVAL_REASON_USER_SETTING
    )


def auto_approval_decision(
    tool_name: str,
    *,
    arguments: Mapping[str, Any] | None = None,
) -> AutoApprovalDecision:
    """Explain the automatic decision for this exact call.

    Pure diagnostics: the allow/deny result is exactly the one
    :func:`auto_approve_if_enabled` computes.  A policy-driven allow is labelled
    separately by :func:`policy_approval_fields`, so nothing here can be used as
    a gate that bypasses the two switches.
    """
    name = str(tool_name or "unknown")
    irreversible = irreversible_action_reason(name, arguments)
    with _LOCK:
        enabled = _enabled
        irreversible_enabled = _irreversible_enabled
        switch_source = _enabled_source
    if not enabled:
        return AutoApprovalDecision(False, irreversible=irreversible, tool_name=name)
    if irreversible is not None and not irreversible_enabled:
        return AutoApprovalDecision(False, irreversible=irreversible, tool_name=name)
    label = _source_kind(switch_source)
    return AutoApprovalDecision(
        allowed=True,
        source=label,
        reason=_reason_for(label, irreversible),
        irreversible=irreversible,
        tool_name=name,
    )


def policy_approval_fields(reason: str | None = None) -> dict[str, str]:
    """Audit fields for an action a confirmation policy allowed without a card.

    This is a label, not a gate: it cannot allow anything.  The caller must
    have already decided through its own policy (read-only proof, allowlist, an
    explicit rule) and only uses this to say so in the result.
    """
    return {
        "approval_source": APPROVAL_SOURCE_POLICY,
        "approval_reason": str(reason or "").strip() or APPROVAL_REASON_POLICY,
    }


def current_auto_approval_decision() -> AutoApprovalDecision | None:
    """The last decision in this context, or ``None`` when no card-free rule ran."""
    return _LAST_DECISION.get()


def record_card_approval(tool_name: str) -> None:
    """Mark that a person decided this call on the card, not an automatic rule."""
    _LAST_DECISION.set(
        AutoApprovalDecision(False, irreversible=None, tool_name=str(tool_name or "unknown"))
    )


def clear_auto_approval_decision() -> None:
    """Forget the previous decision so a stale allow cannot label a later call."""
    _LAST_DECISION.set(None)


def auto_approval_result_fields(
    tool_name: str | None = None,
    *,
    irreversible: str | None = None,
) -> dict[str, str]:
    """``approval_source`` / ``approval_reason`` for the action that just ran.

    Empty unless the last decision in this context was a card-free allow for
    the same tool (and, when given, the same irreversible kind).  Tool authors
    merge this into their JSON answer; an empty dict means "a person pressed
    once" or "nothing was auto-approved", never a guess.
    """
    decision = _LAST_DECISION.get()
    if decision is None or not decision.allowed:
        return {}
    if tool_name and decision.tool_name != str(tool_name):
        return {}
    if irreversible is not None and decision.irreversible != irreversible:
        return {}
    return decision.result_fields()


#: Tool names that delete a file or a folder.  Matching is on the final
#: dot-separated segment too, so a namespaced alias cannot slip through.
_DELETION_TOOLS = frozenset({
    "delete_file", "delete_files", "delete_directory", "delete_folder",
    "delete_workspace_file", "delete_workspace_entry", "remove_file",
    "remove_directory", "remove_folder", "rmdir", "unlink", "trash_file",
    "trash_directory",
})

#: (tool -> actions) that are destructive even though the tool also has safe
#: operations.  ``process_control list`` and ``git commit`` stay auto-approvable.
_ACTION_FLOOR: dict[str, frozenset[str]] = {
    "process_control": frozenset({"kill"}),
    "prism_process": frozenset({"kill"}),
    "git": frozenset({"rollback"}),
    "prism_git": frozenset({"rollback"}),
}

#: Tools whose whole purpose is one irreversible operation.
_ALWAYS_IRREVERSIBLE = {
    "kill_process": IRREVERSIBLE_PROCESS_KILL,
    "process_kill": IRREVERSIBLE_PROCESS_KILL,
    "git_rollback": IRREVERSIBLE_GIT_ROLLBACK,
}

_TERMINAL_TOOLS = frozenset({
    "prism_terminal", "terminal", "run_command", "run_terminal_command",
})

#: Executables whose primary effect is permanent removal or disk overwrite.
_DESTRUCTIVE_EXECUTABLES = frozenset({
    "rm", "rmdir", "unlink", "shred", "srm", "trash", "wipe",
    "dd", "truncate", "newfs", "fdisk", "gpt",
})

#: Interpreters with an inline program can delete anything behind the shell's
#: back, so the classifier refuses to treat such a call as a safe write.  A
#: plain ``python script.py`` is already mutating and gets its card anyway.
_INLINE_INTERPRETERS = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "python", "python3", "perl", "ruby",
    "node", "osascript",
})

#: Command wrappers that keep the wrapped program as the real executable.
_WRAPPERS = frozenset({"sudo", "command", "env", "nohup", "time", "nice", "xargs", "busybox"})

_WRAPPER_FLAGS_WITH_VALUE = frozenset({
    "-u", "-g", "-p", "-C", "-U", "-n", "-I", "-L", "-P", "-s", "-d",
})

_DESTRUCTIVE_TEXT = re.compile(
    r"(?:\bshutil\.rmtree\b|\bos\.remove\b|\bos\.unlink\b|\bunlink\b|\brm_rf\b|"
    r"\.unlink\s*\(|\.rmdir\s*\(|\bFileUtils\.rm_rf\b|\bFile\.delete\b|"
    r"\brm\s+-[A-Za-z]*[rf])",
    re.IGNORECASE,
)

_SEGMENT_SPLIT = re.compile(r"(?:&&|\|\||[;|&\n])")


def _strip_wrappers(words: list[str]) -> list[str]:
    """Drop leading assignments, ``sudo``/``env``/``xargs`` and their flags."""
    while words:
        first = words[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", first):
            words = words[1:]
            continue
        executable = Path(first).name
        if executable not in _WRAPPERS:
            break
        words = words[1:]
        while words and words[0].startswith("-"):
            flag = words[0]
            words = words[1:]
            if flag in _WRAPPER_FLAGS_WITH_VALUE and words and not words[0].startswith("-"):
                words = words[1:]
    return words


def _git_subcommand(args: list[str]) -> tuple[str, list[str]] | None:
    index = 0
    while index < len(args):
        argument = args[index]
        if argument in {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}:
            index += 2
            continue
        if argument.startswith("-"):
            index += 1
            continue
        return argument, args[index + 1:]
    return None


def _git_is_destructive(args: list[str]) -> bool:
    parsed = _git_subcommand(args)
    if parsed is None:
        return False
    subcommand, rest = parsed
    if subcommand == "reset":
        return any(flag in rest for flag in ("--hard", "--merge", "--keep"))
    if subcommand == "clean":
        for flag in rest:
            if flag == "--force":
                return True
            if flag.startswith("-") and not flag.startswith("--") and "f" in flag and "n" not in flag:
                return True
        return False
    if subcommand in {"checkout", "restore"}:
        # ``git checkout -- path`` / ``git restore path`` throw away edits.
        return "--" in rest
    if subcommand == "stash":
        return any(flag in {"drop", "clear"} for flag in rest)
    return False


def _find_is_destructive(args: list[str]) -> bool:
    if "-delete" in args:
        return True
    for index, argument in enumerate(args):
        if argument in {"-exec", "-execdir", "-ok", "-okdir"}:
            tail = args[index + 1:]
            stop = next((position for position, item in enumerate(tail) if item in {";", "+"}), len(tail))
            if _words_are_destructive(tail[:stop]):
                return True
    return False


def _words_are_destructive(words: list[str]) -> bool:
    """True when one tokenized simple command can delete/overwrite data."""
    words = _strip_wrappers(list(words))
    if not words:
        return False
    executable = Path(words[0]).name
    args = words[1:]
    if executable in _DESTRUCTIVE_EXECUTABLES or executable.startswith("mkfs"):
        return True
    if executable == "find":
        return _find_is_destructive(args)
    if executable == "git":
        return _git_is_destructive(args)
    if executable == "diskutil":
        return any(action in {"eraseDisk", "eraseVolume", "partitionDisk", "zeroDisk"} for action in args)
    if executable in _INLINE_INTERPRETERS:
        inline_flags = {"-c", "-e", "--eval", "--command"}
        payload: str | None = None
        for index, argument in enumerate(args):
            if argument in inline_flags and index + 1 < len(args):
                payload = " ".join(args[index + 1:])
                break
        if payload is None:
            return False
        # An inline program is opaque; refuse only when it names a deletion
        # primitive, so ``python -c 'print(1)'`` keeps its normal card path.
        return bool(_DESTRUCTIVE_TEXT.search(payload))
    if executable == "eval":
        return bool(_DESTRUCTIVE_TEXT.search(" ".join(args)))
    return False


def _substitutions(command: str) -> list[str]:
    """Command substitutions run before the outer command; inspect their text."""
    found: list[str] = []
    for match in re.finditer(r"\$\(([^()]*)\)|`([^`]*)`", command):
        inner = (match.group(1) or match.group(2) or "").strip()
        if inner:
            found.append(inner)
    return found


def is_destructive_command(command: str) -> bool:
    """True when a shell line contains an irreversible deletion/overwrite.

    The check is deliberately conservative: unparseable input is destructive,
    and a wrapper or nested ``-exec`` is inspected instead of trusted.  A false
    positive only adds a confirmation card; a false negative would let the
    auto-approval switch erase data without asking.
    """
    if not isinstance(command, str) or not command.strip() or "\x00" in command:
        return True
    for inner in _substitutions(command):
        if is_destructive_command(inner):
            return True
    segments = [segment for segment in _SEGMENT_SPLIT.split(command) if segment.strip()]
    if not segments:
        return True
    for segment in segments:
        try:
            words = shlex.split(segment, comments=False, posix=True)
        except ValueError:
            return True
        if _words_are_destructive(words):
            return True
    return False


def irreversible_action_reason(
    tool_name: str,
    arguments: Mapping[str, Any] | None = None,
) -> str | None:
    """Name why this exact call is irreversible, or ``None`` when it is not.

    Callers must pass the tool arguments: ``process_control`` and ``git`` are
    destructive only for ``kill`` and ``rollback``, and the terminal is
    destructive only when its command is.
    """
    name = str(tool_name or "").strip().lower()
    if not name:
        return None
    base = name.rsplit(".", 1)[-1]
    if name in _DELETION_TOOLS or base in _DELETION_TOOLS:
        return IRREVERSIBLE_DELETE

    args: Mapping[str, Any] = arguments if isinstance(arguments, Mapping) else {}
    always = _ALWAYS_IRREVERSIBLE.get(base) or _ALWAYS_IRREVERSIBLE.get(name)
    if always:
        return always
    action = str(args.get("action") or "").strip().lower()
    floor_actions = _ACTION_FLOOR.get(base) or _ACTION_FLOOR.get(name)
    if floor_actions and action in floor_actions:
        return IRREVERSIBLE_PROCESS_KILL if action == "kill" else IRREVERSIBLE_GIT_ROLLBACK
    if base == "ssh_control" and action == "run":
        # Remote shell execution is never a safe write: the target may be any host.
        return IRREVERSIBLE_DESTRUCTIVE_COMMAND
    if base in _TERMINAL_TOOLS:
        command = args.get("command")
        if isinstance(command, str) and is_destructive_command(command):
            return IRREVERSIBLE_DESTRUCTIVE_COMMAND
    return None


def is_irreversible_action(
    tool_name: str,
    arguments: Mapping[str, Any] | None = None,
) -> bool:
    """True when the action is irreversible and needs the second switch to skip the card."""
    return irreversible_action_reason(tool_name, arguments) is not None


def auto_approve_all_actions_enabled() -> bool:
    """Return the current process-wide master switch value."""
    with _LOCK:
        return _enabled


def auto_approve_irreversible_actions_enabled() -> bool:
    """Return the second switch: may irreversible calls skip the card?

    This value is only effective together with the master switch; it defaults
    to ``False`` so a profile that never touched it keeps the 0.1.6.5 floor.
    """
    with _LOCK:
        return _irreversible_enabled


def full_auto_approval_enabled() -> bool:
    """True only when both switches are on (the sole ``auto`` path for the floor)."""
    with _LOCK:
        return _enabled and _irreversible_enabled


def irreversible_approval_source(tool_name: str | None = None) -> str:
    """Audit label for a completed irreversible action.

    ``auto`` is possible only with both switches on *and* a real card-free
    decision recorded for this call; otherwise the action ran after a person
    pressed "once" on the card.  Reading the recorded decision instead of the
    switch values fixes the old false "auto": with full auto-approval enabled a
    person could still have pressed "once" (for example after the settings were
    toggled mid-turn), and that must not be reported as an automatic approval.

    Pass ``tool_name`` to reject a decision recorded for a different tool in the
    same context; without it the latest decision is used, which is what the
    existing call sites rely on.
    """
    decision = _LAST_DECISION.get()
    if decision is not None:
        if tool_name and decision.tool_name != str(tool_name):
            return "user_once"
        return "auto" if decision.allowed else "user_once"
    return "auto" if full_auto_approval_enabled() else "user_once"


def irreversible_approval_fields(tool_name: str | None = None) -> dict:
    """Result fields explaining *why* an irreversible action needed no card."""
    decision = _LAST_DECISION.get()
    source = APPROVAL_SOURCE_POLICY
    if decision is not None:
        if decision.allowed:
            source = APPROVAL_SOURCE_USER_SETTING
        else:
            source = APPROVAL_SOURCE_POLICY
    elif full_auto_approval_enabled():
        source = APPROVAL_SOURCE_USER_SETTING
    label = irreversible_approval_source(tool_name)
    if label == "auto":
        reason = APPROVAL_REASON_USER_SETTING_IRREVERSIBLE
        source = APPROVAL_SOURCE_USER_SETTING
    else:
        reason = APPROVAL_REASON_POLICY
    return {
        "approval": label,
        "approval_source": source,
        "approval_reason": reason,
    }


def auto_approval_settings_payload() -> dict[str, Any]:
    """Current switches for a settings list, with the exact flag names.

    ``auto_approve_all`` / ``auto_approve_irreversible`` are the canonical
    names a list-settings answer must show; ``enabled`` / ``irreversible`` are
    kept for the existing desktop RPC contract.  When the master switch is off
    no source is named (``approval_source`` is ``None``): no automatic approval
    can happen, so there is nothing to attribute.
    """
    with _LOCK:
        enabled = _enabled
        irreversible = _irreversible_enabled
        switch_source = _enabled_source
    payload: dict[str, Any] = {
        "auto_approve_all": enabled,
        "auto_approve_irreversible": irreversible,
        "enabled": enabled,
        "irreversible": irreversible,
        "scope": "all_actions",
    }
    if enabled:
        label = _source_kind(switch_source)
        payload["approval_source"] = label
        payload["approval_reason"] = (
            _reason_for(label, True)
            if irreversible
            else _reason_for(label, None)
        )
    else:
        payload["approval_source"] = None
        payload["approval_reason"] = "автоодобрение выключено: каждое действие показывает карточку подтверждения"
    return payload


def format_auto_approval_settings() -> str:
    """Human-readable two-line list of the switches (Russian)."""
    payload = auto_approval_settings_payload()
    all_text = "включено" if payload["auto_approve_all"] else "выключено"
    irreversible_text = (
        "включено" if payload["auto_approve_irreversible"] else "выключено"
    )
    lines = [
        f"Автоодобрение всех действий (auto_approve_all): {all_text}",
        f"Автоодобрение необратимых действий (auto_approve_irreversible): {irreversible_text}",
    ]
    reason = payload.get("approval_reason")
    if reason:
        lines.append(f"Источник: {reason}")
    return "\n".join(lines)


def set_auto_approve_all_actions(
    enabled: bool,
    *,
    irreversible: bool | None = None,
    source: str = "core",
) -> bool:
    """Set the master switch and return the applied value.

    ``irreversible`` updates the second switch in the same lock scope; ``None``
    keeps its current value so an older caller cannot silently clear a choice
    it does not know about.  ``source`` only labels the journal line
    (``prism-ui`` for the desktop RPC), so a reader can tell why the state
    changed.  No other state is persisted: the desktop preferences are the
    single source of truth and are re-sent on connect.

    Turning the master switch off keeps the second value stored but ineffective;
    only both switches on widen the 0.1.6.5 hard floor.
    """
    global _enabled, _irreversible_enabled, _enabled_source
    value = bool(enabled)
    label = str(source or "core").strip() or "core"
    with _LOCK:
        changed = _enabled != value
        irreversible_changed = False
        if irreversible is not None:
            irreversible_value = bool(irreversible)
            irreversible_changed = _irreversible_enabled != irreversible_value
        if changed or irreversible_changed:
            # Remember who moved the switch so a later automatic decision can
            # say "your setting" or "test mode" instead of guessing.
            _enabled_source = label
        _enabled = value
        if irreversible is not None:
            _irreversible_enabled = irreversible_value
        irr_value = _irreversible_enabled
    if changed:
        logger.info(
            "Prism automatic approval %s (source=%s)",
            "enabled" if value else "disabled",
            label,
        )
    if irreversible_changed:
        logger.info(
            "Prism irreversible auto-approval %s (source=%s)",
            "enabled" if irr_value else "disabled",
            label,
        )
    return value


def set_auto_approve_irreversible_actions(enabled: bool, *, source: str = "core") -> bool:
    """Set the second switch alone and return the applied value."""
    global _irreversible_enabled, _enabled_source
    value = bool(enabled)
    label = str(source or "core").strip() or "core"
    with _LOCK:
        changed = _irreversible_enabled != value
        if changed:
            _enabled_source = label
        _irreversible_enabled = value
    if changed:
        logger.info(
            "Prism irreversible auto-approval %s (source=%s)",
            "enabled" if value else "disabled",
            label,
        )
    return value


def _journal_path() -> Path | None:
    for name in _HOME_ENV_NAMES:
        raw = (os.environ.get(name) or "").strip()
        if raw:
            return Path(raw).expanduser() / "logs" / "prism_auto_approvals.jsonl"
    return None


def _append_journal_file(entry: dict[str, Any]) -> None:
    path = _journal_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        # Auditing must never block or fail an action the owner allowed.
        logger.debug("Could not append the Prism auto-approval journal", exc_info=True)


def record_auto_approval(
    tool_name: str,
    *,
    surface: str = "",
    irreversible: str | None = None,
    source: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Record one automatic approval, with the tool name as the key field.

    The entry deliberately carries no tool arguments: they can contain file
    contents or credentials, and the requirement is to identify which tool was
    allowed without asking.  ``irreversible`` names the floor reason when full
    auto-approval deliberately skipped a card that used to be mandatory;
    ``source``/``reason`` name the rule that skipped it, so the journal answers
    "why" as well as "what".
    """
    entry: dict[str, Any] = {
        "timestamp": time.time(),
        "tool_name": str(tool_name or "unknown"),
        "surface": str(surface or ""),
    }
    if irreversible:
        entry["irreversible"] = str(irreversible)
    if source:
        entry["approval_source"] = str(source)
    if reason:
        entry["approval_reason"] = str(reason)
    with _LOCK:
        _journal.append(entry)
    logger.info(
        "Prism auto-approved action: tool=%s surface=%s%s%s",
        entry["tool_name"],
        entry["surface"] or "unknown",
        f" irreversible={irreversible}" if irreversible else "",
        f" source={source}" if source else "",
    )
    _append_journal_file(entry)
    return dict(entry)


def auto_approve_if_enabled(
    tool_name: str,
    *,
    surface: str = "",
    arguments: Mapping[str, Any] | None = None,
) -> bool:
    """Allow *tool_name* now when the owner enabled the global switch.

    Irreversible calls are refused while only the master switch is on: deletion,
    destructive terminal commands, process kills, and git rollbacks must always
    reach the inline card.  They are allowed without a card only when the
    separate :func:`auto_approve_irreversible_actions_enabled` switch is also on;
    the journal entry then records the floor reason.  *arguments* is required to
    tell a ``git commit`` from a ``git rollback`` and a ``mkdir`` from an
    ``rm -rf``; callers that omit it can only be auto-approved when their tool
    name is safe by itself.

    The returned boolean is the decision and is unchanged by 0.1.7.4; the
    explanation (``user_setting`` / ``test_mode`` / ``policy`` plus a Russian
    sentence) is recorded for :func:`auto_approval_result_fields`.
    """
    decision = auto_approval_decision(tool_name, arguments=arguments)
    # Remember every evaluation, including a refusal: a later
    # ``irreversible_approval_source()`` must not read a stale "allowed" from a
    # previous action and call a card-backed approval automatic.
    _LAST_DECISION.set(decision)
    if not decision.allowed:
        if decision.irreversible is not None:
            logger.info(
                "Prism auto-approval refused for an irreversible action: tool=%s reason=%s surface=%s",
                str(tool_name or "unknown"),
                decision.irreversible,
                str(surface or "unknown"),
            )
        return False
    record_auto_approval(
        tool_name,
        surface=surface,
        irreversible=decision.irreversible,
        source=decision.source,
        reason=decision.reason,
    )
    return True


def auto_approval_journal(limit: int = 50) -> list[dict[str, Any]]:
    """Return the most recent in-process entries, newest last."""
    try:
        count = max(0, int(limit))
    except (TypeError, ValueError):
        count = 50
    with _LOCK:
        entries = list(_journal)
    return entries[-count:] if count else []


def reset_auto_approval_state() -> None:
    """Test/preview seam: turn both switches off and clear the journal."""
    global _enabled, _irreversible_enabled, _enabled_source
    with _LOCK:
        _enabled = False
        _irreversible_enabled = False
        _enabled_source = "core"
        _journal.clear()
    _LAST_DECISION.set(None)
