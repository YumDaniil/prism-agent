"""Prism keyless web tools: request, download, parse, status, feed.

All five share :mod:`tools.prism_web_common`'s SSRF-safe transport. POST bodies
and downloaded files require a one-time Prism confirmation; GET/HEAD/parse/feed
are read-only. Response cookies and auth headers never reach the model.

A local DNS refusal is classified with the same public DoH verdict as
``dns_lookup``: a name the public resolver also calls nonexistent is returned as
``code="nxdomain"`` ("домен не существует") and never retried server-side, a
domain that exists publicly keeps ``dns_error``/``domain_filtered=true`` with
the local-filter text, and an unavailable DoH check stays neutral.
"""

from __future__ import annotations

import errno
import json
import os
import re
import shutil
import tempfile
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree

from tools import prism_web_common as common
from tools.prism_web_common import (
    DEFAULT_MAX_BYTES,
    FALLBACK_ERROR_CODES,
    MAX_DOWNLOAD_BYTES,
    Fetched,
    WebToolError,
    approval_error,
    coerce_limit,
    content_type_family,
    display_url,
    error_from_exception,
    fetch,
    fetch_with_fallback,
    json_error,
    local_error_payload,
    normalize_url,
    safe_response_headers,
    sanitize_request_headers,
    server_source_fields,
    strip_html_fragment,
)
from tools.registry import registry

_MAX_PARSE_CHARS = 100_000
_DEFAULT_PARSE_CHARS = 20_000


# ── approvals ────────────────────────────────────────────────────────────────

def _approve(tool_name: str, arguments: dict[str, Any], description: str) -> str | None:
    """Run the one-time Prism approval card; return a JSON error or None."""
    try:
        from tools.prism_action_approval import request_prism_action_approval
    except Exception:
        return json_error("approval_unavailable")
    try:
        blocked = request_prism_action_approval(tool_name, arguments, description=description)
    except Exception:
        return json_error("approval_unavailable")
    return approval_error(blocked) if blocked else None


def _server_timeout(value: Any, minimum: float) -> float:
    """Server-path budget: at least *minimum* seconds even for a tiny caller timeout."""
    try:
        return max(float(value), minimum)
    except (TypeError, ValueError):
        return minimum


def _preview_args(**values: Any) -> dict[str, Any]:
    """Bound what the approval preview has to serialize (large bodies summarized)."""
    return {key: value for key, value in values.items() if value is not None}


_SENSITIVE_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization", "x-api-key", "api-key"})


def _headers_preview(headers: dict[str, Any] | None) -> dict[str, str] | None:
    """Header names for the approval card, with credential values redacted."""
    if not headers:
        return None
    return {
        str(name): "***" if str(name).lower() in _SENSITIVE_HEADERS else str(value)
        for name, value in headers.items()
    }


def _no_response(result: str) -> str:
    """Mark an error payload as ``ok=false``: no HTTP response was received.

    ``ok`` answers "did the exchange complete with a response?", not "was the
    status 2xx?".  A 404/500 is a completed exchange (``ok=true``,
    ``http_ok=false``); a request that never produced a response — transport
    failure or a refused/invalid request — is the only case where ``ok`` is
    false.
    """
    try:
        payload = json.loads(result)
    except ValueError:
        return result
    if not isinstance(payload, dict):
        return result
    payload["ok"] = False
    payload.setdefault("http_ok", False)
    payload.setdefault("status", None)
    return json.dumps(payload, ensure_ascii=False)


# ── web_request ──────────────────────────────────────────────────────────────

def _normalized_json_body(value: Any) -> tuple[Any, str | None]:
    """Parse a JSON *string* once so the transport cannot serialize it twice.

    ``httpx`` treats ``json=`` as a Python object and calls ``json.dumps`` on it.
    A caller may hand over the already-serialized ``'{"a": 1}'``; passing that
    string straight through produced a quoted JSON string (12 bytes instead of
    7).  Parsing first restores the intended object.
    """
    if isinstance(value, str):
        try:
            return json.loads(value), None
        except ValueError:
            return None, "json_invalid"
    return value, None


def web_request_tool(
    url: str,
    method: str = "GET",
    headers: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    data: dict[str, Any] | None = None,
    timeout: float = 20.0,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> str:
    """GET or POST one URL and return status, safe headers, and capped body.

    ``ok`` is true for any received HTTP response (a 404 included);
    ``http_ok`` tells whether that status is 200-399.  ``ok`` is false only
    when no response arrived.
    """
    method = str(method or "GET").strip().upper()
    if method not in {"GET", "POST"}:
        return _no_response(json_error("method_invalid"))
    if method == "GET" and (json_body is not None or data is not None):
        return _no_response(json_error("body_on_get"))
    if method == "POST" and json_body is not None:
        json_body, body_error = _normalized_json_body(json_body)
        if body_error:
            return _no_response(json_error(body_error))
    if method == "POST":
        try:
            preview_url = normalize_url(url)
            preview_headers = sanitize_request_headers(headers)
        except WebToolError as exc:
            return _no_response(json_error(exc.code, **exc.params))
        body_hint = ""
        if json_body is not None:
            try:
                size = len(json.dumps(json_body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            except (TypeError, ValueError):
                size = 0
            body_hint = f", JSON {size} байт"
        elif data is not None:
            body_hint = f", форма {len(data)} полей"
        blocked = _approve(
            "web_request",
            _preview_args(url=preview_url, method=method, headers=_headers_preview(preview_headers), params=params,
                          json_body_chars=body_hint or None, data_keys=sorted(data)[:20] if data else None),
            f"Отправить POST-запрос на {display_url(preview_url)}{body_hint}. "
            "Запрос может изменить состояние внешнего сервиса.",
        )
        if blocked:
            return _no_response(blocked)
    try:
        if method == "GET":
            # Read-only requests may retry once through the server-side path
            # when the local resolver/TLS stack cannot complete the exchange.
            # The server leg is raw: web_request returns the body as the origin
            # sent it, so XML/JSON/text/octet-stream are never markdown-escaped
            # and the real content type survives.
            fetched = fetch_with_fallback(
                url,
                method=method,
                headers=headers,
                params=params,
                timeout=timeout,
                max_bytes=max_bytes,
                server_raw=True,
                transport=fetch,
            )
        else:
            # A POST cannot be replayed by the GET-only server path without
            # silently changing the request; keep it local and say so.
            fetched = fetch(
                url,
                method=method,
                headers=headers,
                params=params,
                json_body=json_body,
                form=data,
                timeout=timeout,
                max_bytes=max_bytes,
            )
    except Exception as exc:
        return _no_response(error_from_exception(exc))
    payload: dict[str, Any] = {
        "ok": True,
        "http_ok": 200 <= fetched.status < 400,
        "status": fetched.status,
        "source": fetched.transport,
        "final_url": display_url(fetched.final_url),
        "redirects": [display_url(item) for item in fetched.redirects],
        "headers": safe_response_headers(fetched.headers),
        "content_type": fetched.content_type,
        "elapsed_ms": fetched.elapsed_ms,
        "truncated": fetched.truncated,
        "body": fetched.text(),
    }
    payload.update(server_source_fields(fetched))
    family = content_type_family(fetched.content_type)
    payload["content_kind"] = family
    if family == "binary":
        payload["binary"] = True
        payload["body"] = ""
        payload["body_bytes"] = len(fetched.body)
    elif fetched.body and family in {"json", "text"}:
        try:
            payload["json"] = json.loads(fetched.text())
        except (ValueError, TypeError):
            pass
    return json.dumps(payload, ensure_ascii=False)


# ── web_download ─────────────────────────────────────────────────────────────

def _filename_from_disposition(value: str) -> str:
    """Pick ``filename*`` first, then ``filename``; return a bare basename."""
    if not value:
        return ""
    match = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", value, re.IGNORECASE)
    if match:
        return unquote(match.group(1).strip().strip('"'))
    match = re.search(r'filename\s*=\s*"([^"]+)"', value, re.IGNORECASE)
    if not match:
        match = re.search(r"filename\s*=\s*([^;]+)", value, re.IGNORECASE)
    return match.group(1).strip().strip('"') if match else ""


def _safe_filename(value: str) -> str:
    """Bare, control-free filename; path separators can never escape the folder."""
    name = Path(str(value or "").replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    name = re.sub(r"\s+", " ", name)
    if not name or name in {".", ".."}:
        return ""
    if len(name) > 180:
        stem, dot, suffix = name.rpartition(".")
        name = f"{stem[:170]}{dot}{suffix[:9]}" if dot and len(suffix) <= 9 else name[:180]
    return name


def _filename_from_url(url: str) -> str:
    try:
        path = urlsplit(url).path
    except ValueError:
        return ""
    return _safe_filename(unquote(path.rsplit("/", 1)[-1]))


def _resolve_download_path(raw_path: str | None, filename: str, task_id: str) -> Path:
    """Resolve the destination under the user's home (absolute paths as given).

    Relative paths are anchored to ``Path.home()`` *before* any filesystem
    check and never to the process cwd: the desktop app runs with ``cwd="/"``
    and its default workspace scope is ``/``, so ``Path("Downloads")`` used to
    become ``/Downloads`` and the staging file landed in ``/.prism-download-…``
    ("Read-only file system").  Absolute paths are honoured as given and then
    validated against the turn's scope (or home when no scope is set).
    """
    from tools.prism_workspace import (
        PrismWorkspaceScopeError,
        resolve_workspace_path,
        workspace_scope_root,
    )

    scope = workspace_scope_root(task_id)
    home = Path.home()
    # A project scope is a real destination root; "/" is whole-disk access and
    # must not turn a bare "Downloads" into a write to the read-only root.
    base = scope if scope is not None and scope != Path("/") else home

    if not raw_path:
        folder = base / "Downloads"
        if not folder.is_dir():
            folder = base
        return folder / filename

    raw_text = str(raw_path)
    wants_directory = raw_text.endswith(("/", os.sep))
    candidate = Path(raw_text).expanduser()
    if not candidate.is_absolute():
        # Relative paths always start at home, never at the process cwd.
        candidate = home / candidate
    candidate = candidate.resolve(strict=False)
    # Re-check after anchoring: "Downloads" is a folder in $HOME, not a file.
    if wants_directory or candidate.is_dir():
        candidate = candidate / filename

    if scope is not None:
        try:
            return resolve_workspace_path(candidate, task_id)
        except PrismWorkspaceScopeError as exc:
            code = getattr(exc, "code", "") or ""
            if code == "path_outside_workspace":
                raise WebToolError("download_outside_workspace", path=str(raw_path)) from exc
            raise WebToolError("download_path_invalid", path=str(raw_path)) from exc
    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(home.resolve(strict=False)):
        raise WebToolError("download_outside_workspace", path=str(raw_path))
    return resolved


def _download_temp_file(target: Path) -> tuple[int, Path]:
    """Create the staging file beside *target*, falling back to the OS temp dir.

    ``tempfile.mkstemp`` without ``dir`` uses ``tempfile.gettempdir()``; when
    ``TMPDIR`` is unusable Python may pick ``/`` and the whole download dies
    with "Read-only file system: '/.prism-download-…'".  Staging next to the
    destination keeps the final rename atomic; ``/`` is never a candidate.
    """
    candidates: list[Path] = []
    if target.parent != Path("/"):
        candidates.append(target.parent)
    system_temp = Path(tempfile.gettempdir())
    if system_temp != Path("/") and system_temp.is_dir() and system_temp not in candidates:
        candidates.append(system_temp)
    last_error: OSError | None = None
    for folder in candidates:
        try:
            descriptor, raw_temp = tempfile.mkstemp(
                prefix=".prism-download-", dir=str(folder)
            )
            return descriptor, Path(raw_temp)
        except OSError as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise OSError(errno.EROFS, "no writable directory for the download staging file")


def _install_download(temp_path: Path, target: Path) -> None:
    """Move a staged download into place, across filesystems when needed."""
    try:
        os.replace(temp_path, target)
    except OSError as exc:
        if getattr(exc, "errno", None) != errno.EXDEV:
            raise
        shutil.copyfile(temp_path, target)
        try:
            temp_path.unlink()
        except OSError:
            pass


def _unique_target(target: Path, overwrite: bool) -> Path:
    if not target.exists():
        return target
    if overwrite:
        return target
    raise WebToolError("download_exists", path=str(target))


#: Extensions whose server-side extraction returns text, not the original file.
#: A decoded text body must never be saved under one of these names.
_BINARY_DOWNLOAD_SUFFIXES = frozenset({
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg", ".ico", ".bmp",
    ".pdf", ".zip", ".rar", ".7z", ".gz", ".tar", ".bz2", ".xz",
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".mp4", ".mov", ".avi", ".mkv",
    ".webm", ".wmv", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".exe", ".dmg", ".pkg", ".apk", ".doc", ".docx", ".xls", ".xlsx",
    ".ppt", ".pptx", ".epub",
})


def _download_cap(value: Any) -> int:
    try:
        return max(1, min(MAX_DOWNLOAD_BYTES, int(value)))
    except (TypeError, ValueError):
        return MAX_DOWNLOAD_BYTES


def _server_download_usable(url: str, fetched: Fetched | None, max_bytes: int) -> bool:
    """True when the server path returned text that can honestly be saved as a file."""
    cap = _download_cap(max_bytes)
    if fetched is None or fetched.truncated or not fetched.body:
        return False
    if len(fetched.body) > cap:
        return False
    if content_type_family(fetched.content_type) == "binary":
        return False
    suffix = Path(urlsplit(url).path).suffix.lower()
    return suffix not in _BINARY_DOWNLOAD_SUFFIXES


def web_download_tool(
    url: str,
    path: str | None = None,
    filename: str | None = None,
    overwrite: bool = False,
    timeout: float = 30.0,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    task_id: str | None = None,
) -> str:
    """Download one URL into the Prism workspace; requires a one-time approval."""
    try:
        requested = normalize_url(url)
    except WebToolError as exc:
        return json_error(exc.code, **exc.params)
    blocked = _approve(
        "web_download",
        _preview_args(url=requested, path=path, filename=filename, overwrite=bool(overwrite)),
        f"Скачать {display_url(requested)} и сохранить файл на диск. "
        "Существующий файл не перезаписывается без overwrite=true.",
    )
    if blocked:
        return blocked
    descriptor = None
    temp_path: Path | None = None
    try:
        suggested = _safe_filename(filename or "") or _filename_from_url(requested) or "download.bin"
        target = _resolve_download_path(path, suggested, str(task_id or ""))
        target = _unique_target(target, bool(overwrite))
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_path = _download_temp_file(target)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None

            def write(chunk: bytes) -> None:
                handle.write(chunk)

            try:
                fetched = fetch(
                    requested,
                    timeout=timeout,
                    max_bytes=max_bytes,
                    sink=write,
                    headers={"Accept": "*/*"},
                    allow_redirects=True,
                )
            except WebToolError as local_error:
                # The server path returns decoded text, not a byte stream, so
                # only text-like downloads can use it.  Anything else keeps the
                # original transport error.
                if local_error.code not in FALLBACK_ERROR_CODES:
                    raise
                remote = common.server_fetch(
                    requested,
                    timeout=_server_timeout(timeout, 45.0),
                    max_bytes=max_bytes,
                    local_error=local_error_payload(local_error),
                    local_reason=common.transport_failure_reason(local_error) or "",
                )
                if remote is not None:
                    cap = _download_cap(max_bytes)
                    if remote.truncated or len(remote.body) > cap:
                        raise WebToolError("response_too_large", limit=cap)
                if not _server_download_usable(requested, remote, max_bytes):
                    raise
                remote = common.with_local_error(remote, local_error)
                handle.seek(0)
                handle.truncate(0)
                handle.write(remote.body)
                fetched = remote
            handle.flush()
            os.fsync(handle.fileno())
        if fetched.truncated:
            raise WebToolError("response_too_large", limit=max_bytes)
        if fetched.status >= 400:
            raise WebToolError("http_status", status=fetched.status)
        if temp_path.stat().st_size == 0:
            raise WebToolError("download_empty")
        # Prefer the server's name unless the caller pinned one.
        if not path and not filename:
            choice = _safe_filename(_filename_from_disposition(fetched.headers.get("content-disposition", "")))
            if choice and choice != suggested:
                candidate = _unique_target(target.parent / choice, bool(overwrite))
                if candidate != target:
                    try:
                        _install_download(temp_path, candidate)
                        temp_path = None
                        target = candidate
                    except OSError:
                        pass
        if temp_path is not None:
            _install_download(temp_path, target)
            temp_path = None
        size = target.stat().st_size
        return json.dumps(
            {
                "ok": True,
                "path": str(target),
                "bytes": size,
                "source": fetched.transport,
                "content_type": fetched.content_type,
                "final_url": display_url(fetched.final_url),
                "redirects": [display_url(item) for item in fetched.redirects],
                **server_source_fields(fetched),
            },
            ensure_ascii=False,
        )
    except WebToolError as exc:
        return json_error(exc.code, **exc.params)
    except OSError as exc:
        return json_error("download_failed", detail=str(exc))
    except Exception as exc:
        return error_from_exception(exc)
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


# ── web_parse ────────────────────────────────────────────────────────────────

_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg", "canvas"})
_BLOCK_TAGS = frozenset({
    "p", "div", "section", "article", "header", "footer", "main", "aside",
    "ul", "ol", "dl", "table", "tr", "blockquote", "pre", "form", "figure",
    "h1", "h2", "h3", "h4", "h5", "h6",
})


class _HTMLDocument(HTMLParser):
    """Dependency-free HTML reader: title, description, headings, text, links."""

    def __init__(self, base_url: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.description = ""
        self.headings: list[str] = []
        self.links: list[dict[str, str]] = []
        self._seen_links: set[str] = set()
        self._in_title = False
        self._skip: list[str] = []
        self._heading_tag = ""
        self._heading_parts: list[str] = []
        self._h1_parts: list[str] = []
        self._anchor: dict[str, str] | None = None
        self._anchor_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attributes = {name.lower(): value or "" for name, value in attrs}
        if tag in _SKIP_TAGS:
            self._skip.append(tag)
            return
        if self._skip:
            return
        if tag == "title":
            self._in_title = True
            return
        if tag == "meta":
            name = (attributes.get("name") or attributes.get("property") or "").lower()
            if name in {"description", "og:description", "twitter:description"} and not self.description:
                self.description = attributes.get("content", "").strip()
            return
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._heading_tag = tag
            self._heading_parts = []
            self.parts.append("\n")
            return
        if tag == "a":
            self._anchor = {"href": attributes.get("href", "").strip()}
            self._anchor_parts = []
            return
        if tag == "br":
            self.parts.append("\n")
            return
        if tag == "li":
            self.parts.append("\n• ")
            return
        if tag in {"td", "th"}:
            self.parts.append(" | ")
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._skip:
            if self._skip[-1] == tag:
                self._skip.pop()
            return
        if tag == "title":
            self._in_title = False
            return
        if tag == self._heading_tag:
            text = _clean_inline(" ".join(self._heading_parts))
            if text:
                self.headings.append(text)
            self._heading_tag = ""
            self._heading_parts = []
            self.parts.append("\n")
            return
        if tag == "a" and self._anchor is not None:
            href = self._anchor.get("href", "")
            text = _clean_inline(" ".join(self._anchor_parts))
            self._anchor = None
            self._anchor_parts = []
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
                return
            absolute = urljoin(self.base_url, href) if self.base_url else href
            if absolute not in self._seen_links and len(self.links) < 100:
                self._seen_links.add(absolute)
                self.links.append({"text": text[:300], "url": absolute})
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._heading_tag:
            self._heading_parts.append(data)
            if self._heading_tag == "h1":
                self._h1_parts.append(data)
        if self._anchor is not None:
            self._anchor_parts.append(data)
        self.parts.append(data)

    @property
    def title(self) -> str:
        own = _clean_inline(" ".join(self.title_parts))
        if own:
            return own
        # A page without <title> still has a visible heading; web_extract and
        # web_crawl already use it, so web_parse must not return "".
        return _clean_inline(" ".join(self._h1_parts))

    @property
    def text(self) -> str:
        return _clean_text("".join(self.parts))


def _clean_inline(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\xa0", " ")).strip()


def _clean_text(value: str) -> str:
    lines = []
    for line in value.replace("\xa0", " ").replace("\r", "\n").split("\n"):
        cleaned = re.sub(r"[ \t\f\v]+", " ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


_MARKDOWN_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")


def _markdown_headings(text: str) -> list[str]:
    """ATX headings from a markdown body (the server extract path returns markdown).

    The extract backend strips ``<title>``/``<h1>`` tags, so a server-fetched
    page would otherwise lose every heading.  Fenced code blocks are skipped.
    """
    headings: list[str] = []
    in_fence = False
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _MARKDOWN_HEADING_RE.match(stripped)
        if not match:
            continue
        heading = _clean_inline(match.group(2))
        if heading:
            headings.append(heading)
    return headings


def _truncate(value: str, limit: int) -> tuple[str, bool]:
    if len(value) <= limit:
        return value, False
    return value[:limit], True


def parse_html(content: str, *, base_url: str = "", max_chars: int = _DEFAULT_PARSE_CHARS,
               include_links: bool = True) -> dict[str, Any]:
    """Parse one HTML document into a bounded, model-friendly structure."""
    parser = _HTMLDocument(base_url=base_url)
    try:
        parser.feed(content or "")
        parser.close()
    except Exception as exc:  # HTMLParser is tolerant; this is a last-resort guard
        raise WebToolError("html_parse_failed", detail=str(exc)) from exc
    text, truncated = _truncate(parser.text, max_chars)
    payload: dict[str, Any] = {
        "mode": "html",
        "title": parser.title[:500],
        "description": parser.description[:1000],
        "headings": parser.headings[:50],
        "text": text,
        "truncated": truncated,
        "links": parser.links if include_links else [],
    }
    return payload


def _json_tokens(path: str) -> list[str | int]:
    """Tokenize a simple dot/bracket path (``items[0].name``)."""
    cleaned = str(path or "").strip()
    if cleaned.startswith("$"):
        cleaned = cleaned[1:]
    cleaned = cleaned.lstrip(".")
    if not cleaned:
        return []
    tokens: list[str | int] = []
    position = 0
    while position < len(cleaned):
        if cleaned[position] == ".":
            position += 1
            continue
        if cleaned[position] == "[":
            end = cleaned.find("]", position)
            if end < 0:
                raise WebToolError("json_path_invalid", path=path)
            index = cleaned[position + 1:end].strip()
            if not index.isdigit():
                raise WebToolError("json_path_invalid", path=path)
            tokens.append(int(index))
            position = end + 1
            continue
        match = re.match(r"[^.\[]+", cleaned[position:])
        if not match:
            raise WebToolError("json_path_invalid", path=path)
        tokens.append(match.group(0))
        position += len(match.group(0))
    return tokens


def _json_at(value: Any, path: str) -> Any:
    current = value
    for token in _json_tokens(path):
        if isinstance(token, int):
            if not isinstance(current, list) or token >= len(current):
                raise WebToolError("json_path_not_found", path=path)
            current = current[token]
        else:
            if not isinstance(current, dict) or token not in current:
                raise WebToolError("json_path_not_found", path=path)
            current = current[token]
    return current


def web_parse_tool(
    url: str | None = None,
    content: str | None = None,
    mode: str = "auto",
    path: str | None = None,
    max_chars: int = _DEFAULT_PARSE_CHARS,
    include_links: bool = True,
    timeout: float = 20.0,
) -> str:
    """Parse HTML or JSON from a URL or from supplied text."""
    limit = coerce_limit(max_chars, _DEFAULT_PARSE_CHARS, _MAX_PARSE_CHARS)
    mode = str(mode or "auto").strip().lower()
    if mode not in {"auto", "html", "json"}:
        return json_error("content_type_unsupported", content_type=mode)
    fetched: Fetched | None = None
    fetched_label = "inline"
    if url:
        try:
            fetched = fetch_with_fallback(
                url, timeout=timeout, server_format="html", server_raw=True, transport=fetch
            )
        except Exception as exc:
            return error_from_exception(exc)
        if fetched.status >= 400:
            return json_error("http_status", status=fetched.status)
        body = fetched.text()
        base_url = fetched.final_url
        detected = content_type_family(fetched.content_type)
        fetched_label = "server_fetch" if fetched.from_server else display_url(base_url)
    elif content is not None:
        body = str(content)
        base_url = ""
        detected = "json" if body.lstrip()[:1] in {"{", "["} else "html"
    else:
        return json_error("content_required")
    if mode == "auto":
        mode = "json" if detected == "json" else "html"
    try:
        if mode == "json":
            try:
                parsed = json.loads(body)
            except (ValueError, TypeError) as exc:
                raise WebToolError("json_parse_failed", detail=str(exc)) from exc
            value = _json_at(parsed, path) if path else parsed
            rendered = json.dumps(value, ensure_ascii=False, indent=2)
            rendered, truncated = _truncate(rendered, limit)
            payload = {
                "mode": "json", "value": None if truncated else value,
                "text": rendered, "truncated": truncated,
                "source": fetched_label,
            }
            if fetched is not None:
                payload.update(server_source_fields(fetched))
            return json.dumps(payload, ensure_ascii=False)
        payload = parse_html(body, base_url=base_url, max_chars=limit, include_links=include_links)
        if fetched is not None and fetched.from_server:
            # web_extract answers with markdown for most providers: the original
            # <title>/<h1> tags are gone.  Keep the backend's title and recover
            # ATX headings from the markdown instead of returning empty fields.
            if not payload["title"] and fetched.title:
                payload["title"] = _clean_inline(fetched.title)[:500]
            if not payload["headings"]:
                payload["headings"] = _markdown_headings(body)[:50]
        payload["source"] = fetched_label
        if fetched is not None:
            payload.update(server_source_fields(fetched))
        return json.dumps(payload, ensure_ascii=False)
    except WebToolError as exc:
        return json_error(exc.code, **exc.params)


# ── web_check_status ─────────────────────────────────────────────────────────

#: A status probe only reports metadata, so asking the server path for the
#: source representation (HTML) keeps ``content_type`` honest. The default
#: "markdown" extract turns an HTML page into prose, which has no reliable
#: MIME marker and used to be reported as ``text/plain``.
_STATUS_SERVER_FORMAT = "html"


def _status_payload(fetched: Fetched) -> dict[str, Any]:
    content_type = fetched.content_type
    if (
        fetched.from_server
        and content_type_family(content_type) == "text"
        and fetched.content_type_source in {"", common.CONTENT_TYPE_CONVERTED}
    ):
        # server_fetch cannot see the origin's response headers when it returns
        # a converted rendering: markdown of an HTML page carries no MIME
        # marker (it used to surface as text/plain). Raw mode does report the
        # origin type, so a real text/plain page is not relabelled as HTML.
        content_type = "text/html; charset=utf-8"
    payload = {
        "ok": True,
        "http_ok": 200 <= fetched.status < 400,
        "reachable": True,
        "status": fetched.status,
        "source": fetched.transport,
        "final_url": display_url(fetched.final_url),
        "redirects": [display_url(item) for item in fetched.redirects],
        "elapsed_ms": fetched.elapsed_ms,
        "content_type": content_type,
        "server": fetched.headers.get("server", ""),
    }
    payload.update(server_source_fields(fetched))
    return payload


def _status_error(exc: BaseException) -> str:
    payload = json.loads(error_from_exception(exc))
    payload.update({"ok": False, "http_ok": False, "reachable": False})
    payload.setdefault("status", None)
    return json.dumps(payload, ensure_ascii=False)


def web_check_status_tool(url: str, timeout: float = 15.0) -> str:
    """Check availability with HEAD; fall back to GET when HEAD is refused.

    A local DNS failure skips the local GET (it would wait on the same resolver
    twice) and asks the server-side path directly.  Other transport failures
    try one local GET, which itself retries once through the server path.  A
    host that failed within the last minute takes the server path immediately
    and reports ``transport_cache="local_failed"``.
    """
    cached = common.cached_local_failure(url)
    if cached is not None:
        cached_error = common.cached_failure_error(cached)
        reason = common.local_error_payload(cached_error)
        remote = common.server_fetch(
            url,
            timeout=_server_timeout(timeout, 45.0),
            max_bytes=64 * 1024,
            format=_STATUS_SERVER_FORMAT,
            local_error=reason,
            local_dns_unusable=cached.get("reason") == "dns_error",
            local_reason=str(cached.get("reason") or ""),
        )
        if remote is None:
            return _status_error(cached_error)
        return json.dumps(
            _status_payload(
                replace(remote, local_error=reason, transport_cache=common.LOCAL_FAILED)
            ),
            ensure_ascii=False,
        )
    try:
        fetched = fetch(url, method="HEAD", timeout=timeout, max_bytes=64 * 1024)
    except WebToolError as first:
        if first.code not in FALLBACK_ERROR_CODES:
            return _status_error(first)
        if first.code == "dns_error":
            common.remember_local_transport_failure(url, first)
            remote = common.server_fetch(
                url,
                timeout=_server_timeout(timeout, 45.0),
                max_bytes=64 * 1024,
                format=_STATUS_SERVER_FORMAT,
                local_error=local_error_payload(first),
                local_dns_unusable=True,
                local_reason=common.transport_failure_reason(first) or "",
            )
            if remote is None:
                return _status_error(first)
            fetched = common.with_local_error(remote, first)
        else:
            try:
                fetched = fetch_with_fallback(
                    url,
                    timeout=timeout,
                    max_bytes=64 * 1024,
                    server_timeout=_server_timeout(timeout, 30.0),
                    server_format=_STATUS_SERVER_FORMAT,
                    transport=fetch,
                )
            except Exception as exc:
                return _status_error(exc)
    if fetched.status in {403, 405, 501} and not fetched.from_server:
        try:
            fetched = fetch_with_fallback(
                url,
                timeout=timeout,
                max_bytes=64 * 1024,
                server_timeout=_server_timeout(timeout, 30.0),
                server_format=_STATUS_SERVER_FORMAT,
                transport=fetch,
            )
        except Exception:
            pass
    return json.dumps(_status_payload(fetched), ensure_ascii=False)


# ── web_feed ─────────────────────────────────────────────────────────────────

#: Feed bodies are XML documents.  A conversion to markdown/HTML destroys the
#: XML prolog, CDATA sections and bracket escaping, so the server leg asks for
#: the origin representation (``raw``) and parses the bytes the feed server sent.
_FEED_SERVER_FORMAT = "html"
_FEED_MAX_BYTES = 4 * 1024 * 1024
#: How much of an unparseable body is quoted back with ``feed_parse_failed``.
_FEED_SNIPPET_CHARS = 200


def _local_name(tag: str) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def _child_text(element: ElementTree.Element, *names: str) -> str:
    for child in element:
        if _local_name(child.tag) in names:
            return "".join(child.itertext()).strip()
    return ""


def _atom_link(element: ElementTree.Element) -> str:
    fallback = ""
    for child in element:
        if _local_name(child.tag) != "link":
            continue
        href = child.attrib.get("href", "").strip()
        rel = child.attrib.get("rel", "alternate").strip().lower()
        if href and rel == "alternate":
            return href
        if href and not fallback:
            fallback = href
    return fallback or _child_text(element, "link")


def _feed_entry(element: ElementTree.Element, is_atom: bool) -> dict[str, Any]:
    if is_atom:
        link = _atom_link(element)
        summary = _child_text(element, "summary", "content")
        published = _child_text(element, "published", "updated")
        author = ""
        for child in element:
            if _local_name(child.tag) == "author":
                author = _child_text(child, "name")
                break
        identifier = _child_text(element, "id")
        title = _child_text(element, "title")
    else:
        link = _child_text(element, "link")
        summary = _child_text(element, "description", "encoded", "summary")
        published = _child_text(element, "pubdate", "published", "updated", "date")
        author = _child_text(element, "author", "creator")
        identifier = _child_text(element, "guid", "id")
        title = _child_text(element, "title")
    return {
        "title": strip_html_fragment(title, limit=500),
        "link": link,
        "published": published,
        "summary": strip_html_fragment(summary, limit=2000),
        "author": strip_html_fragment(author, limit=200),
        "id": identifier,
    }


def parse_feed(body: str, *, limit: int = 20) -> dict[str, Any]:
    """Parse RSS 2.0, RSS 1.0/RDF, or Atom into one entry shape."""
    text = (body or "").strip()
    if not text:
        raise WebToolError("feed_parse_failed", detail="пустой ответ")
    if re.search(r"<!ENTITY", text, re.IGNORECASE):
        raise WebToolError("feed_parse_failed", detail="внешние сущности запрещены")
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as exc:
        raise WebToolError("feed_parse_failed", detail=str(exc)) from exc
    root_name = _local_name(root.tag)
    is_atom = root_name == "feed"
    elements = [node for node in root.iter() if _local_name(node.tag) in ({"entry"} if is_atom else {"item"})]
    if not elements:
        elements = [node for node in root.iter() if _local_name(node.tag) == "entry"]
        is_atom = bool(elements)
    entries = [_feed_entry(node, is_atom) for node in elements[:limit]]
    channel = root if is_atom else next((node for node in root if _local_name(node.tag) == "channel"), root)
    if is_atom:
        feed_title = _child_text(root, "title")
        feed_link = _atom_link(root)
        feed_description = _child_text(root, "subtitle")
        feed_updated = _child_text(root, "updated")
    else:
        feed_title = _child_text(channel, "title")
        feed_link = _child_text(channel, "link")
        feed_description = _child_text(channel, "description")
        feed_updated = _child_text(channel, "lastbuilddate", "pubdate")
    return {
        "feed": {
            "title": strip_html_fragment(feed_title, limit=500),
            "link": feed_link,
            "description": strip_html_fragment(feed_description, limit=1000),
            "updated": feed_updated,
            "format": "atom" if is_atom else "rss",
        },
        "entries": entries,
        "count": len(entries),
    }


def web_feed_tool(url: str, limit: int = 20, timeout: float = 20.0) -> str:
    """Fetch and parse an RSS/Atom feed.

    A local TLS/DNS/timeout failure already retries through ``server_fetch``
    inside :func:`fetch_with_fallback`.  A 2xx answer with an empty body is the
    remaining local failure mode (a proxy or interception layer stripping the
    payload): the parser used to receive it as-is and blame the feed syntax, so
    the same server retry runs here before parsing.  ``feed_parse_failed`` is
    only reported for a body that was really received and cannot be parsed, and
    then carries a ``snippet`` of its first 200 characters plus ``content_type``.
    """
    try:
        fetched = fetch_with_fallback(
            url,
            timeout=timeout,
            max_bytes=_FEED_MAX_BYTES,
            headers={"Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"},
            server_format=_FEED_SERVER_FORMAT,
            server_raw=True,
            server_timeout=_server_timeout(timeout, 45.0),
            transport=fetch,
        )
        if fetched.status >= 400:
            return json_error("http_status", status=fetched.status)
        body = fetched.text()
        if not body.strip() and not fetched.from_server:
            # An empty 2xx body is a transport failure, not a malformed feed:
            # ask the server path once, exactly like a TLS/DNS failure.
            local_error = {
                "code": "empty_body",
                "message": "Локальный запрос вернул пустое тело ленты",
            }
            remote = common.server_fetch(
                url,
                timeout=_server_timeout(timeout, 45.0),
                max_bytes=_FEED_MAX_BYTES,
                format=_FEED_SERVER_FORMAT,
                raw=True,
                local_error=local_error,
                local_reason="empty_body",
            )
            if remote is not None:
                # A substituted server transport may not echo local_error;
                # keep the empty-body cause on the response the tool reports.
                fetched = replace(remote, local_error=local_error)
                body = fetched.text()
        parsed_limit = coerce_limit(limit, 20, 50)
        if not body.strip():
            return json_error(
                "feed_empty",
                message="Не удалось получить тело ленты: локальный и серверный запросы вернули пустой ответ",
                source=fetched.transport,
                content_type=fetched.content_type or "unknown",
            )
        try:
            payload = parse_feed(body, limit=parsed_limit)
        except WebToolError as exc:
            if exc.code != "feed_parse_failed":
                raise
            params = dict(exc.params)
            params["snippet"] = body.strip()[:_FEED_SNIPPET_CHARS]
            params["content_type"] = fetched.content_type or "unknown"
            params["content_type_source"] = (
                fetched.content_type_source
                or (common.CONTENT_TYPE_ORIGIN if not fetched.from_server else "")
                or "unknown"
            )
            params["source"] = fetched.transport
            if fetched.from_server:
                params.update(server_source_fields(fetched))
            converted_server_body = fetched.from_server and (
                fetched.body_mangled
                or "\\[" in body[:2000]
                or "\\]" in body[:2000]
                or (
                    fetched.content_type_source != common.CONTENT_TYPE_ORIGIN
                    and not body.lstrip().startswith("<")
                )
            )
            if converted_server_body:
                # A valid feed can fail the XML parser only because the server
                # leg returned a markdown/HTML rendering (escaped brackets, no
                # prolog).  Say that instead of blaming the feed's syntax.
                params["content_type_source"] = common.CONTENT_TYPE_CONVERTED
                parse_detail = str(params.pop("detail", "") or "")
                if parse_detail:
                    params["parse_error"] = parse_detail
                return json_error("server_fetch_body_mangled", **params)
            return json_error(exc.code, **params)
        payload["feed"]["url"] = display_url(fetched.final_url)
        payload["source"] = fetched.transport
        payload["content_type"] = fetched.content_type or "unknown"
        payload["content_type_source"] = (
            fetched.content_type_source
            or (common.CONTENT_TYPE_ORIGIN if not fetched.from_server else "unknown")
        )
        payload.update(server_source_fields(fetched))
        return json.dumps(payload, ensure_ascii=False)
    except WebToolError as exc:
        return json_error(exc.code, **exc.params)
    except Exception as exc:
        return error_from_exception(exc)


# ── registration ─────────────────────────────────────────────────────────────

def _handle_web_request(args: dict[str, Any], **_: Any) -> str:
    return web_request_tool(
        url=args.get("url", ""),
        method=args.get("method", "GET"),
        headers=args.get("headers"),
        params=args.get("params"),
        json_body=args.get("json_body"),
        data=args.get("data"),
        timeout=args.get("timeout", 20.0),
        max_bytes=args.get("max_bytes", DEFAULT_MAX_BYTES),
    )


def _handle_web_download(args: dict[str, Any], **kwargs: Any) -> str:
    return web_download_tool(
        url=args.get("url", ""),
        path=args.get("path"),
        filename=args.get("filename"),
        overwrite=bool(args.get("overwrite", False)),
        timeout=args.get("timeout", 30.0),
        max_bytes=args.get("max_bytes", MAX_DOWNLOAD_BYTES),
        task_id=kwargs.get("task_id"),
    )


def _handle_web_parse(args: dict[str, Any], **_: Any) -> str:
    return web_parse_tool(
        url=args.get("url"),
        content=args.get("content"),
        mode=args.get("mode", "auto"),
        path=args.get("path"),
        max_chars=args.get("max_chars", _DEFAULT_PARSE_CHARS),
        include_links=bool(args.get("include_links", True)),
        timeout=args.get("timeout", 20.0),
    )


def _handle_web_check_status(args: dict[str, Any], **_: Any) -> str:
    return web_check_status_tool(url=args.get("url", ""), timeout=args.get("timeout", 15.0))


def _handle_web_feed(args: dict[str, Any], **_: Any) -> str:
    return web_feed_tool(
        url=args.get("url", ""),
        limit=args.get("limit", 20),
        timeout=args.get("timeout", 20.0),
    )


_WEB_HEADERS_SCHEMA = {
    "type": "object",
    "description": "Заголовки запроса. Значения не возвращаются в результате.",
    "additionalProperties": {"type": "string"},
}


registry.register(
    name="web_request",
    toolset="prism_web_tools",
    schema={
        "name": "web_request",
        "description": (
            "Send a GET or POST request to a public http(s) URL and return status, safe response headers, "
            "and the body capped at max_bytes. Every completed exchange has ok=true even for an HTTP "
            "error such as 404 or 500; http_ok tells whether status is 200-399 and status is the numeric "
            "code. ok=false only when no HTTP response arrived (DNS/TLS/timeout/connection failure or a "
            "refused URL); such errors also carry http_ok=false and status=null. Every result reports "
            "source=\"local\" or \"server_fetch\"; "
            "a server_fetch result also carries local_error {code, message} explaining the local "
            "TLS/DNS/timeout failure that forced the retry, plus degradation {local_failed, reason, cached}. "
            "The server retry returns the origin body unchanged (raw mode), so XML, RSS, JSON and "
            "text/plain keep their real content type; content_type_source=origin tells that the type "
            "came from the origin response. "
            "transport_cache=\"local_failed\" means the local attempt was skipped because this host failed "
            "with DNS/TLS/peer-closed within the last 60 seconds; POST is never skipped or cached. "
            "A GET whose local DNS/TLS/timeout fails retries once through the server-side fetch path; "
            "POST is never replayed remotely. Private/loopback/cloud-metadata addresses are refused, "
            "redirects are re-checked, and Set-Cookie/auth headers never appear in the result. "
            "POST requires one-time user confirmation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Public http(s) URL."},
                "method": {"type": "string", "enum": ["GET", "POST"], "default": "GET"},
                "headers": _WEB_HEADERS_SCHEMA,
                "params": {"type": "object", "description": "Query-string parameters.", "additionalProperties": True},
                "json_body": {"description": "JSON body for POST (mutually exclusive with data)."},
                "data": {"type": "object", "description": "Form fields for POST (application/x-www-form-urlencoded).", "additionalProperties": True},
                "timeout": {"type": "number", "minimum": 1, "maximum": 120, "default": 20},
                "max_bytes": {"type": "integer", "minimum": 1, "maximum": 10485760, "default": DEFAULT_MAX_BYTES},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    handler=_handle_web_request,
    emoji="🌐",
)

registry.register(
    name="web_download",
    toolset="prism_web_tools",
    schema={
        "name": "web_download",
        "description": (
            "Download a public http(s) URL to a file inside the Prism workspace. Requires one-time "
            "confirmation. The filename is taken from Content-Disposition or the URL; existing files "
            "are not overwritten unless overwrite=true. A local DNS/TLS/timeout failure retries once "
            "through the server-side path for text-like content and reports source=\"server_fetch\" "
            "plus local_error {code, message} with the local TLS/DNS/timeout failure; "
            "binary downloads stay local. Private/internal addresses are refused."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Public http(s) URL to download."},
                "path": {"type": "string", "description": "Destination file or existing directory. Defaults to the workspace root (or ~/Downloads)."},
                "filename": {"type": "string", "description": "Optional filename when path is a directory or omitted."},
                "overwrite": {"type": "boolean", "default": False},
                "timeout": {"type": "number", "minimum": 1, "maximum": 120, "default": 30},
                "max_bytes": {"type": "integer", "minimum": 1, "maximum": MAX_DOWNLOAD_BYTES, "default": MAX_DOWNLOAD_BYTES},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    handler=_handle_web_download,
    emoji="⬇️",
)

registry.register(
    name="web_parse",
    toolset="prism_web_tools",
    schema={
        "name": "web_parse",
        "description": (
            "Parse HTML or JSON from a URL or inline content. HTML returns title, meta description, "
            "headings, readable text, and absolute links. JSON accepts a dot/bracket path such as "
            "items[0].name. A local TLS/DNS failure retries once through the server-side fetch path "
            "and reports source=\"server_fetch\" plus local_error {code, message} naming the local "
            "failure and degradation {local_failed, reason, cached}; the server retry returns the origin "
            "bytes (raw mode), so HTML, XML and JSON are parsed without markdown conversion. "
            "Read-only; private/internal URLs are refused."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Public http(s) URL to fetch and parse."},
                "content": {"type": "string", "description": "Inline HTML or JSON instead of a URL."},
                "mode": {"type": "string", "enum": ["auto", "html", "json"], "default": "auto"},
                "path": {"type": "string", "description": "JSON path (items[0].name); ignored for HTML."},
                "max_chars": {"type": "integer", "minimum": 100, "maximum": _MAX_PARSE_CHARS, "default": _DEFAULT_PARSE_CHARS},
                "include_links": {"type": "boolean", "default": True},
                "timeout": {"type": "number", "minimum": 1, "maximum": 120, "default": 20},
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    handler=_handle_web_parse,
    emoji="🔎",
)

registry.register(
    name="web_check_status",
    toolset="prism_web_tools",
    schema={
        "name": "web_check_status",
        "description": (
            "Check whether a public URL is reachable and return HTTP status, redirect chain, final URL, "
            "latency, server, content type, and source (local/server_fetch). A completed exchange has "
            "ok=true even when the page answers 404 or 500; http_ok is true only for status 200-399 and "
            "status is the numeric code. ok=false only when no HTTP response arrived (DNS/TLS/timeout/"
            "connection failure or a refused URL), together with reachable=false, http_ok=false and "
            "status=null. Uses HEAD with a GET fallback; a local DNS/TLS failure retries through the "
            "server-side fetch path and reports local_error {code, message} plus degradation "
            "{local_failed, reason, cached}. A local DNS refusal is first checked against a public "
            "DoH resolver: a domain that also does not exist there returns code=nxdomain with "
            "\"домен не существует\" and is not retried server-side; a domain that exists publicly "
            "keeps dns_error with domain_filtered=true and the local-filter text. A host that "
            "failed within the last 60 seconds skips HEAD and reports transport_cache=\"local_failed\". "
            "Read-only."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "timeout": {"type": "number", "minimum": 1, "maximum": 60, "default": 15},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    handler=_handle_web_check_status,
    emoji="📡",
)

registry.register(
    name="web_feed",
    toolset="prism_web_tools",
    schema={
        "name": "web_feed",
        "description": (
            "Fetch an RSS 2.0, RSS 1.0/RDF, or Atom feed and return its title plus recent entries "
            "(title, link, published, summary, author). Every result reports source=\"local\" or "
            "\"server_fetch\". A local TLS/DNS/timeout failure or a 2xx answer with an empty body "
            "retries once through the server-side fetch path and reports source=\"server_fetch\" plus "
            "local_error {code, message} and degradation {local_failed, reason, cached}; "
            "transport_cache=\"local_failed\" means a recent host failure skipped the local attempt. "
            "The server retry fetches the feed in raw mode: the XML prolog, CDATA and escaping are "
            "preserved and content_type_source=origin records that the MIME type came from the feed "
            "server. feed_parse_failed is returned only for a body that was really received and cannot be "
            "parsed, with snippet (first 200 characters) and content_type; a server-side markdown/HTML "
            "rendering instead returns code=server_fetch_body_mangled with content_type_source=converted. "
            "Read-only; private/internal URLs are refused."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Feed URL."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                "timeout": {"type": "number", "minimum": 1, "maximum": 120, "default": 20},
            },
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    handler=_handle_web_feed,
    emoji="📰",
)

__all__ = [
    "parse_feed", "parse_html", "web_check_status_tool", "web_download_tool",
    "web_feed_tool", "web_parse_tool", "web_request_tool",
]
