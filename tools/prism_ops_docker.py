"""Prism's Docker tool: containers, images, logs, daemon status and lifecycle.

Scope and safety rules:

* every call goes through the local ``docker`` CLI resolved with
  ``shutil.which``; a missing CLI is reported as ``docker_unavailable`` instead
  of a generic command failure;
* the tool never uses a shell, so a container name or ID stays one argv item;
  identifiers are validated (letters, digits, ``.``, ``_``, ``-``, no leading
  dash) and cannot inject a flag;
* ``start``/``stop``/``restart`` require ``confirm=true`` plus a live Prism
  approval card, and the container is inspected again after consent so a
  renamed or recreated container is never hit by a stale name;
* a refused or unnamed daemon is distinguished from a missing container:
  ``docker_daemon_unavailable`` / ``container_not_found``;
* output is bounded (row counts and log lines), so one huge listing cannot
  flood the model's context.
"""

from __future__ import annotations

import json
import re
import shutil
from typing import Any

from tools import prism_ops_common as ops
from tools.registry import registry

COMMAND_TIMEOUT = 20.0
#: ``docker stop`` waits up to 10s by default before SIGKILL; start/restart of a
#: real service can take longer than a listing, so lifecycle calls get a wider
#: bound than read-only ones.
LIFECYCLE_TIMEOUT = 60.0
_MAX_LIST = 500
_DEFAULT_LIST = 50
_MAX_TAIL = 2000
_DEFAULT_TAIL = 200
_MAX_LOG_CHARS = 100_000
_MAX_DETAIL = 400

#: Docker container names and ID prefixes.  The first character cannot be a
#: dash, so a value can never become a CLI option.
_CONTAINER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")

_MESSAGES: dict[str, str] = {
    "docker_unavailable": (
        "Docker CLI не найден на этом компьютере: установите Docker Desktop "
        "или добавьте docker в PATH; операция не выполнена"
    ),
    "docker_daemon_unavailable": (
        "Docker CLI установлен, но демон Docker не отвечает: запустите Docker "
        "Desktop (или `colima start`) и повторите; операция не выполнена"
    ),
    "docker_action_invalid": (
        "Неизвестное действие «{action}» для docker_control. "
        "Доступны: list, images, logs, status, start, stop, restart."
    ),
    "container_required": "Укажите контейнер (имя или ID) для действия {action}",
    "container_invalid": (
        "Недопустимое имя или ID контейнера: {container}. Разрешены буквы, цифры, "
        "точка, дефис и подчёркивание; значение не может начинаться с дефиса."
    ),
    "container_not_found": "Контейнер «{container}» не найден",
    "container_replaced": (
        "Контейнер «{container}» был заменён во время подтверждения (ID изменился); "
        "действие отменено, ничего не выполнено"
    ),
    "docker_list_failed": "Не удалось получить список контейнеров: {detail}",
    "docker_images_failed": "Не удалось получить список образов: {detail}",
    "docker_logs_failed": "Не удалось прочитать логи контейнера «{container}»: {detail}",
    "docker_status_failed": "Не удалось получить состояние Docker: {detail}",
    "docker_start_failed": "Docker не смог запустить контейнер «{container}»: {detail}",
    "docker_stop_failed": "Docker не смог остановить контейнер «{container}»: {detail}",
    "docker_restart_failed": "Docker не смог перезапустить контейнер «{container}»: {detail}",
    "docker_inspect_failed": "Не удалось прочитать состояние контейнера «{container}»: {detail}",
    "docker_output_invalid": "Не удалось разобрать вывод docker: {detail}",
}
ops.OPS_MESSAGES.update(_MESSAGES)

_SCHEMA = {
    "name": "docker_control",
    "description": (
        "Docker on this Mac through the local docker CLI: list containers (name, image, state, "
        "status, ports), list images, read one container's logs, or report daemon status "
        "(version, container and image counts). start/stop/restart ONE container by its exact "
        "name or ID, with confirm=true plus a Prism approval card and a post-consent identity "
        "re-check. Returns docker_unavailable when the CLI is missing and "
        "docker_daemon_unavailable when Docker Desktop is not running."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["list", "images", "logs", "status", "start", "stop", "restart"],
                "description": "Operation to run.",
            },
            "container": {
                "type": "string",
                "description": "logs/start/stop/restart: exact container name or ID (never a pattern).",
            },
            "filter": {
                "type": "string",
                "description": (
                    "list/images: case-insensitive substring matched against the container name, "
                    "image, or image repository."
                ),
            },
            "tail": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_TAIL,
                "default": _DEFAULT_TAIL,
                "description": "logs: number of trailing lines to return.",
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_LIST,
                "default": _DEFAULT_LIST,
                "description": "list/images: maximum rows returned.",
            },
            "confirm": {
                "type": "boolean",
                "default": False,
                "description": (
                    "start/stop/restart: must be true. Together with the Prism approval card this "
                    "is the second consent gate."
                ),
            },
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}


def _docker_binary() -> str:
    """Absolute path to the Docker CLI; a missing CLI is its own error code."""
    path = shutil.which("docker")
    if not path:
        raise ops.OpsError("docker_unavailable")
    return path


def _run(argv: list[str], *, timeout: float = COMMAND_TIMEOUT):
    # Read the module constant at call time so a test (or future setting) can
    # lower the bound without reloading the module.
    return ops.run_command(argv, timeout=timeout)


def _output(result: Any) -> str:
    return ((result.stdout or "") + "\n" + (result.stderr or "")).strip()


def _raise_failure(result: Any, *, container: str | None = None, code: str = "docker_command_failed"):
    """Turn a failed docker call into the most specific coded error available."""
    text = _output(result)
    lowered = text.casefold()
    if (
        "cannot connect to the docker daemon" in lowered
        or "is the docker daemon running" in lowered
        or "error during connect" in lowered
        or "docker daemon is not running" in lowered
    ):
        raise ops.OpsError("docker_daemon_unavailable", detail=text[:_MAX_DETAIL] or None)
    if "no such container" in lowered or "no such object" in lowered:
        raise ops.OpsError("container_not_found", container=container or "?")
    if "permission denied" in lowered:
        raise ops.OpsError("permission_denied", detail=text[:_MAX_DETAIL] or None)
    raise ops.OpsError(
        code,
        container=container or "?",
        detail=text[:_MAX_DETAIL] or f"код {result.returncode}",
    )


def _parse_json_lines(text: str) -> list[dict[str, Any]]:
    """Parse ``--format '{{json .}}'`` output: one JSON object per line.

    An empty answer is a legitimate "no rows"; a non-empty answer that yields no
    object at all is a docker/CLI mismatch and must not masquerade as an empty
    list.
    """
    rows: list[dict[str, Any]] = []
    malformed = False
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            value = json.loads(stripped)
        except ValueError:
            malformed = True
            continue
        if isinstance(value, dict):
            rows.append(value)
        else:
            malformed = True
    if malformed and not rows:
        raise ops.OpsError(
            "docker_output_invalid",
            detail="вывод docker не содержит ни одного JSON-объекта",
        )
    return rows


def _short_id(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.startswith("sha256:"):
        text = text[len("sha256:"):]
    return text[:12]


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _validate_container(value: Any, *, action: str) -> str:
    """A single container name/ID; never a pattern and never a CLI flag."""
    text = str(value or "").strip()
    if not text:
        raise ops.OpsError("container_required", action=action)
    if not _CONTAINER_RE.fullmatch(text):
        raise ops.OpsError("container_invalid", container=text[:200])
    return text


def _list_containers(*, filter_text: str, limit: int) -> dict[str, Any]:
    result = _run([_docker_binary(), "ps", "-a", "--format", "{{json .}}"])
    if result.returncode != 0:
        _raise_failure(result, code="docker_list_failed")
    rows = _parse_json_lines(result.stdout or "")
    needle = filter_text.casefold()
    items: list[dict[str, Any]] = []
    for row in rows:
        name = str(row.get("Names") or "").strip()
        image = str(row.get("Image") or "").strip()
        identifier = _short_id(row.get("ID"))
        if needle and not any(
            needle in part.casefold() for part in (name, image, identifier or "")
        ):
            continue
        state = str(row.get("State") or "").strip() or None
        items.append(
            {
                "id": identifier,
                "name": name or None,
                "image": image or None,
                "state": state,
                "status": str(row.get("Status") or "").strip() or None,
                "running": (state or "").casefold() == "running",
                "ports": str(row.get("Ports") or "").strip() or None,
                "created": str(row.get("RunningFor") or row.get("CreatedAt") or "").strip() or None,
            }
        )
    total = len(items)
    limited = items[:limit]
    return {
        "total": total,
        "returned": len(limited),
        "truncated": total > len(limited),
        "filter": filter_text or None,
        "items": limited,
    }


def _list_images(*, filter_text: str, limit: int) -> dict[str, Any]:
    result = _run([_docker_binary(), "images", "--format", "{{json .}}"])
    if result.returncode != 0:
        _raise_failure(result, code="docker_images_failed")
    rows = _parse_json_lines(result.stdout or "")
    needle = filter_text.casefold()
    items: list[dict[str, Any]] = []
    for row in rows:
        repository = str(row.get("Repository") or "").strip() or "<none>"
        tag = str(row.get("Tag") or "").strip() or "<none>"
        identifier = _short_id(row.get("ID"))
        if needle and not any(
            needle in part.casefold() for part in (repository, tag, identifier or "")
        ):
            continue
        items.append(
            {
                "id": identifier,
                "repository": repository,
                "tag": tag,
                "dangling": repository == "<none>" or tag == "<none>",
                "size": str(row.get("Size") or "").strip() or None,
                "created": str(row.get("CreatedSince") or row.get("CreatedAt") or "").strip() or None,
            }
        )
    total = len(items)
    limited = items[:limit]
    return {
        "total": total,
        "returned": len(limited),
        "truncated": total > len(limited),
        "filter": filter_text or None,
        "items": limited,
    }


def _read_logs(*, container: Any, tail: Any) -> dict[str, Any]:
    target = _validate_container(container, action="logs")
    count = ops.as_int(tail, field="tail", minimum=1, maximum=_MAX_TAIL)
    result = _run([_docker_binary(), "logs", "--tail", str(count), target])
    if result.returncode != 0:
        _raise_failure(result, container=target, code="docker_logs_failed")
    stdout, stdout_cut = ops.clip_text(result.stdout or "", max_lines=_MAX_TAIL, max_chars=_MAX_LOG_CHARS)
    stderr, stderr_cut = ops.clip_text(result.stderr or "", max_lines=_MAX_TAIL, max_chars=_MAX_LOG_CHARS)
    return {
        "container": target,
        "tail": count,
        "stdout": stdout,
        "stderr": stderr,
        "truncated": stdout_cut or stderr_cut,
        "empty": not (stdout.strip() or stderr.strip()),
    }


def _daemon_status() -> dict[str, Any]:
    result = _run([_docker_binary(), "info", "--format", "{{json .}}"])
    if result.returncode != 0:
        _raise_failure(result, code="docker_status_failed")
    try:
        info = json.loads(result.stdout or "")
    except ValueError as exc:
        raise ops.OpsError(
            "docker_status_failed",
            detail=f"ответ docker info не является JSON ({exc})",
        ) from exc
    if not isinstance(info, dict):
        raise ops.OpsError("docker_status_failed", detail="ответ docker info не является объектом")
    return {
        "engine": {
            "version": info.get("ServerVersion"),
            "operating_system": info.get("OperatingSystem"),
            "architecture": info.get("Architecture"),
            "driver": info.get("Driver"),
            "cpus": _int_or_none(info.get("NCPU")),
            "memory_bytes": _int_or_none(info.get("MemTotal")),
        },
        "containers": {
            "total": _int_or_none(info.get("Containers")),
            "running": _int_or_none(info.get("ContainersRunning")),
            "paused": _int_or_none(info.get("ContainersPaused")),
            "stopped": _int_or_none(info.get("ContainersStopped")),
        },
        "images": _int_or_none(info.get("Images")),
    }


def _inspect(binary: str, container: str) -> tuple[str, dict[str, Any]]:
    """(full ID, State) for one container; a missing one is a coded error."""
    result = _run([binary, "inspect", "--format", "{{.Id}}|{{json .State}}", container])
    if result.returncode != 0:
        _raise_failure(result, container=container, code="docker_inspect_failed")
    text = (result.stdout or "").strip()
    identifier, separator, state_text = text.partition("|")
    if not separator or not identifier.strip():
        raise ops.OpsError(
            "docker_inspect_failed",
            container=container,
            detail="docker inspect не вернул ID контейнера",
        )
    try:
        state = json.loads(state_text)
    except ValueError as exc:
        raise ops.OpsError(
            "docker_inspect_failed",
            container=container,
            detail=f"состояние контейнера не является JSON ({exc})",
        ) from exc
    if not isinstance(state, dict):
        raise ops.OpsError(
            "docker_inspect_failed",
            container=container,
            detail="состояние контейнера не является объектом",
        )
    return identifier.strip(), state


def _state_summary(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": state.get("Status"),
        "running": bool(state.get("Running")),
        "paused": bool(state.get("Paused")),
        "restarting": bool(state.get("Restarting")),
        "exit_code": _int_or_none(state.get("ExitCode")),
    }


def _change_container(action: str, *, container: Any, confirm: Any) -> dict[str, Any]:
    target = _validate_container(container, action=action)
    binary = _docker_binary()
    before_id, before_state = _inspect(binary, target)

    verb = {"start": "запуск", "stop": "остановка", "restart": "перезапуск"}[action]
    refusal = ops.require_confirmation(
        "docker_control",
        {
            "action": action,
            "container": target,
            "id": _short_id(before_id),
            "state_before": before_state.get("Status"),
            "command": f"docker {action} {target}",
        },
        confirm=confirm,
        subject=f"{verb} контейнера {target}",
        description=(
            "Docker выполнит операцию с одним контейнером по точному имени или ID. "
            "Несохранённые данные внутри контейнера могут быть потеряны при остановке."
        ),
    )
    if refusal is not None:
        return {"__refusal__": refusal}

    # Consent took time: a removed and re-created container under the same name
    # is a different workload and must not receive the approved action.
    after_id, _ = _inspect(binary, target)
    if after_id != before_id:
        raise ops.OpsError("container_replaced", container=target)

    result = _run([binary, action, target], timeout=LIFECYCLE_TIMEOUT)
    if result.returncode != 0:
        _raise_failure(result, container=target, code=f"docker_{action}_failed")

    verified = False
    final_state: dict[str, Any] = {}
    hint = None
    try:
        final_id, final_state = _inspect(binary, target)
        verified = final_id == before_id
        if not verified:
            hint = (
                "Контейнер был заменён во время операции: состояние ниже относится "
                "к новому контейнеру с тем же именем."
            )
    except ops.OpsError:
        hint = (
            "Команда принята, но состояние контейнера прочитать не удалось; "
            "проверьте его действием list."
        )

    payload: dict[str, Any] = {
        "action": action,
        "container": target,
        "id": _short_id(before_id),
        "state_before": before_state.get("Status"),
        "state_after": final_state.get("Status"),
        "verified": verified,
        "command": f"docker {action} {target}",
    }
    if final_state:
        payload["running"] = bool(final_state.get("Running"))
        payload["exit_code"] = _int_or_none(final_state.get("ExitCode"))
        if action == "start" and not payload["running"]:
            hint = hint or "Docker принял команду, но контейнер не перешёл в состояние running."
        if action == "stop" and payload["running"]:
            hint = hint or "Docker принял команду, но контейнер всё ещё работает."
    if hint:
        payload["hint"] = hint
    return payload


def docker_control_tool(
    action: str,
    *,
    container: Any = None,
    filter_text: str = "",
    tail: Any = _DEFAULT_TAIL,
    limit: Any = _DEFAULT_LIST,
    confirm: Any = False,
) -> str:
    """Run one Docker action and return the shared ops JSON envelope."""
    try:
        name = str(action or "").strip().lower()
        if name == "list":
            count = ops.as_int(limit, field="limit", minimum=1, maximum=_MAX_LIST)
            return ops.ok_result(
                action="list",
                **_list_containers(
                    filter_text=str(filter_text or "").strip()[:200],
                    limit=count,
                ),
            )
        if name == "images":
            count = ops.as_int(limit, field="limit", minimum=1, maximum=_MAX_LIST)
            return ops.ok_result(
                action="images",
                **_list_images(
                    filter_text=str(filter_text or "").strip()[:200],
                    limit=count,
                ),
            )
        if name == "logs":
            return ops.ok_result(action="logs", **_read_logs(container=container, tail=tail))
        if name == "status":
            return ops.ok_result(action="status", **_daemon_status())
        if name in {"start", "stop", "restart"}:
            payload = _change_container(name, container=container, confirm=confirm)
            if "__refusal__" in payload:
                return payload["__refusal__"]
            return ops.ok_result(**payload)
        raise ops.OpsError("docker_action_invalid", action=str(action))
    except ops.OpsError as exc:
        return ops.error_from(exc)
    except Exception as exc:  # noqa: BLE001 - a tool call must always return its JSON envelope
        return ops.error_result("internal_error", detail=f"{type(exc).__name__}: {exc}")


def _handle_docker_control(args: dict[str, Any], **_: Any) -> str:
    return docker_control_tool(
        args.get("action", ""),
        container=args.get("container"),
        filter_text=args.get("filter", ""),
        tail=args.get("tail", _DEFAULT_TAIL),
        limit=args.get("limit", _DEFAULT_LIST),
        confirm=args.get("confirm", False),
    )


registry.register(
    name="docker_control",
    toolset="prism_system",
    schema=_SCHEMA,
    handler=_handle_docker_control,
    description=(
        "List Docker containers and images, read one container's logs, report daemon status, "
        "and start/stop/restart one container with confirm=true and a Prism approval card; "
        "docker_unavailable when the CLI is missing."
    ),
    emoji="🐳",
)
