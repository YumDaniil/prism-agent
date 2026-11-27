"""AcroForm reading and filling for Prism, with a re-read verification.

The tool has two actions:

* ``read`` lists every AcroForm field with its fully qualified name, type and
  current value;
* ``fill`` writes a **new** PDF with text fields and checkboxes filled, then
  reopens the produced file and compares every requested value before the
  temporary file atomically replaces the destination.

``pypdf`` is the only PDF dependency.  It is already declared by the lazy
``documents.pdf`` feature (BSD-3-Clause, about 4 MB installed), so nothing is
vendored and no new dependency is introduced.  Every write goes through the
same one-time Prism approval bridge as the other document tools.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any, Callable

from tools import prism_documents_common as common
from tools.prism_documents_common import (
    DocumentToolError,
    ok_json,
    require_module,
    resolve_input,
    resolve_output,
)
from tools.prism_workspace import PrismWorkspaceScopeError
from tools.registry import registry

logger = logging.getLogger(__name__)

PDF_FORMS_MESSAGES: dict[str, str] = {
    "pdf_forms_read_failed": "Не удалось прочитать PDF-форму: {detail}",
    "pdf_forms_action_invalid": (
        "Неизвестное действие «{action}»; допустимо: read, fill"
    ),
    "pdf_encrypted": "PDF защищён паролем; работа с формой без пароля невозможна",
    "pdf_forms_missing": "В PDF нет полей AcroForm (форма не найдена)",
    "pdf_source_invalid": "Файл не является PDF: {path}",
    "pdf_output_required": "Укажите путь для нового PDF (output)",
    "pdf_output_same_as_input": (
        "Исходный и новый PDF совпадают: {path}. Укажите другой путь — "
        "форма заполняется в новый файл, исходник не изменяется"
    ),
    "pdf_output_exists": (
        "Файл уже существует: {path}. Передайте overwrite=true, чтобы заменить его "
        "после подтверждения"
    ),
    "pdf_fields_required": "Передайте непустой объект fields: имя поля → значение",
    "pdf_field_not_found": "Поле формы не найдено: {name}",
    "pdf_field_ambiguous": (
        "Имя поля «{name}» неоднозначно; укажите полное имя. Подходят: {allowed}"
    ),
    "pdf_field_not_fillable": (
        "Поле «{name}» имеет тип «{type}»; заполнение поддерживается только для "
        "текстовых полей и флажков"
    ),
    "pdf_field_read_only": "Поле «{name}» доступно только для чтения",
    "pdf_field_value_invalid": "Недопустимое значение для поля «{name}»: {detail}",
    "pdf_checkbox_state_unknown": (
        "Для флажка «{name}» нет состояния «{value}»; допустимо: {allowed}"
    ),
    "pdf_checkbox_no_on_state": (
        "У флажка «{name}» нет включённого состояния; заполнить его нельзя"
    ),
    "pdf_write_failed": "Не удалось записать PDF с заполненной формой: {detail}",
    "pdf_verify_failed": (
        "PDF записан, но повторное чтение не подтвердило значения полей: {detail}"
    ),
    "pdf_forms_internal": "Внутренняя ошибка инструмента PDF-форм; данные не изменены",
}

#: Field flags from the PDF specification (1-based bit numbers).
_FLAG_READ_ONLY = 1
_FLAG_REQUIRED = 2
_FLAG_MULTILINE = 1 << 12
_FLAG_PASSWORD = 1 << 13
_FLAG_RADIO = 1 << 15
_FLAG_PUSHBUTTON = 1 << 16

_SUPPORTED_FILL_TYPES = {"text", "checkbox"}
_MAX_TEXT_LENGTH = 10_000
_MAX_DETAIL_CHARS = 800


class PdfFormsError(Exception):
    """PDF-form failure with a stable machine code and a Russian message."""

    def __init__(self, code: str, **params: Any) -> None:
        self.code = code
        self.params = dict(params)
        super().__init__(pdf_forms_error_text(code, **params))


def pdf_forms_error_text(code: str, **params: Any) -> str:
    template = PDF_FORMS_MESSAGES.get(code, PDF_FORMS_MESSAGES["pdf_forms_internal"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def _bounded(text: Any, limit: int = _MAX_DETAIL_CHARS) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[-limit:]


def _error_json(code: str, message: str | None = None, **extra: Any) -> str:
    payload: dict[str, Any] = {
        "success": False,
        "code": code,
        "error": message or pdf_forms_error_text(code, **extra),
    }
    detail = extra.get("detail")
    if detail:
        payload["detail"] = _bounded(detail)
    return json.dumps(payload, ensure_ascii=False)


def pdf_forms_tool(fn: Callable[..., str]) -> Callable[..., str]:
    """Turn every failure into a JSON error; a tool call must never crash the turn."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return fn(*args, **kwargs)
        except PdfFormsError as exc:
            return _error_json(exc.code, str(exc), **exc.params)
        except DocumentToolError as exc:
            return _error_json(exc.code, str(exc))
        except PrismWorkspaceScopeError as exc:
            return _error_json(getattr(exc, "code", "workspace_unavailable"), str(exc))
        except (OSError, ValueError) as exc:
            return _error_json("pdf_forms_internal", detail=str(exc))
        except Exception as exc:  # noqa: BLE001 - one boundary for the whole tool
            logger.warning("pdf_forms failed (%s)", type(exc).__name__)
            return _error_json("pdf_forms_internal", detail=type(exc).__name__)

    return wrapper


# ── reading ─────────────────────────────────────────────────────────────────


def _pypdf() -> Any:
    return require_module("documents.pdf", "pypdf")


def _open_reader(path: Path) -> Any:
    pypdf = _pypdf()
    try:
        reader = pypdf.PdfReader(str(path))
    except Exception as exc:  # noqa: BLE001 - pypdf raises many parser types
        raise PdfFormsError("pdf_forms_read_failed", detail=_bounded(exc)) from exc
    if getattr(reader, "is_encrypted", False):
        try:
            unlocked = reader.decrypt("")
        except Exception:  # noqa: BLE001
            unlocked = 0
        if not unlocked:
            raise PdfFormsError("pdf_encrypted")
    return reader


def _require_pdf(path: Path) -> None:
    if path.suffix.lower() != ".pdf":
        raise PdfFormsError("pdf_source_invalid", path=str(path))


def _field_flags(field: Any) -> int:
    raw = field.get("/Ff") if hasattr(field, "get") else None
    if raw is None:
        raw = getattr(field, "flags", None)
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def _pdf_type(field: Any) -> str:
    try:
        raw = field.get("/FT")
    except Exception:  # noqa: BLE001
        raw = None
    if raw:
        return str(raw)
    try:
        return str(getattr(field, "field_type", "") or "")
    except Exception:  # noqa: BLE001
        return ""


def _field_type(field: Any) -> str:
    pdf_type = _pdf_type(field)
    flags = _field_flags(field)
    if pdf_type == "/Btn":
        if flags & _FLAG_PUSHBUTTON:
            return "pushbutton"
        if flags & _FLAG_RADIO:
            return "radio"
        return "checkbox"
    return {
        "/Tx": "text",
        "/Ch": "choice",
        "/Sig": "signature",
    }.get(pdf_type, "unknown")


def _clean_state(value: Any) -> str:
    return str(value or "").lstrip("/")


def _button_states(field: Any) -> list[str]:
    """Appearance states of a button, e.g. ``["Yes", "Off"]``.

    pypdf computes ``/_States_`` while reading the widget's normal appearance
    dictionary; fall back to ``/AP`` for writers that do not expose it.
    """
    states: list[str] = []
    raw = field.get("/_States_") if hasattr(field, "get") else None
    if raw is not None:
        try:
            states = [_clean_state(item) for item in raw]
        except TypeError:
            states = []
    if not states:
        try:
            normal = field["/AP"]["/N"]
            if hasattr(normal, "keys"):
                states = [_clean_state(key) for key in normal.keys()]
        except Exception:  # noqa: BLE001 - a malformed AP simply has no states
            states = []
    if not states:
        # Some producers put the appearance dictionary on the widget kids
        # instead of the field dictionary.
        try:
            for kid in field.get("/Kids", []):
                normal = kid.get_object()["/AP"]["/N"]
                if hasattr(normal, "keys"):
                    states.extend(_clean_state(key) for key in normal.keys())
        except Exception:  # noqa: BLE001
            pass
    cleaned: list[str] = []
    for state in states:
        if state and state not in cleaned:
            cleaned.append(state)
    if "Off" not in cleaned:
        cleaned.append("Off")
    return cleaned


def _choice_options(field: Any) -> list[dict[str, str]]:
    raw = field.get("/Opt") if hasattr(field, "get") else None
    if not raw:
        return []
    options: list[dict[str, str]] = []
    try:
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                options.append({"value": str(item[0]), "label": str(item[1])})
            else:
                options.append({"value": str(item), "label": str(item)})
    except TypeError:
        return []
    return options


def _field_value(field: Any, kind: str) -> Any:
    try:
        raw = field.get("/V")
    except Exception:  # noqa: BLE001
        raw = None
    if raw is None and kind in {"checkbox", "radio"}:
        # A widget may carry only its appearance state (/AS); that is the
        # value the user actually sees.
        try:
            raw = field.get("/AS")
            if raw is None:
                for kid in field.get("/Kids", []):
                    raw = kid.get_object().get("/AS")
                    if raw is not None:
                        break
        except Exception:  # noqa: BLE001
            raw = None
    if raw is None:
        return None
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if kind in {"checkbox", "radio"}:
        return _clean_state(raw)
    return str(raw)


def _describe_field(name: str, field: Any) -> dict[str, Any]:
    kind = _field_type(field)
    flags = _field_flags(field)
    described: dict[str, Any] = {
        "name": name,
        "type": kind,
        "pdf_type": _pdf_type(field),
        "value": _field_value(field, kind),
        "read_only": bool(flags & _FLAG_READ_ONLY),
        "required": bool(flags & _FLAG_REQUIRED),
    }
    try:
        alternate = field.get("/TU")
    except Exception:  # noqa: BLE001
        alternate = None
    if alternate:
        described["alternate_name"] = str(alternate)
    if kind == "checkbox":
        described["checked"] = described["value"] not in {None, "", "Off"}
        described["states"] = _button_states(field)
    elif kind == "radio":
        described["states"] = _button_states(field)
    elif kind == "choice":
        options = _choice_options(field)
        if options:
            described["options"] = options
    elif kind == "text":
        described["multiline"] = bool(flags & _FLAG_MULTILINE)
        described["password"] = bool(flags & _FLAG_PASSWORD)
    return described


def _read_fields(reader: Any) -> dict[str, Any]:
    try:
        fields = reader.get_fields()
    except Exception as exc:  # noqa: BLE001
        raise PdfFormsError("pdf_forms_read_failed", detail=_bounded(exc)) from exc
    if not fields:
        raise PdfFormsError("pdf_forms_missing")
    return fields


def pdf_forms_read(input_path: str, *, task_id: str = "default") -> str:
    """Return every AcroForm field with its name, type and current value."""
    source = resolve_input(input_path, task_id)
    _require_pdf(source)
    reader = _open_reader(source)
    fields = _read_fields(reader)
    described = [_describe_field(name, fields[name]) for name in sorted(fields)]
    return ok_json(
        action="read",
        path=str(source),
        page_count=len(reader.pages),
        field_count=len(described),
        fields=described,
        verification={"verified": True, "source": "pypdf", "field_count": len(described)},
    )


# ── filling ─────────────────────────────────────────────────────────────────


def _resolve_field_name(requested: str, fields: dict[str, Any]) -> str:
    """Accept a full name or an unambiguous leaf name (``person.name`` → ``name``)."""
    if requested in fields:
        return requested
    leaf_matches = [name for name in fields if name.rsplit(".", 1)[-1] == requested]
    if len(leaf_matches) == 1:
        return leaf_matches[0]
    if len(leaf_matches) > 1:
        raise PdfFormsError(
            "pdf_field_ambiguous",
            name=requested,
            allowed=", ".join(sorted(leaf_matches)),
        )
    raise PdfFormsError("pdf_field_not_found", name=requested)


def _on_state(states: list[str], name: str) -> str:
    for preferred in ("Yes", "On", "1", "True", "Checked"):
        for state in states:
            if state.lower() == preferred.lower() and state != "Off":
                return state
    for state in states:
        if state != "Off":
            return state
    raise PdfFormsError("pdf_checkbox_no_on_state", name=name)


def _normalize_text(value: Any, name: str) -> str:
    if value is None or isinstance(value, bool):
        raise PdfFormsError(
            "pdf_field_value_invalid", name=name, detail="ожидалась строка"
        )
    if isinstance(value, (int, float)):
        text = str(value)
    elif isinstance(value, str):
        text = value
    else:
        raise PdfFormsError(
            "pdf_field_value_invalid", name=name, detail="ожидалась строка"
        )
    if len(text) > _MAX_TEXT_LENGTH:
        raise PdfFormsError(
            "pdf_field_value_invalid",
            name=name,
            detail=f"текст длиннее {_MAX_TEXT_LENGTH} символов",
        )
    return text


def _normalize_checkbox(value: Any, name: str, states: list[str]) -> str:
    if isinstance(value, bool):
        return _on_state(states, name) if value else "Off"
    token = str(value or "").strip()
    if not token:
        raise PdfFormsError(
            "pdf_field_value_invalid", name=name, detail="ожидалось true/false или имя состояния"
        )
    lowered = _clean_state(token).lower()
    if lowered in {"true", "on", "yes", "1", "checked"}:
        return _on_state(states, name)
    if lowered in {"false", "off", "no", "0", "unchecked"}:
        return "Off"
    for state in states:
        if state.lower() == lowered:
            return state
    raise PdfFormsError(
        "pdf_checkbox_state_unknown",
        name=name,
        value=token,
        allowed=", ".join(states),
    )


def _build_plan(
    fields: dict[str, Any], requested: dict[str, Any]
) -> list[dict[str, Any]]:
    plan: list[dict[str, Any]] = []
    seen: set[str] = set()
    for requested_name, value in requested.items():
        if not isinstance(requested_name, str) or not requested_name.strip():
            raise PdfFormsError(
                "pdf_field_value_invalid", name=requested_name, detail="пустое имя поля"
            )
        name = _resolve_field_name(requested_name.strip(), fields)
        if name in seen:
            raise PdfFormsError(
                "pdf_field_value_invalid", name=name, detail="поле указано дважды"
            )
        seen.add(name)
        field = fields[name]
        kind = _field_type(field)
        if kind not in _SUPPORTED_FILL_TYPES:
            raise PdfFormsError("pdf_field_not_fillable", name=name, type=kind)
        if _field_flags(field) & _FLAG_READ_ONLY:
            raise PdfFormsError("pdf_field_read_only", name=name)
        if kind == "text":
            normalized = _normalize_text(value, name)
        else:
            normalized = _normalize_checkbox(value, name, _button_states(field))
        plan.append(
            {
                "name": name,
                "type": kind,
                "value": normalized,
                "raw": normalized if kind == "text" else f"/{normalized}",
            }
        )
    return plan


def _temp_output(output: Path) -> Path:
    return output.parent / f".{output.stem}.prism-pdf-forms-{uuid.uuid4().hex[:10]}.pdf"


def _discard(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _verify_filled(path: Path, plan: list[dict[str, Any]], expected_pages: int) -> None:
    """Reopen *path* and compare each requested field with the value we wrote."""
    reader = _open_reader(path)
    page_count = len(reader.pages)
    if page_count != expected_pages:
        raise PdfFormsError(
            "pdf_verify_failed",
            detail=f"страниц {page_count}, ожидалось {expected_pages}",
        )
    try:
        fields = _read_fields(reader)
    except PdfFormsError as exc:
        raise PdfFormsError("pdf_verify_failed", detail=str(exc)) from exc
    for item in plan:
        field = fields.get(item["name"])
        if field is None:
            raise PdfFormsError(
                "pdf_verify_failed", detail=f"поле «{item['name']}» исчезло после записи"
            )
        actual = _field_value(field, item["type"])
        expected = item["value"]
        if item["type"] == "checkbox":
            actual = _clean_state(actual)
        if str(actual) != str(expected):
            raise PdfFormsError(
                "pdf_verify_failed",
                detail=(
                    f"поле «{item['name']}»: ожидалось «{expected}», "
                    f"получено «{actual}»"
                ),
            )


def pdf_forms_fill(
    input_path: str,
    output_path: str,
    fields: dict[str, Any] | None,
    *,
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Fill text fields and checkboxes into a new PDF and verify it by re-reading."""
    source = resolve_input(input_path, task_id)
    _require_pdf(source)
    if not isinstance(fields, dict) or not fields:
        raise PdfFormsError("pdf_fields_required")
    target = resolve_output(output_path, task_id)
    if target == source:
        raise PdfFormsError("pdf_output_same_as_input", path=str(target))
    if target.exists() and not overwrite:
        raise PdfFormsError("pdf_output_exists", path=str(target))

    reader = _open_reader(source)
    page_count = len(reader.pages)
    field_map = _read_fields(reader)
    plan = _build_plan(field_map, fields)

    preview = (
        f"Заполнить PDF-форму «{source.name}»: полей — {len(plan)}.\n"
        + common.preview_lines(f"{item['name']}: {item['value']}" for item in plan)
    )
    common.request_write_approval("pdf_forms", [target], task_id=task_id, preview=preview)

    pypdf = _pypdf()
    temp = _temp_output(target)
    try:
        try:
            writer = pypdf.PdfWriter(clone_from=str(source))
            writer.update_page_form_field_values(
                None,
                {item["name"]: item["raw"] for item in plan},
                auto_regenerate=True,
            )
            with temp.open("wb") as handle:
                writer.write(handle)
        except PdfFormsError:
            raise
        except Exception as exc:  # noqa: BLE001 - pypdf writer errors are heterogeneous
            raise PdfFormsError("pdf_write_failed", detail=_bounded(exc)) from exc
        if not temp.exists() or temp.stat().st_size <= 0:
            raise PdfFormsError("pdf_write_failed", detail="пустой файл результата")
        _verify_filled(temp, plan, page_count)
        try:
            os.replace(temp, target)
        except OSError as exc:
            raise PdfFormsError("pdf_write_failed", detail=_bounded(exc)) from exc
        # A second read of the installed file proves the rename did not damage it.
        _verify_filled(target, plan, page_count)
    finally:
        if temp.exists():
            _discard(temp)

    return ok_json(
        action="fill",
        path=str(target),
        input=str(source),
        output=str(target),
        page_count=page_count,
        filled_count=len(plan),
        fields=[
            {"name": item["name"], "type": item["type"], "value": item["value"]}
            for item in plan
        ],
        verification={
            "verified": True,
            "source": "pypdf_re-read",
            "page_count": page_count,
            "field_count": len(plan),
        },
    )


# ── dispatcher ──────────────────────────────────────────────────────────────


@pdf_forms_tool
def pdf_forms_action(
    action: str,
    input: str = "",
    *,
    output: str | None = None,
    fields: dict[str, Any] | None = None,
    overwrite: bool = False,
    task_id: str = "default",
) -> str:
    """Run ``read`` or ``fill`` and return JSON with absolute paths."""
    chosen = str(action or "").strip().lower()
    if chosen == "read":
        return pdf_forms_read(input, task_id=task_id)
    if chosen == "fill":
        if not output:
            raise PdfFormsError("pdf_output_required")
        return pdf_forms_fill(
            input,
            output,
            fields,
            overwrite=bool(overwrite),
            task_id=task_id,
        )
    raise PdfFormsError(
        "pdf_forms_action_invalid",
        action=chosen or "(пусто)",
    )


def _handle_pdf_forms(args: dict[str, Any], **kwargs: Any) -> str:
    return pdf_forms_action(
        str(args.get("action") or "read"),
        str(args.get("input") or ""),
        output=args.get("output"),
        fields=args.get("fields"),
        overwrite=bool(args.get("overwrite", False)),
        task_id=kwargs.get("task_id") or "default",
    )


_PDF_FORMS_SCHEMA = {
    "name": "pdf_forms",
    "description": (
        "Read and fill AcroForm fields in a PDF. action=read lists every field "
        "with its fully qualified name, type (text/checkbox/radio/choice/"
        "signature), current value and flags. action=fill writes a NEW PDF with "
        "text fields and checkboxes filled, then reopens it to verify every "
        "value; the source PDF is never modified. Every write requires a "
        "one-time Prism confirmation; replacing an existing file also needs "
        "overwrite=true. Password-protected PDFs are reported, not bypassed."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["read", "fill"],
                "default": "read",
                "description": "read lists fields; fill writes a new filled PDF.",
            },
            "input": {
                "type": "string",
                "description": "Source PDF path, absolute or relative to the Prism workspace.",
            },
            "output": {
                "type": "string",
                "description": "New PDF path for action=fill; must differ from input.",
            },
            "fields": {
                "type": "object",
                "description": (
                    "For action=fill: field name → value. Text fields take a "
                    "string; checkboxes take true/false or an appearance state "
                    "such as \"Yes\"/\"Off\"."
                ),
                "additionalProperties": {},
            },
            "overwrite": {
                "type": "boolean",
                "default": False,
                "description": "Allow replacing an existing output file (still confirmation-gated).",
            },
        },
        "required": ["action", "input"],
        "additionalProperties": False,
    },
}


registry.register(
    name="pdf_forms",
    # A dedicated toolset keeps the existing document routing contract intact;
    # the parent turn wires this name into documents_write where it belongs.
    toolset="prism_pdf_forms",
    schema=_PDF_FORMS_SCHEMA,
    handler=_handle_pdf_forms,
    description="Read AcroForm fields and fill text/checkbox values into a verified new PDF.",
    emoji="📝",
)

__all__ = [
    "PDF_FORMS_MESSAGES",
    "PdfFormsError",
    "pdf_forms_action",
    "pdf_forms_error_text",
    "pdf_forms_fill",
    "pdf_forms_read",
    "pdf_forms_tool",
    "_PDF_FORMS_SCHEMA",
]
