"""Prism's package tool: inspect brew/uv/npm and install one package with consent.

Safety rules encoded here:

* read-only actions (``list``, ``outdated``) run immediately and never install;
* a manager is only addressed through its real binary, found with ``which`` and
  started as an argv list — no shell, no interpolation;
* package names are validated against a narrow character set, so a value can
  never become a command-line option or a second command;
* ``install`` is dry-run first and defaults to ``dry_run=true``: without an
  explicit ``dry_run=false`` the tool only reports what would be installed;
* a real install additionally needs ``confirm=true`` and a live Prism approval
  card, and the result says whether the package is actually visible afterwards;
* a failing manager never hides the others in ``manager="all"`` mode.

Russian messages are registered into the shared ops table, so every sentence
still comes from one renderer (:func:`ops.error_result`).
"""

from __future__ import annotations

import json
import re
import shutil
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

_MANAGERS = ("brew", "uv", "npm")
_MAX_LIMIT = 2000
_DEFAULT_LIMIT = 200
_QUERY_TIMEOUT = 120.0
_DRY_RUN_TIMEOUT = 120.0
_INSTALL_TIMEOUT = 300.0
_MAX_OUTPUT_CHARS = 4000

#: code -> русский шаблон, registered into the shared ops table at import.
_MESSAGES: dict[str, str] = {
    "package_action_invalid": (
        "Неизвестное действие «{action}» для package_control. Доступны: list, outdated, install."
    ),
    "package_manager_invalid": (
        "Менеджер пакетов «{manager}» не поддерживается. Доступны: brew, uv, npm (или all для списков)."
    ),
    "package_manager_required": "Для установки укажите один менеджер: brew, uv или npm",
    "package_manager_missing": (
        "Программа «{manager}» не найдена на этом компьютере; пакеты {manager} недоступны"
    ),
    "package_name_required": "Укажите имя пакета (package)",
    "package_name_invalid": (
        "Недопустимое имя пакета: {package}. Разрешены буквы, цифры и символы @ . _ / + [ ] = < > ! ~ : - , *"
    ),
    "package_list_failed": "Не удалось получить список пакетов {manager}: {detail}",
    "package_outdated_failed": "Не удалось проверить обновления {manager}: {detail}",
    "package_parse_failed": "Не удалось разобрать вывод {manager}: {detail}",
    "package_dry_run_failed": (
        "Пробный прогон установки не удался, установка отменена: {detail}"
    ),
    "package_install_failed": "Установка не выполнена: {detail}",
    "package_install_timeout": (
        "Установка «{package}» через {manager} не завершилась за {seconds} с; "
        "проверьте менеджер и список пакетов перед повтором"
    ),
}
ops.OPS_MESSAGES.update(_MESSAGES)

#: A conservative package token: starts with a letter/digit/@, then only
#: characters real package managers accept.  No whitespace, quotes, $, ;, |, &.
_PACKAGE_RE = re.compile(r"[A-Za-z0-9@][A-Za-z0-9@._/+\[\]=<>!~:,*-]{0,199}")

_SCHEMA = {
    "name": "package_control",
    "description": (
        "Homebrew, uv and npm packages: list installed packages, list available updates, or install "
        "ONE package. Read-only actions (list/outdated) run immediately and never change anything. "
        "install performs a dry run first and defaults to dry_run=true (report only); a real install "
        "requires dry_run=false, confirm=true and a Prism approval card. Scope is brew formulae and "
        "casks, globally installed uv tools (uv tool list) and global npm packages; project "
        "virtualenvs are not inspected. Nothing is ever uninstalled or upgraded."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "outdated", "install"],
                "description": "Operation to run.",
            },
            "manager": {
                "type": "string",
                "enum": ["brew", "uv", "npm", "all"],
                "default": "all",
                "description": (
                    "Package manager. list/outdated accept all; install requires exactly one of "
                    "brew, uv, npm."
                ),
            },
            "package": {
                "type": "string",
                "description": (
                    "Package to install, e.g. jq, ruff==0.6.9, or @scope/name@1.2.3 (install). "
                    "A version suffix is allowed."
                ),
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_LIMIT,
                "default": _DEFAULT_LIMIT,
                "description": "Maximum packages returned per manager (list/outdated).",
            },
            "dry_run": {
                "type": "boolean",
                "default": True,
                "description": "install: true only reports the dry-run plan; false performs the install after approval.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": "install: must be true together with dry_run=false; the Prism card is the second gate.",
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _binary(manager: str) -> str:
    path = shutil.which(manager)
    if not path:
        raise ops.OpsError("package_manager_missing", manager=manager)
    return path


def _run(argv: list[str], *, timeout: float, input_text: str | None = None):
    return ops.run_command(argv, timeout=timeout, input_text=input_text)


def _output(result: Any) -> str:
    return ((result.stdout or "") + "\n" + (result.stderr or "")).strip()


def _clip(text: str, limit: int = _MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _json_payload(text: str) -> Any:
    """Decode the first JSON value in a tool's stdout (warnings may precede it)."""
    start = text.find("{")
    if start < 0:
        start = text.find("[")
    if start < 0:
        raise ValueError("в выводе нет JSON")
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    return value


def _validate_package(value: Any) -> str:
    package = str(value or "").strip()
    if not package:
        raise ops.OpsError("package_name_required")
    if not _PACKAGE_RE.fullmatch(package) or ".." in package:
        raise ops.OpsError("package_name_invalid", package=package[:200])
    return package


def _manager_name(value: Any) -> str:
    manager = str(value or "").strip().lower()
    if manager not in (*_MANAGERS, "all"):
        raise ops.OpsError("package_manager_invalid", manager=str(value)[:50])
    return manager


# ── installed packages ───────────────────────────────────────────────────────


def _brew_installed(manager: str) -> tuple[list[dict[str, Any]], bool]:
    binary = _binary(manager)
    result = _run([binary, "list", "--versions"], timeout=_QUERY_TIMEOUT)
    if result.returncode != 0:
        raise ops.OpsError(
            "package_list_failed", manager=manager, detail=_output(result)[:400]
        )
    items: dict[str, dict[str, Any]] = {}
    for line in (result.stdout or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("==>"):
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        items[parts[0]] = {
            "name": parts[0],
            "version": parts[-1],
            "versions": parts[1:],
            "type": "formula",
        }
    # Casks are installed packages too.  Newer Homebrew includes them in
    # ``brew list --versions`` already, so the cask query only labels and fills
    # gaps instead of appending a second copy of the same package.
    casks_ok = True
    cask = _run([binary, "list", "--cask", "--versions"], timeout=_QUERY_TIMEOUT)
    if cask.returncode == 0:
        for line in (cask.stdout or "").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("==>"):
                continue
            parts = stripped.split()
            if len(parts) < 2:
                continue
            name = parts[0]
            if name in items:
                items[name]["type"] = "cask"
                continue
            items[name] = {
                "name": name,
                "version": parts[-1],
                "versions": parts[1:],
                "type": "cask",
            }
    else:
        casks_ok = False
    ordered = sorted(items.values(), key=lambda item: (item["name"].casefold(), item["type"]))
    return ordered, casks_ok


def _uv_installed(manager: str) -> list[dict[str, Any]]:
    binary = _binary(manager)
    result = _run([binary, "tool", "list"], timeout=_QUERY_TIMEOUT)
    if result.returncode != 0:
        raise ops.OpsError(
            "package_list_failed", manager=manager, detail=_output(result)[:400]
        )
    items: list[dict[str, Any]] = []
    for line in (result.stdout or "").splitlines():
        if not line.strip() or line.startswith((" ", "\t", "-")):
            continue
        if line.strip().casefold().startswith("no tools installed"):
            continue
        match = re.match(r"^(\S+)\s+v?([^\s\[]+)(?:\s+\[([^\]]*)\])?", line.strip())
        if not match:
            continue
        items.append(
            {
                "name": match.group(1),
                "version": match.group(2),
                "versions": [match.group(2)],
                "type": "uv-tool",
                "note": match.group(3) or None,
            }
        )
    items.sort(key=lambda item: item["name"].casefold())
    return items


def _npm_installed(manager: str) -> list[dict[str, Any]]:
    binary = _binary(manager)
    result = _run([binary, "ls", "-g", "--depth=0", "--json"], timeout=_QUERY_TIMEOUT)
    # npm exits 1 for extraneous/missing peer packages while still returning a
    # valid tree; only unparseable output is a failure.
    try:
        data = _json_payload(result.stdout or "")
    except ValueError as exc:
        raise ops.OpsError(
            "package_list_failed", manager=manager, detail=_output(result)[:400] or str(exc)
        ) from exc
    dependencies = data.get("dependencies") if isinstance(data, dict) else None
    items: list[dict[str, Any]] = []
    for name, info in (dependencies or {}).items():
        if not isinstance(info, dict):
            continue
        version = info.get("version")
        items.append(
            {
                "name": name,
                "version": version,
                "versions": [version] if version else [],
                "type": "npm-global",
            }
        )
    items.sort(key=lambda item: item["name"].casefold())
    return items


def _installed(manager: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if manager == "brew":
        items, casks_ok = _brew_installed(manager)
        return items, {"casks_included": casks_ok}
    if manager == "uv":
        return _uv_installed(manager), {}
    return _npm_installed(manager), {}


# ── available updates ────────────────────────────────────────────────────────


def _brew_outdated(manager: str) -> list[dict[str, Any]]:
    binary = _binary(manager)
    result = _run([binary, "outdated", "--json=v2"], timeout=_QUERY_TIMEOUT)
    text = result.stdout or ""
    if result.returncode != 0 and not text.strip():
        raise ops.OpsError(
            "package_outdated_failed", manager=manager, detail=_output(result)[:400]
        )
    try:
        data = _json_payload(text)
    except ValueError:
        # Older Homebrew without v2 JSON: fall back to the text table.
        fallback = _run([binary, "outdated"], timeout=_QUERY_TIMEOUT)
        if fallback.returncode != 0:
            raise ops.OpsError(
                "package_outdated_failed",
                manager=manager,
                detail=_output(fallback)[:400],
            ) from None
        items: list[dict[str, Any]] = []
        for line in (fallback.stdout or "").splitlines():
            match = re.match(r"^(\S+)\s+\(([^)]+)\)\s*(?:<|!=)\s*(\S+)", line.strip())
            if match:
                items.append(
                    {
                        "name": match.group(1),
                        "installed": [match.group(2)],
                        "current": match.group(3),
                        "type": "formula",
                    }
                )
        return items
    items = []
    if isinstance(data, dict):
        for kind in ("formulae", "casks"):
            for entry in data.get(kind) or []:
                if not isinstance(entry, dict) or not entry.get("name"):
                    continue
                items.append(
                    {
                        "name": entry["name"],
                        "installed": list(entry.get("installed_versions") or []),
                        "current": entry.get("current_version"),
                        "pinned": bool(entry.get("pinned")),
                        "type": "cask" if kind == "casks" else "formula",
                    }
                )
    items.sort(key=lambda item: (item["name"].casefold(), item["type"]))
    return items


def _uv_outdated(manager: str) -> list[dict[str, Any]]:
    binary = _binary(manager)
    result = _run([binary, "tool", "list", "--outdated"], timeout=_QUERY_TIMEOUT)
    if result.returncode != 0:
        raise ops.OpsError(
            "package_outdated_failed", manager=manager, detail=_output(result)[:400]
        )
    items: list[dict[str, Any]] = []
    for line in (result.stdout or "").splitlines():
        if not line.strip() or line.startswith((" ", "\t", "-")):
            continue
        if line.strip().casefold().startswith("no tools installed"):
            continue
        match = re.match(
            r"^(\S+)\s+v?([^\s\[]+)(?:\s+\[latest:\s*([^\]]+)\])?", line.strip()
        )
        if not match:
            continue
        items.append(
            {
                "name": match.group(1),
                "installed": [match.group(2)],
                "current": (match.group(3) or "").strip() or None,
                "type": "uv-tool",
            }
        )
    items.sort(key=lambda item: item["name"].casefold())
    return items


def _npm_outdated(manager: str) -> list[dict[str, Any]]:
    binary = _binary(manager)
    result = _run([binary, "outdated", "-g", "--json"], timeout=_QUERY_TIMEOUT)
    # npm exits 1 when it found outdated packages; 0 when everything is current.
    if result.returncode not in (0, 1):
        raise ops.OpsError(
            "package_outdated_failed", manager=manager, detail=_output(result)[:400]
        )
    try:
        data = _json_payload(result.stdout or "{}")
    except ValueError as exc:
        raise ops.OpsError(
            "package_outdated_failed", manager=manager, detail=_output(result)[:400] or str(exc)
        ) from exc
    items: list[dict[str, Any]] = []
    if isinstance(data, dict):
        for name, info in data.items():
            if not isinstance(info, dict):
                continue
            items.append(
                {
                    "name": name,
                    "installed": [info["current"]] if info.get("current") else [],
                    "current": info.get("latest"),
                    "wanted": info.get("wanted"),
                    "type": "npm-global",
                }
            )
    items.sort(key=lambda item: item["name"].casefold())
    return items


def _outdated(manager: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if manager == "brew":
        return _brew_outdated(manager), {}
    if manager == "uv":
        return _uv_outdated(manager), {}
    return _npm_outdated(manager), {}


# ── collect / install ────────────────────────────────────────────────────────


def _collect(action: str, manager: str, limit: int) -> str:
    selected = _MANAGERS if manager == "all" else (manager,)
    sections: dict[str, Any] = {}
    packages: list[dict[str, Any]] = []
    unavailable: list[dict[str, Any]] = []
    for name in selected:
        try:
            items, extra = _installed(name) if action == "list" else _outdated(name)
        except ops.OpsError as exc:
            if manager != "all":
                raise
            message = ops.ops_error_text(exc.code, **exc.params)
            sections[name] = {"ok": False, "code": exc.code, "error": message}
            unavailable.append(
                {
                    "manager": name,
                    "code": exc.code,
                    "error": message,
                    "detail": exc.detail or message,
                }
            )
            continue
        bounded = items[:limit]
        sections[name] = {
            "ok": True,
            "count": len(items),
            "returned": len(bounded),
            "truncated": len(items) > len(bounded),
            **extra,
            "packages": bounded,
        }
        packages.extend({**item, "manager": name} for item in bounded)
    if manager == "all" and not packages and len(unavailable) == len(selected):
        first = unavailable[0]
        return ops.error_result(first["code"], **_error_fields(first))
    return ops.ok_result(
        action=action,
        count=len(packages),
        managers=sections,
        packages=packages,
        unavailable=unavailable,
    )


def _error_fields(entry: dict[str, Any]) -> dict[str, Any]:
    """Fields a stored manager error needs to render its message again."""
    if entry["code"] == "package_manager_missing":
        return {"manager": entry["manager"]}
    return {"manager": entry["manager"], "detail": entry.get("detail") or entry["error"]}


def _dry_run_argv(manager: str, binary: str, package: str) -> tuple[list[str], str | None]:
    if manager == "brew":
        return [binary, "install", "--dry-run", package], None
    if manager == "npm":
        return [binary, "install", "-g", "--dry-run", package], None
    # uv tool install has no --dry-run; compile resolves the requirement and
    # prints the pinned set without installing anything.
    return [binary, "pip", "compile", "--no-header", "--quiet", "-"], f"{package}\n"


def _install_argv(manager: str, binary: str, package: str) -> list[str]:
    if manager == "brew":
        return [binary, "install", package]
    if manager == "npm":
        return [binary, "install", "-g", package]
    return [binary, "tool", "install", package]


def _base_name(manager: str, package: str) -> str:
    """Name to look for when verifying an install, without a version suffix."""
    if manager == "brew":
        return package.rsplit("/", 1)[-1]
    if manager == "npm":
        if package.startswith("@"):
            at = package.find("@", 1)
            return package[:at] if at > 0 else package
        return package.split("@", 1)[0]
    return re.split(r"[\[=<>!~, ]", package, maxsplit=1)[0]


def _verify_installed(manager: str, binary: str, package: str) -> bool:
    """Best-effort read-back: the install succeeded only if the package is visible."""
    name = _base_name(manager, package)
    try:
        if manager == "brew":
            result = _run([binary, "list", "--versions", name], timeout=_QUERY_TIMEOUT)
            return result.returncode == 0 and name in (result.stdout or "")
        if manager == "uv":
            result = _run([binary, "tool", "list"], timeout=_QUERY_TIMEOUT)
            if result.returncode != 0:
                return False
            return any(
                line.split()[0] == name
                for line in (result.stdout or "").splitlines()
                if line.strip() and not line.startswith((" ", "\t", "-"))
            )
        result = _run([binary, "ls", "-g", "--depth=0", "--json"], timeout=_QUERY_TIMEOUT)
        data = _json_payload(result.stdout or "")
        dependencies = data.get("dependencies") if isinstance(data, dict) else {}
        return isinstance(dependencies, dict) and name in dependencies
    except (ops.OpsError, ValueError, IndexError):
        return False


def _install(*, manager: str, package: Any, dry_run: bool, confirm: Any) -> dict[str, Any]:
    if manager == "all":
        raise ops.OpsError("package_manager_required")
    if manager not in _MANAGERS:
        raise ops.OpsError("package_manager_invalid", manager=manager)
    target = _validate_package(package)
    binary = _binary(manager)

    plan_argv, plan_input = _dry_run_argv(manager, binary, target)
    plan = _run(plan_argv, timeout=_DRY_RUN_TIMEOUT, input_text=plan_input)
    plan_text = _output(plan)
    if plan.returncode != 0:
        raise ops.OpsError(
            "package_dry_run_failed",
            detail=(plan_text[:800] or f"код {plan.returncode}"),
        )
    plan_out, plan_truncated = _clip(plan_text)

    if dry_run:
        return {
            "manager": manager,
            "package": target,
            "dry_run": True,
            "installed": False,
            "planned": True,
            "command": plan_argv,
            "plan": plan_out,
            "plan_truncated": plan_truncated,
            "hint": (
                "Это только пробный прогон. Для установки повторите с dry_run=false "
                "и confirm=true (потребуется подтверждение Prism)."
            ),
        }

    refusal = ops.require_confirmation(
        "package_control",
        {
            "action": "install",
            "manager": manager,
            "package": target,
            "command": _install_argv(manager, binary, target),
            "dry_run_summary": plan_out[:500],
        },
        confirm=confirm,
        subject=f"установка {target} через {manager}",
        description=(
            "Пробный прогон уже выполнен. Prism установит один пакет; "
            "ничего не будет удалено или обновлено."
        ),
    )
    if refusal is not None:
        return {"__refusal__": refusal}

    install_argv = _install_argv(manager, binary, target)
    try:
        result = _run(install_argv, timeout=_INSTALL_TIMEOUT)
    except ops.OpsError as exc:
        if exc.code == "command_timeout":
            raise ops.OpsError(
                "package_install_timeout",
                manager=manager,
                package=target,
                seconds=int(_INSTALL_TIMEOUT),
            ) from exc
        raise
    output = _output(result)
    if result.returncode != 0:
        raise ops.OpsError("package_install_failed", detail=output[:800] or f"код {result.returncode}")
    verified = _verify_installed(manager, binary, target)
    installed_output, installed_truncated = _clip(output)
    return {
        "manager": manager,
        "package": target,
        "dry_run": False,
        "installed": True,
        "verified": verified,
        "command": install_argv,
        "output": installed_output,
        "output_truncated": installed_truncated,
        "hint": None
        if verified
        else (
            "Команда установки завершилась успешно, но пакет не найден в списке установленных. "
            "Проверьте путь установки и PATH менеджера."
        ),
    }


def package_control_tool(
    action: str,
    *,
    manager: Any = "all",
    package: Any = "",
    limit: Any = _DEFAULT_LIMIT,
    dry_run: Any = True,
    confirm: Any = False,
) -> str:
    """Run one package action and return the shared ops JSON envelope."""
    try:
        name = str(action or "").strip().lower()
        if name not in {"list", "outdated", "install"}:
            raise ops.OpsError("package_action_invalid", action=str(action))
        chosen = _manager_name(manager)
        if name in {"list", "outdated"}:
            count = ops.as_int(limit, field="limit", minimum=1, maximum=_MAX_LIMIT)
            return _collect(name, chosen, count)
        payload = _install(
            manager=chosen,
            package=package,
            dry_run=dry_run is not False,
            confirm=confirm,
        )
        if "__refusal__" in payload:
            return payload["__refusal__"]
        return ops.ok_result(action="install", **payload)
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _handle_package_control(args: dict[str, Any], **_: Any) -> str:
    return package_control_tool(
        args.get("action", ""),
        manager=args.get("manager", "all"),
        package=args.get("package", ""),
        limit=args.get("limit", _DEFAULT_LIMIT),
        dry_run=args.get("dry_run", True),
        confirm=args.get("confirm", False),
    )


registry.register(
    name="package_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_package_control,
    description=(
        "List installed/outdated brew, uv and npm packages; install one package after a dry run, "
        "confirm=true and a Prism approval card."
    ),
    emoji="📦",
)
