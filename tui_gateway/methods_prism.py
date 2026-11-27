"""Prism Core execution boundary for the production desktop adapter."""

import contextlib
import json
import os
import re
import threading
import time
from typing import TypeGuard

from .method_ctx import HandlerRegistry, bind_module

_registry = HandlerRegistry()
method = _registry.method
_profile_scoped = _registry.profile_scoped
_active_prism_executions: dict[str, dict] = {}
_active_prism_executions_lock = threading.RLock()

# A catalog action that does not belong to the requested mode (or does not exist at all).
_ACTION_UNAVAILABLE_CODE = 4034
_TOOL_RESULT_LIMIT = 4000

# Profile settings owned by the Prism client. They live under ``prism.settings``
# in the profile's config.yaml so both the desktop and Flutter clients read the
# same values; absence means the default below.
_PRISM_SETTINGS_DEFAULTS = {
    "language": "ru",
    "launch_open_command_center": False,
    "refresh_catalog_on_launch": False,
    "max_tool_steps": None,
    "max_response_tokens": None,
    "notify_threshold_seconds": 30,
    # Display preferences owned by the Flutter transcript. They are stored here,
    # not in the client, so a restart keeps what the user chose.
    "show_tool_messages": True,
    "show_message_timestamps": True,
    "show_live_response": True,
    "compact_messages": False,
    "auto_scroll_to_latest": True,
    "message_font_size": 13,
    # «Расход»: one session limit and its 80 % warning. ``None`` means the
    # person has not set a limit, so no warning can fire.
    "usage_limit_usd": None,
    "usage_warning_enabled": True,
}
_PRISM_SETTINGS_BOOLS = (
    "launch_open_command_center",
    "refresh_catalog_on_launch",
    "show_tool_messages",
    "show_message_timestamps",
    "show_live_response",
    "compact_messages",
    "auto_scroll_to_latest",
    "usage_warning_enabled",
)
_PRISM_SETTINGS_OPTIONAL = ("max_tool_steps", "max_response_tokens", "usage_limit_usd")
_PRISM_SETTINGS_RANGES = {
    "max_tool_steps": (1, 100),
    "max_response_tokens": (128, 32768),
    "notify_threshold_seconds": (5, 3600),
    "message_font_size": (12, 18),
}
# OpenRouter is deliberately outside PROVIDER_REGISTRY (see hermes_cli/auth.py);
# its key still has a documented env var the runtime resolver reads.
_OPENROUTER_KEY_ENV = "OPENROUTER_API_KEY"


def _prism_key_hint(value: str) -> str:
    """A last-four mask, or an empty string when no usable key is present.

    Keys shorter than eight characters are masked entirely: printing four of
    six characters would disclose most of the secret.
    """
    text = (value or "").strip()
    if not text:
        return ""
    if len(text) < 8:
        return "••••"
    return f"•••• {text[-4:]}"


def _prism_settings_state() -> dict:
    """Stored settings merged over the defaults, with invalid values discarded."""
    raw_cfg = _load_cfg()
    prism_cfg = raw_cfg.get("prism") if isinstance(raw_cfg, dict) else None
    stored = prism_cfg.get("settings") if isinstance(prism_cfg, dict) else None
    settings = dict(_PRISM_SETTINGS_DEFAULTS)
    if isinstance(stored, dict):
        if stored.get("language") == "ru":
            settings["language"] = "ru"
        for key in _PRISM_SETTINGS_BOOLS:
            if isinstance(stored.get(key), bool):
                settings[key] = stored[key]
        for key, (minimum, maximum) in _PRISM_SETTINGS_RANGES.items():
            value = stored.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum:
                settings[key] = value
            elif value is None and key in _PRISM_SETTINGS_OPTIONAL:
                settings[key] = None
        limit = stored.get("usage_limit_usd")
        if _is_valid_usd_price(limit):
            settings["usage_limit_usd"] = float(limit)
        elif limit is None:
            settings["usage_limit_usd"] = None
    return settings


def _prism_usage_prices() -> list[dict]:
    """Read the user's per-model prices from the profile settings.

    The list lives under ``prism.settings.usage_prices`` in ``config.yaml`` so
    it survives restarts and is shared by every client for this profile. A
    malformed row is dropped instead of being guessed at: a wrong price would
    silently misstate money.
    """
    raw_cfg = _load_cfg()
    prism_cfg = raw_cfg.get("prism") if isinstance(raw_cfg, dict) else None
    stored = prism_cfg.get("settings") if isinstance(prism_cfg, dict) else None
    rows = stored.get("usage_prices") if isinstance(stored, dict) else None
    if not isinstance(rows, list):
        return []
    prices: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        provider = str(row.get("provider") or "").strip()
        model = str(row.get("model") or "").strip()
        input_price = row.get("input_per_million_usd")
        output_price = row.get("output_per_million_usd")
        if (
            not provider
            or not model
            or len(provider) > 160
            or len(model) > 160
            or not _is_valid_usd_price(input_price)
            or not _is_valid_usd_price(output_price)
        ):
            continue
        pair = (provider.lower(), model.lower())
        if pair in seen:
            continue
        seen.add(pair)
        prices.append({
            "provider": provider,
            "model": model,
            "input_per_million_usd": float(input_price),
            "output_per_million_usd": float(output_price),
        })
    return prices


def _is_valid_usd_price(value: object) -> TypeGuard[float]:
    """A finite USD amount per million tokens in ``0…1_000_000``.

    ``float(value)`` is attempted only after the type check because an integer
    far beyond ``sys.float_info.max`` (a JSON number such as ``10**400``) makes
    ``math.isfinite`` raise ``OverflowError`` instead of answering; that must be
    a rejected price, not an internal error.
    """
    import math

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return False
    return math.isfinite(number) and 0 <= number <= 1_000_000


def _save_prism_usage_prices(prices: list[dict]) -> None:
    cfg = _load_cfg_raw()
    prism_cfg = cfg.get("prism")
    if not isinstance(prism_cfg, dict):
        prism_cfg = {}
    stored = prism_cfg.get("settings")
    if not isinstance(stored, dict):
        stored = {}
    if prices:
        stored["usage_prices"] = prices
    else:
        stored.pop("usage_prices", None)
    prism_cfg["settings"] = stored
    cfg["prism"] = prism_cfg
    _save_cfg(cfg)


def _prism_provider_env(provider: str, *, managed: bool | None = None) -> tuple[str, str, bool]:
    """``(label, env_var, can_save)`` for one provider id.

    ``can_save`` is False for OAuth/external providers and for managed installs
    where the credential store is read-only.
    """
    from hermes_cli.config import is_managed

    if managed is None:
        managed = is_managed()
    if provider == "openrouter":
        return "OpenRouter", _OPENROUTER_KEY_ENV, not managed
    from hermes_cli.auth import PROVIDER_REGISTRY

    pconfig = PROVIDER_REGISTRY.get(provider)
    if pconfig is None:
        return provider, "", False
    env_var = pconfig.api_key_env_vars[0] if pconfig.api_key_env_vars else ""
    can_save = bool(env_var and pconfig.auth_type == "api_key" and not managed)
    return pconfig.name, env_var, can_save


def _prism_provider_rows() -> list[dict]:
    """Provider rows with credential state, never the credential itself."""
    import os

    from hermes_cli.config import is_managed, load_env
    from hermes_cli.models import list_available_providers

    try:
        providers = list_available_providers()
    except Exception:
        providers = []
    managed = is_managed()
    disk_env = load_env()
    rows: list[dict] = []
    for item in providers:
        provider_id = str(item.get("id") or "").strip()
        if not provider_id:
            continue
        label, env_var, can_save = _prism_provider_env(provider_id, managed=managed)
        value = ""
        if env_var:
            value = str(os.environ.get(env_var) or disk_env.get(env_var) or "").strip()
        rows.append({
            "id": provider_id,
            "label": str(item.get("label") or label or provider_id),
            "authenticated": bool(item.get("authenticated")) or bool(value),
            "key_hint": _prism_key_hint(value),
            "can_save_key": can_save,
            "can_check": _prism_provider_can_check(provider_id),
        })
    return rows


def _prism_provider_row(provider: str, *, rows: list[dict] | None = None) -> dict:
    """One provider's row from *rows* (a single credential snapshot when given).

    Callers that also need to choose a provider must pass the same snapshot:
    re-scanning credentials between the choice and the answer is what allowed a
    route to name one provider while its ``authenticated``/``key_hint`` came
    from a second, disagreeing read.
    """
    for row in rows if rows is not None else _prism_provider_rows():
        if row["id"] == provider:
            return row
    label, env_var, can_save = _prism_provider_env(provider)
    from hermes_cli.config import load_env

    value = ""
    if env_var:
        value = str(os.environ.get(env_var) or load_env().get(env_var) or "").strip()
    return {
        "id": provider,
        "label": label or provider,
        "authenticated": bool(value),
        "key_hint": _prism_key_hint(value),
        "can_save_key": can_save,
        "can_check": _prism_provider_can_check(provider),
    }


def _prism_provider_index(rows: list[dict] | None = None) -> dict[str, dict]:
    """Provider rows keyed by id, from ONE credential read."""
    source = rows if rows is not None else _prism_provider_rows()
    return {str(row.get("id") or ""): row for row in source if row.get("id")}


def _prism_provider_can_check(provider: str) -> bool:
    """Whether Core can make a real credential probe for *provider*.

    The settings window shows «Проверить ключ» only when this is true: a
    provider without a models endpoint would otherwise get a button that can
    only ever answer "unsupported".
    """
    provider = str(provider or "").strip().lower()
    if not provider:
        return False
    if provider == "openrouter":
        return True
    from providers import get_provider_profile

    profile = get_provider_profile(provider)
    return bool(
        profile
        and profile.auth_type == "api_key"
        and profile.supports_health_check
        and profile.supports_model_listing
        and (profile.base_url or profile.models_url)
    )


def _prism_provider_model_ids(provider: str, *, refresh: bool = False) -> list[str]:
    """The provider's model ids, preferring Prism's live beta route.

    Any failure is an honest empty list: a catalog the core could not read is
    never replaced with invented ids.
    """
    provider = str(provider or "").strip().lower()
    if not provider or provider == "unknown":
        return []
    ids: list[str] = []
    with contextlib.suppress(Exception):
        from prism_cli.private_beta_providers import private_beta_direct_model_catalog

        ids = list(private_beta_direct_model_catalog(provider) or [])
    if not ids:
        with contextlib.suppress(Exception):
            from hermes_cli.models import cached_provider_model_ids

            ids = list(
                cached_provider_model_ids(provider, force_refresh=True)
                if refresh
                else cached_provider_model_ids(provider)
            )
    result: list[str] = []
    seen: set[str] = set()
    for raw in ids:
        model_id = str(raw or "").strip()
        if model_id and model_id not in seen:
            seen.add(model_id)
            result.append(model_id)
    return result


def _prism_merge_catalog_providers(
    beta_rows: list[dict], *, refresh: bool = False
) -> list[dict]:
    """One provider row per slug: Prism's keyed routes, then shared catalog rows.

    0.1.10.60 kept the picker on a single provider because the beta payload was
    returned before the shared catalog and the client read only that list. The
    beta rows stay authoritative (they carry Prism's own live catalog), and a
    shared-catalog provider the beta list did not mention is appended with its
    model ids from the shared cache. A row is never duplicated.
    """
    rows = [row for row in beta_rows if isinstance(row, dict)]
    seen = {str(row.get("slug") or "").strip() for row in rows}
    try:
        from hermes_cli.models import list_available_providers

        providers = list_available_providers()
    except Exception:  # noqa: BLE001 - a broken shared catalog adds nothing
        return rows
    for item in providers:
        slug = str(item.get("id") or "").strip()
        if not slug or slug in seen or slug == "custom":
            continue
        seen.add(slug)
        rows.append({
            "slug": slug,
            "name": str(item.get("label") or slug),
            "models": _prism_provider_model_ids(slug, refresh=False),
            "authenticated": bool(item.get("authenticated")),
            "is_current": False,
        })
    return rows


def _prism_model_rows(ids: list[str]) -> list[dict]:
    return [{"id": model_id, "label": model_id} for model_id in ids]


def _prism_route_selection() -> dict | None:
    """The last explicit provider+model pair Core persisted (`prism.route`)."""
    raw_cfg = _load_cfg()
    prism_cfg = raw_cfg.get("prism") if isinstance(raw_cfg, dict) else None
    stored = prism_cfg.get("route") if isinstance(prism_cfg, dict) else None
    if not isinstance(stored, dict):
        return None
    provider = str(stored.get("provider") or "").strip().lower()
    model = str(stored.get("model") or "").strip()
    if not provider:
        return None
    return {"provider": provider, "model": model}


def _prism_configured_pair() -> tuple[str, str]:
    """The `model:` block as written: (provider pin, default model)."""
    model_cfg = _load_cfg().get("model")
    if isinstance(model_cfg, dict):
        provider = str(model_cfg.get("provider") or "").strip().lower()
        if provider in {"auto", "unknown"}:
            provider = ""
        return provider, str(model_cfg.get("default") or "").strip()
    if isinstance(model_cfg, str) and model_cfg.strip():
        return "", model_cfg.strip()
    return "", ""


def _prism_runtime_pair() -> tuple[str, str]:
    """The route the Gateway process was launched with (`PRISM_MODEL_*`)."""
    return (
        str(os.environ.get("PRISM_MODEL_PROVIDER") or "").strip().lower(),
        str(os.environ.get("PRISM_MODEL_NAME") or "").strip(),
    )


def _prism_keyed_provider_ids(rows: list[dict] | None = None) -> list[str]:
    source = rows if rows is not None else _prism_provider_rows()
    return [row["id"] for row in source if row.get("authenticated")]


def _prism_provider_is_keyed(provider: str, by_id: dict[str, dict]) -> bool:
    """Whether *provider* has a credential, even when the rows list omitted it.

    ``list_available_providers()`` is the catalog of providers this build knows
    about, not the credential store. A provider saved through the settings
    window can be missing from it (a private-beta route, or a transiently
    failing list). Treating "not in the list" as "no key" discarded the
    explicit route that was just written and painted the old default instead —
    the key looked lost. For a row that is present, its snapshot value stays
    authoritative so one answer never mixes two credential reads.
    """
    provider = str(provider or "").strip().lower()
    row = by_id.get(provider)
    if row is not None:
        return bool(row.get("authenticated"))
    # Read only this provider's credential slot; a second full rows scan would
    # reintroduce the two-snapshot disagreement this function exists to avoid.
    _label, env_var, _can_save = _prism_provider_env(provider)
    if not env_var:
        return False
    from hermes_cli.config import load_env

    return bool(str(os.environ.get(env_var) or load_env().get(env_var) or "").strip())


def _prism_known_model(provider: str) -> str:
    """The model this profile already pins for *provider*, if any.

    Used when the provider's catalog cannot be read during a key save: a
    catalog outage must not erase the pair the person was already using.
    """
    provider = str(provider or "").strip().lower()
    if not provider:
        return ""
    selection = _prism_route_selection()
    if selection and selection["provider"] == provider and selection["model"]:
        return selection["model"]
    configured_provider, configured_model = _prism_configured_pair()
    if not configured_model:
        return ""
    if configured_provider == provider:
        return configured_model
    if not configured_provider:
        # `model.default: provider/model` with no provider pin is the same pair.
        with contextlib.suppress(Exception):
            from hermes_cli.models import normalize_provider

            prefix, _, suffix = configured_model.partition("/")
            if prefix and suffix and normalize_provider(prefix) == provider:
                return configured_model
    return ""


def _prism_pick_model(provider: str, model: str, ids: list[str]) -> str:
    """Keep a model only while it belongs to *provider*'s catalog.

    An empty catalog is not evidence against the saved id (the endpoint may be
    offline), so the id is kept; a non-empty catalog that does not contain it
    means the pair is stale and the first real model wins.
    """
    model = str(model or "").strip()
    if model and (not ids or model in ids):
        return model
    # Config models may be written `provider/model` while the catalog lists the
    # bare id; that is the same model, not a stale pair.
    prefix, _, suffix = model.partition("/")
    if prefix and suffix:
        with contextlib.suppress(Exception):
            from hermes_cli.models import normalize_provider

            if normalize_provider(prefix) == provider and suffix in ids:
                return model
    return ids[0] if ids else model


def _prism_route_payload(
    provider: str,
    model: str,
    source: str,
    *,
    ids: list[str] | None = None,
    refresh: bool = False,
    include_models: bool = True,
    row: dict | None = None,
) -> dict:
    provider = str(provider or "").strip().lower()
    catalog = (
        list(ids)
        if ids is not None
        else (_prism_provider_model_ids(provider, refresh=refresh) if include_models else [])
    )
    model = _prism_pick_model(provider, model, catalog)
    row = row if row is not None else (_prism_provider_row(provider) if provider else None)
    if row is None:
        row = {
            "id": "",
            "label": "",
            "authenticated": False,
            "key_hint": "",
            "can_save_key": False,
        }
    selection = _prism_route_selection()
    return {
        "provider": provider,
        "provider_label": row["label"] if provider else "",
        "model": model,
        "model_label": model,
        "models": _prism_model_rows(catalog) if include_models else [],
        "model_count": len(catalog) if include_models else 0,
        "authenticated": bool(row.get("authenticated")),
        "authenticated_reported": True,
        "key_hint": str(row.get("key_hint") or ""),
        "can_save_key": bool(row.get("can_save_key")),
        "can_check": _prism_provider_can_check(provider),
        "source": source,
        "reasoning_level": _reasoning_level_value({}),
        "selected": selection or {},
        "selected_provider": (selection or {}).get("provider", ""),
        "selected_model": (selection or {}).get("model", ""),
    }


def _prism_route_state(
    *,
    refresh: bool = False,
    include_models: bool = True,
    rows: list[dict] | None = None,
) -> dict:
    """One coherent route: provider + its model, catalog, key state, origin.

    Resolution order is the user's intent, newest first:
      1. the explicit `prism.route` pair (the last provider+model chosen);
      2. the `model:` block in config.yaml;
      3. the route the Gateway process was launched with;
      4. a provider that actually has a credential;
      5. Core's silent default (reported as unauthenticated, never hidden).
    A keyed provider always beats a keyless pin, so a stale `zai` default can
    no longer shadow a freshly saved CommandCode key.

    Every credential fact in the answer comes from ONE ``rows`` snapshot: the
    provider chosen here is the same row whose ``authenticated``/``key_hint``
    the answer reports. Scanning twice let a route name a provider while its
    key state was read from a second, disagreeing read.
    """
    snapshot = rows if rows is not None else _prism_provider_rows()
    by_id = _prism_provider_index(snapshot)
    keyed = _prism_keyed_provider_ids(snapshot)
    explicit = _prism_route_selection()
    configured_provider, configured_model = _prism_configured_pair()
    runtime_provider, runtime_model = _prism_runtime_pair()

    candidates: list[tuple[str, str, str]] = []
    if explicit:
        candidates.append(("selected", explicit["provider"], explicit["model"]))
    if configured_provider:
        candidates.append(("config", configured_provider, configured_model))
    if runtime_provider:
        candidates.append(("runtime", runtime_provider, runtime_model))
    for provider in keyed:
        candidates.append(("credential", provider, ""))
    # Nothing is keyed: keep the configured/default pair visible and honest.
    default_model = configured_model or _resolve_model()
    default_provider = configured_provider
    if not default_provider and "/" in default_model:
        with contextlib.suppress(Exception):
            from hermes_cli.models import normalize_provider

            default_provider = normalize_provider(default_model.split("/", 1)[0])
    candidates.append(("default", default_provider, default_model))

    for source, provider, model in candidates:
        provider = str(provider or "").strip().lower()
        if not provider or provider == "unknown":
            continue
        # An explicit or configured route without a key is not a usable state;
        # fall through to a provider that can actually serve a turn. A provider
        # absent from the rows snapshot is checked directly, not assumed keyless.
        if source in {"selected", "config"} and not _prism_provider_is_keyed(provider, by_id):
            continue
        if source == "runtime" and not _prism_provider_is_keyed(provider, by_id):
            continue
        return _prism_route_payload(
            provider,
            model,
            source,
            refresh=refresh,
            include_models=include_models,
            row=by_id.get(provider),
        )

    return _prism_route_payload(
        "", "", "default", refresh=refresh, include_models=include_models, row=None
    )


def _prism_write_route(provider: str, model: str) -> None:
    """Persist the provider and its model as ONE config write.

    `model.provider`/`model.default` stay the runtime's own knobs, while
    `prism.route` remembers the user's last explicit pair. Writing both in one
    round-trip is what keeps the pair from drifting apart.
    """
    cfg = _load_cfg_raw()
    model_cfg = cfg.get("model")
    if not isinstance(model_cfg, dict):
        model_cfg = {}
    model_cfg["provider"] = provider
    if model:
        model_cfg["default"] = model
    cfg["model"] = model_cfg
    prism_cfg = cfg.get("prism")
    if not isinstance(prism_cfg, dict):
        prism_cfg = {}
    prism_cfg["route"] = {
        "provider": provider,
        "model": str(model or ""),
        "selected_at": int(time.time()),
    }
    cfg["prism"] = prism_cfg
    _save_cfg(cfg)


def _prism_apply_runtime_route(provider: str, model: str, *, row: dict | None = None) -> None:
    """Point this Gateway process at the route the UI is about to show.

    The Prism execution backend reads `PRISM_MODEL_PROVIDER`/`PRISM_MODEL_NAME`
    at turn time and the private-beta gate reads `PRISM_PRIVATE_BETA_ACTIVE_PROVIDER`.
    Updating them after a settings write is what makes the request use the same
    pair the header and composer display.
    """
    provider = str(provider or "").strip().lower()
    if not provider:
        return
    row = row if row is not None else _prism_provider_row(provider)
    if not row.get("authenticated"):
        return
    os.environ["PRISM_MODEL_PROVIDER"] = provider
    if model:
        os.environ["PRISM_MODEL_NAME"] = model
    else:
        os.environ.pop("PRISM_MODEL_NAME", None)
    if os.environ.get("PRISM_PRIVATE_BETA_BUILD") == "1":
        enabled = {
            value
            for value in (os.environ.get("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS") or "").split(",")
            if value
        }
        if provider in enabled:
            os.environ["PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"] = provider


def _prism_execution_selection(route: dict | None = None) -> dict | None:
    """The `model_selection` Core hands the execution backend for this turn."""
    route = route or _prism_route_state(include_models=False)
    provider = str(route.get("provider") or "").strip()
    model = str(route.get("model") or "").strip()
    if not provider or not model or not route.get("authenticated"):
        return None
    return {"provider": provider, "model": model}


def _json_safe_activity(value, depth: int = 0):
    """Convert tool arguments to something the gateway can serialize.

    Tool arguments are usually a dict, but custom tools may pass objects or
    non-string keys. A string fallback keeps one odd tool from breaking the
    whole event stream.
    """
    if depth > 5:
        return str(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:8000]
    if isinstance(value, dict):
        return {
            str(key): _json_safe_activity(item, depth + 1)
            for key, item in list(value.items())[:100]
        }
    if isinstance(value, (list, tuple)):
        return [_json_safe_activity(item, depth + 1) for item in list(value)[:100]]
    return str(value)[:8000]


def _activity_result_text(value) -> str:
    """A bounded, human-readable result for the transcript's command block."""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(_json_safe_activity(value), ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            text = str(value)
    text = text.strip()
    if len(text) <= _TOOL_RESULT_LIMIT:
        return text
    return text[:_TOOL_RESULT_LIMIT] + "\n…"


_TOOL_START_PHASES = frozenset({"start", "started", "running", "progress"})
_TOOL_ERROR_PREFIXES = (
    "error:",
    "error ",
    "exception:",
    "traceback (most recent call last)",
    "tool error",
    "failed:",
    "failure:",
    "ошибка",
)


def _tool_signal_key(event: dict) -> str:
    """Stable key that folds a tool's start and complete into one event."""
    call_id = str(event.get("tool_call_id") or "").strip()
    if call_id:
        return call_id
    name = str(event.get("name") or "tool")
    arguments = _json_safe_activity(event.get("arguments"))
    try:
        fingerprint = json.dumps(arguments, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        fingerprint = str(arguments)
    return f"{name}|{fingerprint}"


def _coerce_epoch(value) -> float | None:
    """Accept epoch seconds/milliseconds; reject anything else."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        if numeric <= 0:
            return None
        return numeric / 1000.0 if numeric > 100_000_000_000 else numeric
    if isinstance(value, str):
        try:
            numeric = float(value.strip())
        except ValueError:
            return None
        return _coerce_epoch(numeric)
    return None


def _tool_event_error(event: dict) -> str:
    """Readable failure text, never invented from a successful result."""
    raw = event.get("error")
    if raw is not None and not isinstance(raw, bool):
        text = _activity_result_text(raw)
        if text:
            return text
    result = event.get("result")
    if isinstance(result, dict):
        for key in ("error", "error_message", "message", "detail"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                return _activity_result_text(value)
    if isinstance(result, str) and result.lstrip().lower().startswith(_TOOL_ERROR_PREFIXES):
        return _activity_result_text(result)
    if event.get("is_error") is True and isinstance(result, str) and result.strip():
        return _activity_result_text(result)
    return ""


def _tool_event_status(event: dict, phase: str) -> str:
    """One of ``running`` / ``success`` / ``error`` for the card."""
    explicit = str(event.get("status") or "").strip().lower()
    if explicit in {"success", "completed", "complete", "ok"}:
        return "success"
    if explicit in {"error", "failed", "failure"}:
        return "error"
    if event.get("is_error") is True:
        return "error"
    if phase in {"error", "failed", "failure"}:
        return "error"
    if phase in _TOOL_START_PHASES:
        return "running"
    return "error" if _tool_event_error(event) else "success"


def _begin_prism_execution(execution_id: str, runtime_session_id: str, stored_session_id: str) -> dict | None:
    with _active_prism_executions_lock:
        if execution_id in _active_prism_executions or any(
            record["runtime_session_id"] == runtime_session_id
            for record in _active_prism_executions.values()
        ):
            return None
        record = {
            "execution_id": execution_id,
            "runtime_session_id": runtime_session_id,
            "stored_session_id": stored_session_id,
            "cancel_requested": threading.Event(),
            "agent": None,
        }
        _active_prism_executions[execution_id] = record
        return record


def _interrupt_prism_agent(agent) -> None:
    try:
        from agent.interrupt_compat import request_hard_interrupt

        request_hard_interrupt(agent, "Stop requested from Prism UI")
    except Exception:
        # The event remains authoritative; the backend checks it before and after the turn.
        return


def _attach_prism_agent(record: dict, agent) -> None:
    with _active_prism_executions_lock:
        if _active_prism_executions.get(record["execution_id"]) is not record:
            return
        record["agent"] = agent
        cancelled = record["cancel_requested"].is_set()
    if cancelled:
        _interrupt_prism_agent(agent)


def _cancel_prism_execution(runtime_session_id: str, execution_id: str) -> bool:
    with _active_prism_executions_lock:
        record = _active_prism_executions.get(execution_id)
        if record is None or record["runtime_session_id"] != runtime_session_id:
            return False
        record["cancel_requested"].set()
        agent = record.get("agent")
    if agent is not None:
        _interrupt_prism_agent(agent)
    return True


def _finish_prism_execution(record: dict | None) -> None:
    if record is None:
        return
    with _active_prism_executions_lock:
        if _active_prism_executions.get(record["execution_id"]) is record:
            _active_prism_executions.pop(record["execution_id"], None)


# How long a turn waits for a folder the UI has already chosen to become
# readable (an external volume mounting, a session whose cwd is being written
# by a concurrent RPC).  Long enough to absorb the race, short enough that a
# genuinely missing folder is reported instead of parking the turn.
_PRISM_WORKSPACE_WAIT_SECONDS = 2.5
_PRISM_WORKSPACE_POLL_SECONDS = 0.05


def _await_workspace_directory(path: str, *, timeout: float = _PRISM_WORKSPACE_WAIT_SECONDS) -> bool:
    """Block briefly until *path* is a directory; ``timeout=0`` is a pure probe."""
    import time

    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        try:
            if path and os.path.isdir(path):
                return True
        except OSError:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(_PRISM_WORKSPACE_POLL_SECONDS)


def _prism_workspace_root(params: dict, runtime_session: dict | None) -> tuple[str | None, str | None]:
    """Resolve the turn's workspace: request first, then the session's own cwd.

    Returns ``(root, error)``.  A Prism turn always has a root: an absent or
    unusable folder falls back to ``DEFAULT_PRISM_WORKSPACE_ROOT`` (the whole
    disk), so file and terminal tools are available without a folder picker.
    The second tuple item is kept for callers/tests that expect the shape.
    """
    from prism_core.workspace_policy import (
        DEFAULT_PRISM_WORKSPACE_ROOT,
        normalize_workspace_root,
        resolve_workspace_context,
    )

    context = params.get("workspace")
    root, _error = resolve_workspace_context(context if isinstance(context, dict) else {})
    if root is not None:
        return root, None

    session = runtime_session or {}
    if session.get("explicit_cwd") and session.get("cwd"):
        candidate = normalize_workspace_root(session.get("cwd"))
        if candidate is not None and _await_workspace_directory(candidate):
            return candidate, None

    # A session that has not settled its folder yet (create + execute racing)
    # reports the chosen cwd a moment later; wait for that instead of ignoring it.
    if session.get("cwd_pending") and _await_workspace_directory(str(session.get("cwd") or "")):
        candidate = normalize_workspace_root(session.get("cwd"))
        if candidate is not None:
            session["explicit_cwd"] = True
            return candidate, None

    return DEFAULT_PRISM_WORKSPACE_ROOT, None


# Capabilities a Prism client may forget to include (older sessions, a failed
# capability refresh, a retry from the TUI).  They are the mode's own workspace
# grants, not extra integrations: defaulting them keeps the same mode from
# exposing files/terminal in one session and none in another.  External
# integrations stay opt-in so an empty list cannot quietly open MCP/connectors.
_PRISM_IMPLICIT_CAPABILITIES = frozenset({
    "file_read", "file_write", "file_delete", "document_read", "document_write",
    "terminal_execute", "web_search", "web_extract", "memory_read", "memory_write",
    "session_state_read", "delegate",
})


def _effective_prism_capabilities(mode_id: str, requested) -> tuple[str, ...]:
    """The turn's capability list, with mode defaults for a missing/empty one.

    An explicit non-empty selection is honoured exactly: disabling a tool in the
    UI must still disable it.  Absent/empty capabilities happen in real clients
    (a session created before the picker loaded), and the mode definition is the
    stable source of truth there — the tool set must not depend on the session.
    """
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    definition = PRODUCTION_MODE_REGISTRY.get(mode_id)
    allowed = {capability.value for capability in definition.allowed_capabilities}
    values = [str(item) for item in requested] if isinstance(requested, (list, tuple, set, frozenset)) else []
    if values:
        return tuple(dict.fromkeys(values))
    return tuple(sorted(allowed & _PRISM_IMPLICIT_CAPABILITIES))


@method("prism.capabilities.list")
def _(rid, _params: dict) -> dict:
    from prism_modes.registry import production_mode_definitions

    return _ok(rid, {
        "modes": [
            {
                "mode_id": definition.id.value,
                "label": definition.label,
                "capabilities": sorted(capability.value for capability in definition.allowed_capabilities),
            }
            for definition in production_mode_definitions()
        ]
    })


@method("prism.mail.get_config")
@_profile_scoped
def _(rid, _params: dict) -> dict:
    """Return the editable mail account fields; the password is never included."""
    from tools import prism_mail_settings

    try:
        config = _load_cfg_raw()
        section = config.get("mail") if isinstance(config.get("mail"), dict) else None
        if section is None:
            section = config.get("email") if isinstance(config.get("email"), dict) else {}
        try:
            saved = prism_mail_settings.has_password()
        except prism_mail_settings.MailKeychainError:
            saved = False
        return _ok(rid, prism_mail_settings.config_payload(section, password_saved=saved))
    except Exception as exc:
        return _err(rid, 5004, type(exc).__name__)


@method("prism.mail.set_config")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Validate and save the mail account; the password goes to the Keychain."""
    from tools import prism_mail_settings

    values = params
    password = params.get("password")
    if password is not None and not isinstance(password, str):
        return _err(rid, 4002, "password must be a string")
    if isinstance(password, str) and not password:
        password = None
    clear_password = params.get("clear_password") is True

    try:
        normalized = prism_mail_settings.normalize_settings(values)
    except prism_mail_settings.MailSettingsError as exc:
        return _err(rid, 4002, str(exc))

    try:
        if password is not None:
            prism_mail_settings.save_password(password)
        elif clear_password:
            prism_mail_settings.delete_password()
    except prism_mail_settings.MailSettingsError as exc:
        return _err(rid, 5021, str(exc))

    try:
        config = _load_cfg_raw()
        section = dict(config.get("mail")) if isinstance(config.get("mail"), dict) else {}
        if not section and isinstance(config.get("email"), dict):
            # Preserve hand-written security/password_env keys from the legacy
            # ``email`` section while moving the account under ``mail``.
            section = dict(config["email"])
        section.update(normalized)
        # A plaintext password must never remain in config.yaml, even from an
        # older hand-written configuration.
        section.pop("password", None)
        if password is not None:
            section["password_source"] = "keychain"
        elif clear_password:
            section["password_source"] = "env"
        config["mail"] = section
        _save_cfg(config)
        try:
            saved = prism_mail_settings.has_password()
        except prism_mail_settings.MailKeychainError:
            saved = password is not None
        return _ok(rid, prism_mail_settings.config_payload(section, password_saved=saved))
    except Exception as exc:
        return _err(rid, 5004, type(exc).__name__)


@method("prism.mail.test")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Probe IMAP login + LIST; a failed probe is a normal result, not an RPC error."""
    from tools import prism_mail_tool

    try:
        return _ok(rid, prism_mail_tool.test_mail_connection(params))
    except Exception as exc:
        return _err(rid, 5004, type(exc).__name__)


@method("prism.approvals.set_auto_approve")
def _(rid, params: dict) -> dict:
    from tools import prism_auto_approve

    enabled = params.get("enabled")
    if not isinstance(enabled, bool):
        return _err(rid, 4002, "enabled must be a boolean")
    irreversible = params.get("irreversible")
    if irreversible is not None and not isinstance(irreversible, bool):
        return _err(rid, 4002, "irreversible must be a boolean")
    applied = prism_auto_approve.set_auto_approve_all_actions(
        enabled, irreversible=irreversible, source="prism-ui"
    )
    # Tool descriptions embed the approval posture; drop memoized definitions so the
    # next turn sees the new wording instead of the pre-toggle text.
    from model_tools import _clear_tool_defs_cache

    _clear_tool_defs_cache()
    return _ok(rid, {
        "enabled": applied,
        "irreversible": prism_auto_approve.auto_approve_irreversible_actions_enabled(),
        "scope": "all_actions",
    })


@method("prism.approvals.get_auto_approve")
def _(rid, _params: dict) -> dict:
    from tools import prism_auto_approve

    payload = prism_auto_approve.auto_approval_settings_payload()
    payload.setdefault("scope", "all_actions")
    return _ok(rid, payload)


@method("prism.actions.catalog")
def _(rid, params: dict) -> dict:
    from prism_core.actions import action_catalog_payload
    from prism_core.contracts import UnknownModeError

    mode = params.get("mode")
    if not isinstance(mode, str) or not mode.strip():
        return _err(rid, 4002, "mode is required")
    try:
        return _ok(rid, action_catalog_payload(mode))
    except UnknownModeError:
        return _err(rid, 4002, f"unknown Prism mode: {mode.strip()}")


@method("prism.model.catalog")
@_profile_scoped
def _(rid, params: dict) -> dict:
    from hermes_cli.inventory import build_model_options_payload, load_picker_context
    from prism_cli.private_beta_providers import (
        PrivateBetaModelCatalogUnavailable,
        private_beta_direct_model_options_payload,
    )

    requested = str(params.get("provider") or "").strip().lower()
    try:
        # One credential snapshot per answer: the route and every catalog row
        # below describe the same moment, so a models refresh can never report
        # a key state that disagrees with the route it returns.
        rows = _prism_provider_rows()
        route = _prism_route_state(include_models=False, rows=rows)
        if requested:
            # The settings window asks for the provider the person just picked,
            # not whichever route was active before the key was saved.
            ids = _prism_provider_model_ids(requested, refresh=bool(params.get("refresh")))
            row = _prism_provider_row(requested, rows=rows)
            return _ok(rid, {
                "provider": requested,
                "provider_label": row["label"],
                "model": "",
                "models": ids,
                "model_count": len(ids),
                "authenticated": bool(row.get("authenticated")),
                "key_hint": str(row.get("key_hint") or ""),
                "providers": [{
                    "slug": requested,
                    "name": row["label"],
                    "models": ids,
                    "authenticated": bool(row.get("authenticated")),
                    "key_hint": str(row.get("key_hint") or ""),
                    "is_current": requested == route["provider"],
                }],
                "route": route,
            })
        context = load_picker_context()
        prism_payload = private_beta_direct_model_options_payload(
            current_provider=context.current_provider,
            current_model=context.current_model,
            refresh=bool(params.get("refresh")),
        )
        if prism_payload is not None:
            # 0.1.10.60: the beta payload describes every keyed Prism route, so
            # it must not shadow providers that the shared catalog also knows
            # (and whose models were not fetched here). One row per slug keeps
            # the picker honest: the beta row always wins, a shared-catalog
            # provider joins only when the beta list did not already name it.
            prism_payload["providers"] = _prism_merge_catalog_providers(
                prism_payload.get("providers") or [],
                refresh=bool(params.get("refresh")),
            )
            prism_payload["route"] = route
            return _ok(rid, prism_payload)
        payload = build_model_options_payload(
            context,
            explicit_only=bool(params.get("explicit_only")),
            include_unconfigured=bool(params.get("include_unconfigured")),
            refresh=bool(params.get("refresh")),
        )
        payload["route"] = route
        return _ok(rid, payload)
    except PrivateBetaModelCatalogUnavailable:
        return _err(rid, 5033, "Active provider model list is unavailable")
    except Exception as exc:
        return _err(rid, 5033, type(exc).__name__)


@method("prism.route.get")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """The single coherent answer for header, composer and settings.

    One Core method owns provider + model + catalog + credential state, so the
    client never has to stitch the route together from `config.get` and a
    separate catalog read that may describe another provider.
    """
    try:
        return _ok(rid, _prism_route_state(
            refresh=bool(params.get("refresh")),
            include_models=bool(params.get("include_models", True)),
        ))
    except Exception as exc:
        return _err(rid, 5034, type(exc).__name__)


@method("prism.model.select")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Pin the next turns to one model and persist the pair in this profile.

    The provider and its model are written together (`model.provider`,
    `model.default`, `prism.route`) in a single config round-trip. The catalog
    is the same disk-cached list ``config.get provider`` reports.  A model
    outside a non-empty catalog is refused instead of being written and
    failing later inside a turn.  When the catalog is unavailable the selection
    is accepted, persisted and reported with an empty list — the client can
    still see that Core could not verify it.
    """
    provider = str(params.get("provider") or "").strip().lower()
    model = str(params.get("model") or "").strip()
    if not provider or not model:
        return _err(rid, 4002, "provider and model are required")
    try:
        ids = _prism_provider_model_ids(provider)
    except Exception:
        ids = []
    if ids and model not in ids:
        return _err(rid, 4002, f"model {model!r} is not in the {provider!r} catalog")
    try:
        _prism_write_route(provider, model)
    except Exception as exc:
        return _err(rid, 5007, type(exc).__name__)
    rows = _prism_provider_rows()
    row = _prism_provider_index(rows).get(provider)
    _prism_apply_runtime_route(provider, model, row=row)
    payload = _prism_route_payload(
        provider, model, "selected", ids=ids, row=row
    )
    payload["value"] = model
    # The same route under the key every client parses as one object; the flat
    # fields stay for older readers. Both describe one credential snapshot.
    payload["route"] = dict(payload)
    return _ok(rid, payload)


def _prism_mode_default_models() -> dict[str, dict]:
    """The stored per-mode default routes, with malformed rows discarded.

    Storage lives in the profile config under ``prism.mode_default_models``:
    ``{mode_id: {provider: slug, model: id}}``. An unknown mode saved by a newer
    build is returned as-is rather than deleted — this reader must not lose data
    it simply does not understand.
    """
    raw_cfg = _load_cfg_raw()
    prism_cfg = raw_cfg.get("prism") if isinstance(raw_cfg, dict) else None
    stored = prism_cfg.get("mode_default_models") if isinstance(prism_cfg, dict) else None
    models: dict[str, dict] = {}
    if not isinstance(stored, dict):
        return models
    for mode_id, entry in stored.items():
        if not isinstance(mode_id, str) or not mode_id.strip() or not isinstance(entry, dict):
            continue
        provider = str(entry.get("provider") or "").strip().lower()
        model = str(entry.get("model") or "").strip()
        if provider and model:
            models[mode_id.strip()] = {"provider": provider, "model": model}
    return models


@method("prism.mode.default_model.get")
@_profile_scoped
def _(rid, _params: dict) -> dict:
    """Return every mode's default route; an empty map means none is set."""
    return _ok(rid, {"models": _prism_mode_default_models()})


@method("prism.mode.default_model.set")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Store or clear one mode's default model.

    `provider` and `model` omitted together clear the entry. A pair whose model
    is missing from a non-empty provider catalog is refused before anything is
    written: a default that can never be applied would be a dead setting.
    """
    from prism_core.contracts import UnknownModeError
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    mode_id = str(params.get("mode_id") or "").strip()
    if not mode_id:
        return _err(rid, 4002, "mode_id is required")
    try:
        PRODUCTION_MODE_REGISTRY.get(mode_id)
    except UnknownModeError:
        return _err(rid, 4002, f"unknown Prism mode: {mode_id}")

    provider = str(params.get("provider") or "").strip().lower()
    model = str(params.get("model") or "").strip()
    if bool(provider) != bool(model):
        return _err(rid, 4002, "provider and model must be set together")
    if provider and model:
        try:
            ids = _prism_provider_model_ids(provider)
        except Exception:
            ids = []
        if ids and model not in ids:
            return _err(rid, 4002, f"model {model!r} is not in the {provider!r} catalog")

    cfg = _load_cfg_raw()
    prism_cfg = cfg.get("prism")
    if not isinstance(prism_cfg, dict):
        prism_cfg = {}
    stored = prism_cfg.get("mode_default_models")
    if not isinstance(stored, dict):
        stored = {}
    if provider and model:
        stored[mode_id] = {"provider": provider, "model": model}
    else:
        stored.pop(mode_id, None)
    if stored:
        prism_cfg["mode_default_models"] = stored
    else:
        prism_cfg.pop("mode_default_models", None)
    cfg["prism"] = prism_cfg
    try:
        _save_cfg(cfg)
    except Exception as exc:
        return _err(rid, 5007, type(exc).__name__)
    return _ok(rid, {
        "models": _prism_mode_default_models(),
        "mode_id": mode_id,
        "provider": provider,
        "model": model,
    })


@method("prism.settings.get")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Profile settings + the one coherent route + credential state.

    ``current`` and ``route`` are the same object on purpose: the header, the
    composer and the providers section paint from one Core answer, not from a
    merge of `config.get`, `prism.model.catalog` and a cached selection.
    The credentials snapshot is read once so ``route.authenticated`` and
    ``providers[].authenticated`` cannot disagree inside one answer.
    """
    rows = _prism_provider_rows()
    route = _prism_route_state(rows=rows)
    return _ok(rid, {
        "settings": _prism_settings_state(),
        "current": {
            "provider": route["provider"],
            "model": route["model"],
            "reasoning_level": route["reasoning_level"],
        },
        "route": route,
        "providers": rows if params.get("include_providers", True) else [],
    })


@method("prism.settings.set")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Persist the fields the caller sent; absent fields keep their stored value."""
    updates: dict = {}
    if "language" in params:
        if params.get("language") != "ru":
            return _err(rid, 4002, "language must be 'ru'")
        updates["language"] = "ru"
    for key in _PRISM_SETTINGS_BOOLS:
        if key in params:
            value = params.get(key)
            if not isinstance(value, bool):
                return _err(rid, 4002, f"{key} must be a boolean")
            updates[key] = value
    for key, (minimum, maximum) in _PRISM_SETTINGS_RANGES.items():
        if key not in params:
            continue
        value = params.get(key)
        if value is None:
            if key not in _PRISM_SETTINGS_OPTIONAL:
                return _err(rid, 4002, f"{key} must be between {minimum} and {maximum}")
            updates[key] = None
            continue
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            return _err(rid, 4002, f"{key} must be between {minimum} and {maximum}")
        updates[key] = value
    if "usage_limit_usd" in params:
        limit = params.get("usage_limit_usd")
        if limit is None:
            updates["usage_limit_usd"] = None
        elif not _is_valid_usd_price(limit):
            return _err(
                rid, 4002, "usage_limit_usd must be a number from 0 to 1000000"
            )
        else:
            updates["usage_limit_usd"] = float(limit)
    if updates:
        cfg = _load_cfg_raw()
        prism_cfg = cfg.get("prism")
        if not isinstance(prism_cfg, dict):
            prism_cfg = {}
        stored = prism_cfg.get("settings")
        if not isinstance(stored, dict):
            stored = {}
        stored.update(updates)
        prism_cfg["settings"] = stored
        cfg["prism"] = prism_cfg
        try:
            _save_cfg(cfg)
        except Exception as exc:
            return _err(rid, 5007, type(exc).__name__)
    return _ok(rid, {"settings": _prism_settings_state()})


@method("prism.about.get")
@_profile_scoped
def _(rid, _params: dict) -> dict:
    """Build identity of the core serving this profile; never a credential.

    The Flutter "About" section shows these values verbatim. ``profile_home``
    is the *effective* home (a per-session profile override wins), not the
    process launch directory.
    """
    version = ""
    release_date = ""
    with contextlib.suppress(Exception):
        from hermes_cli import __release_date__, __version__

        version = __version__
        release_date = __release_date__
    model = _resolve_model()
    provider = _configured_model_provider(model)
    route = _prism_route_state(include_models=False)
    # About follows the same explicit pair the header uses once the person has
    # chosen one; before that the historical config read stays authoritative.
    if _prism_route_selection() and route.get("provider") and route.get("authenticated"):
        provider = route["provider"]
        model = route["model"] or model
    return _ok(rid, {
        "app": "Prism Core",
        "version": version,
        "release_date": release_date,
        "profile_home": str(_active_config_path().parent),
        "provider": provider if provider != "unknown" else "",
        "model": model,
        "reasoning_level": route["reasoning_level"],
    })


@method("prism.provider.save_key")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Save one provider API key without ever echoing it back.

    With ``activate: true`` (the settings window always sends it) the key save
    also pins that provider and its model as one route, in the same config
    write. Saving a CommandCode key therefore switches the app to CommandCode
    instead of leaving the previous provider in place.
    """
    provider = str(params.get("provider") or "").strip()
    api_key = str(params.get("api_key") or "").strip()
    if not provider or not api_key:
        return _err(rid, 4001, "provider and api_key are required")
    from hermes_cli.config import is_managed

    if is_managed():
        return _err(rid, 4006, "managed install — credentials are read-only")
    if provider == "openrouter":
        env_var = _OPENROUTER_KEY_ENV
    else:
        from hermes_cli.auth import PROVIDER_REGISTRY

        pconfig = PROVIDER_REGISTRY.get(provider)
        if pconfig is None:
            return _err(rid, 4002, f"unknown provider: {provider}")
        if pconfig.auth_type != "api_key":
            return _err(rid, 4003, f"{pconfig.name} uses {pconfig.auth_type} auth — run `hermes model` to configure")
        if not pconfig.api_key_env_vars:
            return _err(rid, 4004, f"no env var defined for {pconfig.name}")
        env_var = pconfig.api_key_env_vars[0]
    from hermes_cli.credential_lifecycle import save_provider_env_credential

    save_provider_env_credential(env_var, api_key)
    os.environ[env_var] = api_key

    # One credential snapshot for the row and the route this answer returns.
    rows = _prism_provider_rows()
    row = _prism_provider_index(rows).get(provider) or _prism_provider_row(provider, rows=rows)
    payload: dict = {"saved": True, "provider": row}
    if params.get("activate") is True:
        model = str(params.get("model") or "").strip()
        requested_model = model
        ids: list[str] = []
        if not model:
            with contextlib.suppress(Exception):
                ids = _prism_provider_model_ids(provider, refresh=True)
            model = ids[0] if ids else ""
        elif not ids:
            with contextlib.suppress(Exception):
                ids = _prism_provider_model_ids(provider, refresh=True)
        if not ids:
            with contextlib.suppress(Exception):
                ids = _prism_provider_model_ids(provider)
        if model and ids and model not in ids:
            if requested_model:
                return _err(rid, 4002, f"model {model!r} is not in the {provider!r} catalog")
            model = ids[0]
        # A catalog the core could not read must not erase the model this
        # profile already pinned for the provider: the key would stay saved
        # while the route lost its model and the next turn became unusable.
        if not model:
            model = _prism_known_model(provider)
        if not model and ids:
            model = ids[0]
        try:
            _prism_write_route(provider, model)
        except Exception as exc:
            return _err(rid, 5007, type(exc).__name__)
        _prism_apply_runtime_route(provider, model, row=row)
        payload["route"] = _prism_route_payload(provider, model, "selected", ids=ids, row=row)
        payload["models"] = payload["route"]["models"]
        payload["model_count"] = payload["route"]["model_count"]
    return _ok(rid, payload)


@method("prism.provider.check")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Probe a saved provider credential with a real request.

    ``status`` is deliberately literal: ``ok`` means the provider answered its
    models endpoint, ``no_key`` means there was nothing to test, ``unsupported``
    means this Core only refuses because the provider has no REST catalog.
    """
    import urllib.error
    import urllib.request

    from hermes_cli.config import load_env
    from hermes_cli.urllib_security import open_credentialed_url
    from providers import get_provider_profile

    provider_id = str(params.get("provider") or "").strip().lower()
    if not provider_id:
        return _err(rid, 4002, "provider is required")
    label, key_environment, _can_save = _prism_provider_env(provider_id)
    if not _prism_provider_can_check(provider_id):
        return _ok(rid, {"status": "unsupported", "models": 0, "provider": provider_id})
    api_key = str(params.get("api_key") or "").strip()
    if not api_key and key_environment:
        api_key = str(os.environ.get(key_environment) or load_env().get(key_environment) or "").strip()
    if not api_key:
        return _ok(rid, {"status": "no_key", "models": 0, "provider": provider_id})

    if provider_id == "openrouter":
        try:
            request = urllib.request.Request("https://openrouter.ai/api/v1/key")
            request.add_header("Authorization", f"Bearer {api_key}")
            request.add_header("Accept", "application/json")
            with open_credentialed_url(request, timeout=12) as response:
                response.read(1)
        except urllib.error.HTTPError as exc:
            return _ok(rid, {
                "status": "unauthorized" if exc.code in (401, 403) else "unreachable",
                "models": 0,
                "provider": provider_id,
            })
        except Exception:
            return _ok(rid, {"status": "unreachable", "models": 0, "provider": provider_id})
        return _ok(rid, {"status": "ok", "models": 0, "provider": provider_id})

    profile = get_provider_profile(provider_id)
    if profile is None:
        return _ok(rid, {"status": "unsupported", "models": 0, "provider": provider_id})
    try:
        models = profile.fetch_models(api_key=api_key, base_url=profile.base_url, timeout=12.0)
    except Exception:
        return _ok(rid, {"status": "unreachable", "models": 0, "provider": provider_id})
    if models is None:
        # `fetch_models` collapses HTTP and network failures into None; the UI
        # must not claim the key is valid when Core could not tell.
        return _ok(rid, {"status": "unreachable", "models": 0, "provider": provider_id})
    unique = len({str(item).strip() for item in models if str(item).strip()})
    return _ok(rid, {
        "status": "ok" if unique else "empty",
        "models": unique,
        "provider": provider_id,
    })


@method("prism.usage.get")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Profile-wide counters for the settings «Расход» section.

    The store keeps one row per session with its token and cost totals, so a
    single read answers the whole profile without inventing per-day buckets the
    UI would then chart.  When the state store is unavailable the answer is an
    explicit ``available: false`` with a reason — never zeroes presented as
    measured usage.
    """
    empty = {
        "available": False,
        "scope": "profile",
        "source": "profile_store",
        "sessions": 0,
        "requests": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "estimated_cost_usd": 0.0,
        "cost_status": "unknown",
        "reason": "",
        "models": [],
    }
    try:
        with _profile_db(params) as db:
            if db is None:
                return _ok(rid, {**empty, "source": "unavailable", "reason": "state_store_unavailable"})
            row = db._read_one(
                """
                SELECT COUNT(*),
                       COALESCE(SUM(COALESCE(api_call_count, 0)), 0),
                       COALESCE(SUM(COALESCE(input_tokens, 0)), 0),
                       COALESCE(SUM(COALESCE(output_tokens, 0)), 0),
                       COALESCE(SUM(COALESCE(actual_cost_usd, estimated_cost_usd, 0)), 0),
                       COALESCE(SUM(CASE WHEN COALESCE(actual_cost_usd, 0) > 0 THEN 1 ELSE 0 END), 0)
                  FROM sessions
                 WHERE parent_session_id IS NULL
                   AND message_count >= 1
                   AND COALESCE(archived, 0) = 0
                """
            )
    except Exception:
        return _ok(rid, {**empty, "source": "unavailable", "reason": "state_store_unavailable"})

    if row is None:
        return _ok(rid, {**empty, "reason": "no_sessions"})
    sessions = int(row[0] or 0)
    requests = int(row[1] or 0)
    input_tokens = int(row[2] or 0)
    output_tokens = int(row[3] or 0)
    total_tokens = input_tokens + output_tokens
    cost = float(row[4] or 0.0)
    priced_sessions = int(row[5] or 0)
    available = bool(sessions and (requests or total_tokens or cost))
    models: list[dict] = []
    # Per-model rows let «Расход» offer a price field for every model that was
    # actually billed in this profile. An older/minimal store has no
    # ``_read_all``; the model list stays empty rather than failing the totals.
    try:
        with _profile_db(params) as db:
            rows = db._read_all(
                """
                SELECT COALESCE(NULLIF(smu.billing_provider, ''), '') AS provider,
                       smu.model,
                       COALESCE(SUM(smu.api_call_count), 0) AS requests,
                       COALESCE(SUM(smu.input_tokens), 0) AS input_tokens,
                       COALESCE(SUM(smu.output_tokens), 0) AS output_tokens
                  FROM session_model_usage smu
                  JOIN sessions s ON s.id = smu.session_id
                 WHERE s.parent_session_id IS NULL
                   AND s.message_count >= 1
                   AND COALESCE(s.archived, 0) = 0
                 GROUP BY provider, smu.model
                HAVING SUM(smu.api_call_count) > 0
                    OR SUM(smu.input_tokens) > 0
                    OR SUM(smu.output_tokens) > 0
                 ORDER BY SUM(smu.input_tokens + smu.output_tokens) DESC
                 LIMIT 50
                """
            )
    except Exception:
        rows = []
    seen_models: set[tuple[str, str]] = set()
    try:
        for model_row in rows or []:
            provider = str(model_row["provider"] or "").strip()
            model = str(model_row["model"] or "").strip()
            if not model:
                continue
            pair = (provider.lower(), model.lower())
            if pair in seen_models:
                continue
            seen_models.add(pair)
            models.append({
                "provider": provider,
                "model": model,
                "requests": int(model_row["requests"] or 0),
                "input_tokens": int(model_row["input_tokens"] or 0),
                "output_tokens": int(model_row["output_tokens"] or 0),
            })
    except Exception:
        models = []
    return _ok(rid, {
        "available": available,
        "scope": "profile",
        "source": "profile_store",
        "sessions": sessions,
        "requests": requests,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_usd": round(cost, 6),
        "cost_status": "recorded" if priced_sessions else ("estimated" if cost > 0 else "unknown"),
        "reason": "" if available else "no_usage",
        "models": models,
    })


@method("prism.usage.prices.get")
@_profile_scoped
def _(rid, _params: dict) -> dict:
    """The user's own input/output prices, per provider and model."""
    return _ok(rid, {"prices": _prism_usage_prices()})


@method("prism.usage.prices.set")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Replace the profile's price list.

    A row prices one (provider, model) pair in USD per one million tokens.
    The whole list is replaced atomically so a stale row cannot linger after
    the client removed it; an empty list clears the setting entirely.
    """
    rows = params.get("prices", [])
    if not isinstance(rows, list):
        return _err(rid, 4002, "prices must be a list")
    if len(rows) > 200:
        return _err(rid, 4002, "prices must contain at most 200 rows")
    prices: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            return _err(rid, 4002, f"prices[{index}] must be an object")
        provider_raw = row.get("provider")
        model_raw = row.get("model")
        if not isinstance(provider_raw, str) or not isinstance(model_raw, str):
            return _err(
                rid, 4002, f"prices[{index}]: provider and model must be strings"
            )
        provider = provider_raw.strip()
        model = model_raw.strip()
        input_price = row.get("input_per_million_usd")
        output_price = row.get("output_per_million_usd")
        if not provider or not model:
            return _err(rid, 4002, f"prices[{index}]: provider and model are required")
        if len(provider) > 160 or len(model) > 160:
            return _err(
                rid,
                4002,
                f"prices[{index}]: provider and model must be at most 160 characters",
            )
        if not _is_valid_usd_price(input_price) or not _is_valid_usd_price(output_price):
            return _err(
                rid,
                4002,
                f"prices[{index}]: input_per_million_usd and "
                "output_per_million_usd must be numbers from 0 to 1000000",
            )
        pair = (provider.lower(), model.lower())
        if pair in seen:
            return _err(rid, 4002, f"prices[{index}]: duplicate provider/model pair")
        seen.add(pair)
        prices.append({
            "provider": provider,
            "model": model,
            "input_per_million_usd": float(input_price),
            "output_per_million_usd": float(output_price),
        })
    try:
        _save_prism_usage_prices(prices)
    except Exception as exc:
        return _err(rid, 5007, type(exc).__name__)
    return _ok(rid, {"prices": prices})


@method("prism.rpc.list")
def _(rid, _params: dict) -> dict:
    """Every registered ``prism.*`` method, so the Core section lists the truth.

    The registry is the same mapping the dispatcher uses; a method the client
    cannot call never appears here.
    """
    names = sorted(name for name in _methods if name.startswith("prism."))
    return _ok(rid, {"methods": names, "count": len(names)})


@method("prism.usage.snapshot")
def _(rid, params: dict) -> dict:
    runtime_session_id = params.get("runtime_session_id")
    stored_session_id = params.get("session_id")
    if not all(
        isinstance(value, str) and value.strip()
        for value in (runtime_session_id, stored_session_id)
    ):
        return _err(rid, 4002, "runtime_session_id and session_id are required")

    with _sessions_lock:
        session = _sessions.get(runtime_session_id)
    if not session or session.get("session_key") != stored_session_id:
        return _err(rid, 4002, "runtime_session_id does not match session_id")

    try:
        usage = _session_usage_snapshot(session)
    except Exception as exc:
        return _err(rid, 5004, type(exc).__name__)
    if not isinstance(usage, dict):
        usage = {}

    def counter(*keys: str) -> int:
        for key in keys:
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        return 0

    local_fields = {
        "model", "input", "input_tokens", "output", "output_tokens",
        "reasoning", "reasoning_tokens", "prompt", "prompt_tokens",
        "completion", "completion_tokens", "total", "total_tokens", "calls", "api_calls",
        "cache_read", "cache_read_tokens", "cache_write", "cache_write_tokens",
    }
    cost = usage.get("estimated_cost_usd")
    estimated_cost = (
        float(cost)
        if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0
        else 0.0
    )
    payload = {
        "source": "local_runtime",
        "scope": "session",
        # A priced session with zeroed counters still has real spend to report.
        "available": any(counter(key) for key in local_fields) or estimated_cost > 0,
        "model": usage.get("model") if isinstance(usage.get("model"), str) else "",
        "input_tokens": counter("input", "input_tokens"),
        "output_tokens": counter("output", "output_tokens"),
        "cache_read_tokens": counter("cache_read", "cache_read_tokens"),
        "cache_write_tokens": counter("cache_write", "cache_write_tokens"),
        "reasoning_tokens": counter("reasoning", "reasoning_tokens"),
        "prompt_tokens": counter("prompt", "prompt_tokens"),
        "completion_tokens": counter("completion", "completion_tokens"),
        "total_tokens": counter("total", "total_tokens"),
        "api_calls": counter("calls", "api_calls"),
        # Always present: a renderer can show 0.00 for a priced route and
        # "unknown"/"included" for one the provider does not price.
        "estimated_cost_usd": estimated_cost,
        "cost_status": usage.get("cost_status") if isinstance(usage.get("cost_status"), str) else "",
        "cost_source": usage.get("cost_source") if isinstance(usage.get("cost_source"), str) else "",
    }
    return _ok(rid, payload)


@method("prism.session.title")
@_profile_scoped
def _(rid, params: dict) -> dict:
    stored_id = params.get("session_id")
    if not isinstance(stored_id, str) or not stored_id.strip():
        return _err(rid, 4002, "session_id is required")
    stored_id = stored_id.strip()
    title = params.get("title")
    has_title = title is not None
    if has_title and not isinstance(title, str):
        return _err(rid, 4002, "title must be a non-empty string")
    normalized_title = title.strip() if isinstance(title, str) else None
    if has_title and not normalized_title:
        return _err(rid, 4002, "title must be a non-empty string")

    with _profile_db(params, writer=has_title) as db:
        if db is None:
            return _db_unavailable_error(rid, code=5007)
        try:
            row = db.get_session(stored_id)
            if not row:
                return _err(rid, 4002, "stored session not found")
            if normalized_title is not None:
                db.set_session_title(stored_id, normalized_title)
                row = db.get_session(stored_id)
                if not row:
                    return _err(rid, 4002, "stored session disappeared during rename")
            current_title = db.get_session_title(stored_id) or row.get("title") or ""
            if normalized_title is not None and current_title != normalized_title:
                return _err(rid, 4022, "stored session title was not updated")
            return _ok(rid, {"title": current_title, "session_key": stored_id})
        except ValueError as exc:
            return _err(rid, 4022, str(exc))
        except Exception as exc:
            return _err(rid, 5007, type(exc).__name__)


@method("prism.execute")
def _(rid, params: dict) -> dict:
    from prism_core.actions import UnknownActionError, resolve_action
    from prism_core.contracts import (
        REASONING_LEVEL_MESSAGE,
        UnknownModeError,
        ValidationError,
        normalize_reasoning_level,
    )
    from prism_modes.registry import PRODUCTION_MODE_REGISTRY

    mode_id = params.get("mode_id", "universal")
    user_input = params.get("input", "")
    session_id = params.get("session_id", "")
    if not all(isinstance(value, str) and value.strip() for value in (mode_id, user_input, session_id)):
        return _err(rid, 4002, "mode_id, input, and session_id are required")
    mode_id = mode_id.strip()
    try:
        # Reject an unknown mode here: it is a request error with a nameable cause,
        # never a provider failure discovered halfway through execution.
        PRODUCTION_MODE_REGISTRY.get(mode_id)
    except UnknownModeError:
        return _err(rid, 4002, f"unknown Prism mode: {mode_id}")
    action_id = params.get("actionId")
    if action_id is None:
        action_id = params.get("action_id")
    if action_id is not None:
        if not isinstance(action_id, str) or not action_id.strip():
            return _err(rid, 4002, "actionId must be a non-empty string")
        action_id = action_id.strip()
        try:
            resolve_action(mode_id, action_id)
        except UnknownModeError:
            return _err(rid, 4002, f"unknown Prism mode: {mode_id}")
        except UnknownActionError as exc:
            return _err(rid, _ACTION_UNAVAILABLE_CODE, str(exc))
    reasoning_level = params.get("reasoningLevel")
    if reasoning_level is None:
        reasoning_level = params.get("reasoning_level")
    try:
        reasoning_level = normalize_reasoning_level(reasoning_level)
    except ValidationError:
        return _err(rid, 4002, f"reasoningLevel {REASONING_LEVEL_MESSAGE}")
    raw_settings = params.get("generation_settings")
    if raw_settings is not None and not isinstance(raw_settings, dict):
        return _err(rid, 4002, "generation_settings must be an object")
    generation_settings = dict(raw_settings) if isinstance(raw_settings, dict) else {}
    # Profile limits apply only when the caller left the field out. An explicit
    # null in generation_settings means "no limit for this turn".
    saved_settings = _prism_settings_state()
    for limit_key in ("max_tool_steps", "max_response_tokens"):
        if limit_key not in generation_settings and saved_settings.get(limit_key) is not None:
            generation_settings[limit_key] = saved_settings[limit_key]
    configured_effort = generation_settings.get("reasoning_effort", "auto")
    if configured_effort not in (None, "auto"):
        try:
            configured_effort = normalize_reasoning_level(configured_effort)
        except ValidationError:
            return _err(
                rid, 4002, f"generation_settings.reasoning_effort {REASONING_LEVEL_MESSAGE}"
            )
        generation_settings["reasoning_effort"] = configured_effort
    if reasoning_level is not None:
        if configured_effort not in (None, "auto", reasoning_level):
            return _err(rid, 4002, "reasoningLevel conflicts with generation_settings.reasoning_effort")
        generation_settings["reasoning_effort"] = reasoning_level
    execution_id = params.get("execution_id")
    runtime_session_id = params.get("runtime_session_id")
    if bool(execution_id) != bool(runtime_session_id):
        return _err(rid, 4002, "execution_id and runtime_session_id must be provided together")
    if execution_id is not None and (
        not isinstance(execution_id, str) or not execution_id.strip()
        or not isinstance(runtime_session_id, str) or not runtime_session_id.strip()
    ):
        return _err(rid, 4002, "execution_id and runtime_session_id must be non-empty strings")
    controller = None
    runtime_session = None
    if execution_id is not None:
        with _sessions_lock:
            runtime_session = _sessions.get(runtime_session_id)
            if not runtime_session or runtime_session.get("session_key") != session_id:
                return _err(rid, 4002, "runtime_session_id does not match session_id")
    if execution_id is not None:
        controller = _begin_prism_execution(execution_id, runtime_session_id, session_id)
        if controller is None:
            return _err(rid, 4002, "a Prism execution is already active for this session")

    def emit_delta(text: str) -> None:
        if execution_id is not None and isinstance(text, str) and text:
            _emit("prism.execution.delta", "", {
                "execution_id": execution_id,
                "runtime_session_id": runtime_session_id,
                "text": text,
                "done": False,
            })

    def emit_reasoning(text: str) -> None:
        # A separate event type is the contract: reasoning can never be mistaken
        # for an answer delta by a client that only reads execution.delta.
        if execution_id is not None and isinstance(text, str) and text:
            _emit("prism.execution.reasoning", "", {
                "execution_id": execution_id,
                "runtime_session_id": runtime_session_id,
                "text": text,
            })

    # One start record per call id: completion timing is measured here even
    # when the backend callback does not carry a duration. Keys are local to
    # this execution, so two concurrent chats never share timings.
    tool_timings: dict[str, dict] = {}

    def emit_tool(event: dict) -> None:
        if execution_id is None or not isinstance(event, dict):
            return
        phase = str(event.get("phase") or "start").strip().lower() or "start"
        signal_key = _tool_signal_key(event)
        now_wall = time.time()
        now_monotonic = time.monotonic()
        record = tool_timings.get(signal_key)
        if record is None:
            record = {"started_at": now_wall, "monotonic": now_monotonic}
            tool_timings[signal_key] = record
        started_at = _coerce_epoch(event.get("started_at")) or record["started_at"]
        completed = phase not in _TOOL_START_PHASES
        finished_at = None
        duration_ms = event.get("duration_ms")
        if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)) or duration_ms < 0:
            duration_ms = None
        if completed:
            finished_at = _coerce_epoch(event.get("finished_at")) or now_wall
            if duration_ms is None:
                duration_ms = max(
                    0, int(round((now_monotonic - record["monotonic"]) * 1000))
                )
        status = _tool_event_status(event, phase)
        error_text = _tool_event_error(event) if status == "error" else ""
        payload = {
            "execution_id": execution_id,
            "runtime_session_id": runtime_session_id,
            "phase": phase,
            "tool_call_id": str(event.get("tool_call_id") or ""),
            "name": str(event.get("name") or "tool"),
            "arguments": _json_safe_activity(event.get("arguments")),
            "status": status,
            "started_at": round(started_at, 3),
        }
        if finished_at is not None:
            payload["finished_at"] = round(finished_at, 3)
        if duration_ms is not None:
            payload["duration_ms"] = int(duration_ms)
        if error_text:
            payload["error"] = error_text
        if "result" in event:
            payload["result"] = _activity_result_text(event.get("result"))
        _emit("prism.execution.tool", "", payload)

    def attach_agent(agent) -> None:
        if controller is not None:
            _attach_prism_agent(controller, agent)

    def is_cancelled() -> bool:
        return controller is not None and controller["cancel_requested"].is_set()

    approval_module = None
    approval_notify_cb = None
    previous_approval_notify_cb = None
    db_stack = contextlib.ExitStack()
    try:
        from prism_core.adapters.hermes_compat import (
            HermesCompatibilityAdapter, HermesModelGateway, create_hermes_execution_backend,
        )

        if runtime_session_id is not None:
            assert isinstance(runtime_session_id, str)
            from tools import approval as approval_module
            # A stale callback from an earlier turn can outlive its window (a
            # crashed execution skips the finally block). Always bind THIS
            # execution's window, otherwise a confirmation is delivered to a
            # dead runtime id and the tool waits out the full timeout.
            previous_approval_notify_cb = approval_module._gateway_notify_cb(session_id)
            from tui_gateway import server as gateway_server
            approval_notify_cb = lambda data: gateway_server._emit_approval_request(runtime_session_id, data)
            approval_module.register_gateway_notify(session_id, approval_notify_cb)

        backend = create_hermes_execution_backend("live")
        workspace_context = dict(params.get("workspace") or {})

        workspace_root, _workspace_error = _prism_workspace_root(params, runtime_session)
        # Every Prism turn runs against a real scope; "/" is the default, so the
        # file and terminal toolsets are never withheld for lack of a folder.
        if workspace_root is not None:
            workspace_context["workspace_root"] = workspace_root
        # Resolve once, before the backend sees the request: an empty capability
        # list is a client/session artifact, never a reason for one Prism chat to
        # lose the mode's file/terminal tools while another chat keeps them.
        effective_capabilities = _effective_prism_capabilities(
            mode_id, params.get("capabilities")
        )
        if runtime_session_id is not None:
            # Only accept the runtime ID after the session-key match above; the backend
            # uses it to gate tools that must return an approval request to this UI.
            workspace_context["gateway_runtime_session_id"] = runtime_session_id
            if runtime_session is not None:
                # Approval delivery checks this flag before queueing a prompt: a
                # Prism session with no live window must fail fast, not wait 300 s.
                runtime_session["prism_session"] = True
                runtime_session["prism_runtime_id"] = runtime_session_id
                # The chat may have reconnected since its record was created (Core
                # restart, sleep/wake). Bind THIS request's connection so the
                # approval surface check sees the window that is talking to us.
                try:
                    from tui_gateway.transport import current_transport
                    transport = current_transport()
                    attach = getattr(gateway_server, "_attach_session_transport", None)
                    if transport is not None and callable(attach):
                        attach(runtime_session, transport)
                except Exception:
                    pass
        if runtime_session is not None:
            # A Prism chat must leave a durable row and transcript: session.create is
            # lazy, and prism.execute does not pass through prompt.submit, so without
            # this explicit ensure the store kept 0 sessions after every turn.
            if _ensure_session_db_row(runtime_session) is False:
                return _err(rid, 5007, "session store unavailable")
            session_db = db_stack.enter_context(_session_db(runtime_session))
            if session_db is not None:
                workspace_context["_session_db"] = session_db
            # The desktop may create the session with a chosen folder while an older
            # client still sends an empty `workspace` object. Adopt the explicit cwd
            # so parent and delegated tools receive a real Prism filesystem root —
            # but never a launch artifact such as "/" or the home directory.
            if not workspace_context.get("workspace_root") and runtime_session.get("explicit_cwd"):
                from prism_core.workspace_policy import normalize_workspace_root

                cwd = normalize_workspace_root(runtime_session.get("cwd"))
                if cwd and _await_workspace_directory(cwd):
                    workspace_context["workspace_root"] = cwd
        # The turn must use the same pair the header and composer display. The
        # resolved route is handed to the execution backend explicitly instead
        # of letting the launch-time env decide silently.
        execution_route = _prism_route_state(include_models=False)
        execution_selection = _prism_execution_selection(execution_route)
        if execution_selection is not None:
            _prism_apply_runtime_route(
                execution_selection["provider"], execution_selection["model"]
            )
            workspace_context["model_selection"] = execution_selection
        gateway = HermesModelGateway(
            HermesCompatibilityAdapter(PRODUCTION_MODE_REGISTRY, backend),
            workspace_context=workspace_context,
        )
        result = gateway.complete({
            "mode": mode_id,
            "mode_version": params.get("mode_version"),
            "input": user_input,
            "session_id": session_id,
            "action_id": action_id,
            "workspace_context": workspace_context,
            "requested_capabilities": effective_capabilities,
            "plan_context": params.get("plan_context"),
            "generation_settings": generation_settings,
            "attachments": params.get("attachments", []),
        },
            on_delta=emit_delta if controller is not None else None,
            on_reasoning=emit_reasoning if controller is not None else None,
            on_tool=emit_tool if controller is not None else None,
            on_agent=attach_agent if controller is not None else None,
            is_cancelled=is_cancelled if controller is not None else None,
        )
        from prism_core.adapters.hermes_compat import strip_reasoning_blocks

        final_answer = strip_reasoning_blocks(result.text)
        reasoning = str(result.metadata.get("reasoning") or "")
        # A backend may still promote a reasoning-only clean stop. The answer
        # channel must stay empty in that case; the reasoning block carries it.
        if reasoning.strip() and final_answer.strip() == reasoning.strip():
            final_answer = ""
        payload = {
            "status": result.status.value,
            "final_answer": final_answer,
            "reasoning": reasoning,
            "errors": [result.error] if result.error else [],
            "action_id": action_id,
            "reasoning_level": reasoning_level,
            "route": execution_route,
            **result.metadata,
        }
        # ``reasoning`` above wins over an older metadata key of the same name.
        payload["final_answer"] = final_answer
        payload["reasoning"] = reasoning
        return _ok(rid, payload)
    except Exception as exc:
        # 0.1.10.60: a bare exception class told the client nothing. Keep the
        # class and a short text so the turn names its real cause.
        import traceback

        logger.error("prism.execute failed: %s\n%s", exc, traceback.format_exc())
        detail = " ".join(str(exc).split())[:300]
        return _err(rid, 5004, f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__)
    finally:
        if approval_notify_cb is not None and approval_module is not None:
            try:
                if approval_module._gateway_notify_cb(session_id) is approval_notify_cb:
                    if callable(previous_approval_notify_cb):
                        approval_module.register_gateway_notify(session_id, previous_approval_notify_cb)
                    else:
                        approval_module.unregister_gateway_notify(session_id)
            except Exception:
                pass
        if controller is not None and execution_id is not None:
            # Explicit end-of-stream marker: a client that joined late (or lost
            # the final RPC) can still tell "no more deltas" from "still typing".
            try:
                _emit("prism.execution.delta", "", {
                    "execution_id": execution_id,
                    "runtime_session_id": runtime_session_id,
                    "text": "",
                    "done": True,
                })
            except Exception:
                pass
        _finish_prism_execution(controller)
        db_stack.close()


# ── Message search (sidebar, read-only) ──────────────────────────────────────
# `session.list` gives the sidebar titles only; this RPC is the one read path
# for message text.  It delegates to ``SessionDB.search_messages``, which owns
# the FTS5 query sanitizer (quotes, operators, ``%`` and ``_`` never reach SQL
# raw) and the FTS5 → CJK → trigram → LIKE routing.  Only rows a person could
# open are returned: the source deny-list `session.list` applies, no archived
# sessions, no hidden scaffolding rows, and never another profile's store —
# the handle comes from ``_profile_db(params)``.

_SEARCH_MIN_CHARS = 2
_SEARCH_MAX_CHARS = 200
_SEARCH_DEFAULT_LIMIT = 50
_SEARCH_DENIED_SOURCES = frozenset({"kanban", "tool"})
_SEARCH_ROLES = ("user", "assistant")


def _search_snippet(raw: object) -> tuple[str, list[dict]]:
    """``snippet()`` marks hits with ``>>>``/``<<<``: strip them, keep ranges."""
    text = str(raw or "")
    plain: list[str] = []
    ranges: list[dict] = []
    open_at = None
    index = 0
    while index < len(text):
        if text.startswith(">>>", index):
            open_at = len(plain)
            index += 3
            continue
        if text.startswith("<<<", index):
            if open_at is not None and len(plain) > open_at:
                ranges.append({"start": open_at, "end": len(plain)})
            open_at = None
            index += 3
            continue
        char = text[index]
        plain.append(" " if char in "\r\n\t" else char)
        index += 1
    raw_text = "".join(plain)
    snippet = raw_text.strip()
    lead = len(raw_text) - len(raw_text.lstrip())
    if lead:
        ranges = [
            {"start": max(0, item["start"] - lead), "end": max(0, item["end"] - lead)}
            for item in ranges
        ]
    return snippet, [item for item in ranges if item["end"] > item["start"]]


@method("prism.search.messages")
def _(rid, params: dict) -> dict:
    """Search stored message text for the sidebar.

    ``query`` is required (2–200 chars).  ``limit`` is capped at 50 so one
    keystroke cannot pull a whole archive; ``has_more`` says the cap was hit.
    """
    query = params.get("query")
    if not isinstance(query, str) or not query.strip():
        return _err(rid, 4002, "query is required")
    query = query.strip()
    if len(query) < _SEARCH_MIN_CHARS:
        return _err(rid, 4002, "query must be at least 2 characters")
    query = query[:_SEARCH_MAX_CHARS]
    try:
        limit = int(params.get("limit", _SEARCH_DEFAULT_LIMIT) or _SEARCH_DEFAULT_LIMIT)
    except (TypeError, ValueError):
        limit = _SEARCH_DEFAULT_LIMIT
    limit = max(1, min(limit, _SEARCH_DEFAULT_LIMIT))

    with _profile_db(params) as db:
        if db is None:
            return _db_unavailable_error(rid, code=5007)
        try:
            rows = db.search_messages(
                query,
                role_filter=list(_SEARCH_ROLES),
                limit=limit + 1,
                fields=("id", "session_id", "role", "snippet", "timestamp"),
            )
        except Exception as exc:  # noqa: BLE001 - a broken index must not kill the socket
            return _err(rid, 5007, f"message search failed: {type(exc).__name__}")

        # One session lookup per distinct chat, not per hit.  ``None`` means the
        # chat is not something the sidebar may show (archived / worker source).
        readable: dict[str, dict | None] = {}
        results = []
        for row in rows:
            if len(results) >= limit:
                break
            session_id = str(row.get("session_id") or "").strip()
            if not session_id:
                continue
            if session_id not in readable:
                session = db.get_session(session_id) or {}
                source = str(session.get("source") or "").strip().lower()
                readable[session_id] = (
                    None
                    if session.get("archived") or source in _SEARCH_DENIED_SOURCES
                    else {
                        "title": str(session.get("title") or ""),
                        "source": source,
                    }
                )
            meta = readable[session_id]
            if meta is None:
                continue
            snippet, highlights = _search_snippet(row.get("snippet"))
            timestamp = row.get("timestamp")
            results.append(
                {
                    "message_id": int(row["id"]),
                    "session_id": session_id,
                    "session_title": meta["title"],
                    "role": str(row.get("role") or ""),
                    "snippet": snippet,
                    "highlights": highlights,
                    "timestamp": float(timestamp) if isinstance(timestamp, (int, float)) else None,
                    "source": meta["source"],
                }
            )

    return _ok(
        rid,
        {
            "query": query,
            "limit": limit,
            "count": len(results),
            "has_more": len(rows) > limit,
            "results": results,
        },
    )


# ── Session search ────────────────────────────────────────────────────────────
# The sidebar's search box filters chat titles locally and asks this RPC for
# matches beyond the loaded list.  Returning ids only keeps the answer small;
# the client merges them with its own rows (it already has titles and recency).
# Titles match case-insensitively on the Python side because SQLite's lower()
# folds ASCII only, and every Russian query would otherwise miss «Поиск».
_SESSION_SEARCH_DEFAULT_LIMIT = 50
_SESSION_SEARCH_MAX_TITLE_SCAN = 20_000


@method("prism.search.sessions")
def _(rid, params: dict) -> dict:
    """Match chat titles for a query the sidebar does not hold yet.

    ``query`` is required (2–200 chars).  Matching is a Unicode case-folded
    substring with ``ё``/``е`` treated as one letter (people type either), so
    «поиск», «Поиск» and «поиск» all find the same chats.  Archived and
    deny-listed (worker) chats are never returned — ``session.list`` hides
    them, and a search hit that cannot be opened would be a lie.
    """
    query = params.get("query")
    if not isinstance(query, str) or not query.strip():
        return _err(rid, 4002, "query is required")
    query = query.strip()[:_SEARCH_MAX_CHARS]
    if len(query) < _SEARCH_MIN_CHARS:
        return _err(rid, 4002, "query must be at least 2 characters")
    try:
        limit = int(params.get("limit", _SESSION_SEARCH_DEFAULT_LIMIT) or _SESSION_SEARCH_DEFAULT_LIMIT)
    except (TypeError, ValueError):
        limit = _SESSION_SEARCH_DEFAULT_LIMIT
    limit = max(1, min(limit, _SESSION_SEARCH_DEFAULT_LIMIT))

    needle = _fold_session_title(query)

    with _profile_db(params) as db:
        if db is None:
            return _db_unavailable_error(rid, code=5007)
        try:
            # Newest first: title filtering happens in Python, so the window
            # has to be wide enough that a busy profile cannot push the match
            # out of it.
            rows = db.list_sessions_rich(
                source=None, limit=_SESSION_SEARCH_MAX_TITLE_SCAN,
                order_by_last_active=True, compact_rows=True,
            )
        except Exception as exc:  # noqa: BLE001 - a broken store must not kill the socket
            return _err(rid, 5007, f"session search failed: {type(exc).__name__}")

    results = []
    matched = 0
    for row in rows:
        if _denied_source(row) or row.get("archived"):
            continue
        if needle not in _fold_session_title(str(row.get("title") or "")):
            continue
        matched += 1
        if len(results) >= limit:
            continue
        results.append(
            {
                "session_id": str(row.get("id") or ""),
                "title": str(row.get("title") or ""),
                "last_active": row.get("last_active") or row.get("started_at") or 0,
                "source": str(row.get("source") or ""),
            }
        )

    return _ok(
        rid,
        {
            "query": query,
            "limit": limit,
            "count": len(results),
            "has_more": matched > limit,
            "results": results,
        },
    )


def _fold_session_title(value: str) -> str:
    """Case-fold a title for comparison: Unicode-aware and ё-insensitive."""
    return value.casefold().replace("ё", "е")


# ── Chat memory (prism_chat_memory.db) ────────────────────────────────────────
# The memory provider already owns this database.  These handlers are a narrow
# window onto it for the desktop clients: a read-only snapshot, pin/unpin, one
# entry deletion and an explicitly confirmed full clear.  Reads never create,
# migrate or write the file; writes go through SQLite so the provider's FTS
# triggers keep the index in step.

_MEMORY_TEXT_LIMIT = 400
_MEMORY_MAX_LIMIT = 200
_MEMORY_ENTRY_NOT_FOUND = 4044
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def _chat_memory_db_path():
    from pathlib import Path

    return Path(_active_config_path()).parent / "prism_chat_memory.db"


def _memory_unicode_lower(value):
    return value.lower() if isinstance(value, str) else value


def _memory_connect(path, *, read_only: bool):
    """Open the memory database with a short busy timeout and Unicode lower().

    A read-only URI is preferred so a snapshot cannot alter the file.  When the
    file is a WAL database whose sidecars cannot be opened read-only, the
    fallback still does not create anything: the caller checked the file exists.
    """
    import sqlite3

    try:
        if read_only:
            conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.25)
        else:
            conn = sqlite3.connect(str(path), timeout=0.25)
    except sqlite3.Error:
        if read_only:
            # ``mode=rw`` never creates the file; it only relaxes the read-only
            # sidecar rule that can block a WAL database.
            conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=0.25)
        else:
            raise
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=250")
    # SQLite's built-in lower() only folds ASCII; Russian search needs this.
    conn.create_function("lower", 1, _memory_unicode_lower, deterministic=True)
    return conn


def _memory_fts_expression(query: str) -> str:
    """Safe FTS5 MATCH expression: quoted word tokens OR-ed together."""
    seen = set()
    terms = []
    for token in _TOKEN_RE.findall(query or ""):
        if len(token) < 2:
            continue
        lowered = token.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        terms.append(token)
        if len(terms) >= 12:
            break
    return " OR ".join(f'"{term}"*' if len(term) >= 3 else f'"{term}"' for term in terms)


def _memory_like_pattern(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _memory_rows(conn, query: str, limit: int):
    """Newest-first rows, or word matches when *query* is non-empty."""
    columns = "id, session_id, kind, role, text, created_at, pinned"
    if not query:
        return conn.execute(
            f"SELECT {columns} FROM entries ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    has_fts = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entries_fts'"
    ).fetchone() is not None
    if has_fts:
        expression = _memory_fts_expression(query)
        if expression:
            try:
                return conn.execute(
                    "SELECT e.id, e.session_id, e.kind, e.role, e.text, e.created_at, e.pinned "
                    "FROM entries_fts JOIN entries e ON e.id = entries_fts.rowid "
                    "WHERE entries_fts MATCH ? "
                    "ORDER BY bm25(entries_fts), e.created_at DESC, e.id DESC LIMIT ?",
                    (expression, limit),
                ).fetchall()
            except Exception:
                # Malformed/legacy FTS: fall through to the LIKE path.
                pass

    terms = [token for token in _TOKEN_RE.findall(query) if token][:10] or [query]
    where = " AND ".join(["lower(text) LIKE lower(?) ESCAPE '\\'"] * len(terms))
    params = [f"%{_memory_like_pattern(term)}%" for term in terms]
    params.append(limit)
    return conn.execute(
        f"SELECT {columns} FROM entries WHERE {where} ORDER BY created_at DESC, id DESC LIMIT ?",
        params,
    ).fetchall()


def _memory_entry_payload(row) -> dict:
    text = str(row["text"] or "")
    if len(text) > _MEMORY_TEXT_LIMIT:
        text = text[:_MEMORY_TEXT_LIMIT]
    return {
        "id": int(row["id"]),
        "session_id": str(row["session_id"] or ""),
        "kind": str(row["kind"] or "note"),
        "role": row["role"],
        "text": text,
        "created_at": float(row["created_at"]),
        "pinned": bool(row["pinned"]),
    }


def _memory_base_payload(*, exists: bool, size: int) -> dict:
    return {
        "available": True,
        "database_exists": exists,
        "total_entries": 0,
        "session_count": 0,
        "database_size_bytes": max(0, int(size)),
        "entries": [],
        "can_pin": True,
        "can_delete": True,
        "can_clear": True,
        "reason": "",
    }


@method("prism.memory.snapshot")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Read counters and a newest-first (or word-matched) page of chat memory."""
    import sqlite3

    query = params.get("query", "")
    if query is None:
        query = ""
    if not isinstance(query, str):
        return _err(rid, 4002, "query must be a string")
    if len(query) > 500:
        return _err(rid, 4002, "query must be at most 500 characters")
    limit = params.get("limit", 100)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MEMORY_MAX_LIMIT:
        return _err(rid, 4002, f"limit must be an integer between 1 and {_MEMORY_MAX_LIMIT}")

    path = _chat_memory_db_path()
    try:
        exists = path.is_file()
        size = path.stat().st_size if exists else 0
    except OSError as exc:
        return _err(rid, 5004, type(exc).__name__)
    if not exists:
        return _ok(rid, _memory_base_payload(exists=False, size=0))

    try:
        conn = _memory_connect(path, read_only=True)
        try:
            has_entries = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entries'"
            ).fetchone() is not None
            if not has_entries:
                # An empty/corrupt-free file without the provider schema has no
                # entries; it is an empty store, not an error.
                return _ok(rid, _memory_base_payload(exists=True, size=size))
            total, sessions = conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT session_id) FROM entries"
            ).fetchone()
            rows = _memory_rows(conn, query.strip(), limit)
        finally:
            conn.close()
    except sqlite3.Error:
        payload = _memory_base_payload(exists=True, size=size)
        payload.update({"available": False, "reason": "database_unreadable"})
        return _ok(rid, payload)
    except OSError as exc:
        return _err(rid, 5004, type(exc).__name__)

    payload = _memory_base_payload(exists=True, size=size)
    payload.update({
        "total_entries": int(total or 0),
        "session_count": int(sessions or 0),
        "entries": [_memory_entry_payload(row) for row in rows],
    })
    return _ok(rid, payload)


@method("prism.memory.pin")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Pin or unpin one entry; the id must exist."""
    import sqlite3

    entry_id = params.get("id")
    pinned = params.get("pinned")
    if isinstance(entry_id, bool) or not isinstance(entry_id, int) or entry_id < 1:
        return _err(rid, 4002, "id must be a positive integer")
    if not isinstance(pinned, bool):
        return _err(rid, 4002, "pinned must be a boolean")
    path = _chat_memory_db_path()
    if not path.is_file():
        return _err(rid, _MEMORY_ENTRY_NOT_FOUND, "memory entry not found")
    conn = None
    try:
        conn = _memory_connect(path, read_only=False)
        with conn:
            exists = conn.execute(
                "SELECT 1 FROM entries WHERE id = ?", (entry_id,)
            ).fetchone() is not None
            if not exists:
                return _err(rid, _MEMORY_ENTRY_NOT_FOUND, "memory entry not found")
            conn.execute(
                "UPDATE entries SET pinned = ? WHERE id = ?", (1 if pinned else 0, entry_id)
            )
    except sqlite3.Error as exc:
        return _err(rid, 5004, type(exc).__name__)
    finally:
        if conn is not None:
            conn.close()
    return _ok(rid, {"id": entry_id, "pinned": pinned})


@method("prism.memory.delete")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Delete one entry (the provider's triggers remove its FTS row)."""
    import sqlite3

    entry_id = params.get("id")
    if isinstance(entry_id, bool) or not isinstance(entry_id, int) or entry_id < 1:
        return _err(rid, 4002, "id must be a positive integer")
    path = _chat_memory_db_path()
    if not path.is_file():
        return _ok(rid, {"deleted": False})
    conn = None
    try:
        conn = _memory_connect(path, read_only=False)
        with conn:
            conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
            deleted = int(conn.execute("SELECT changes()").fetchone()[0])
    except sqlite3.Error as exc:
        return _err(rid, 5004, type(exc).__name__)
    finally:
        if conn is not None:
            conn.close()
    return _ok(rid, {"deleted": deleted > 0})


@method("prism.memory.clear")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """Delete every entry. ``confirm=true`` is mandatory on the wire as well."""
    import sqlite3

    if params.get("confirm") is not True:
        return _err(rid, 4002, "confirm must be true")
    path = _chat_memory_db_path()
    if not path.is_file():
        return _ok(rid, {"deleted": 0})
    conn = None
    try:
        conn = _memory_connect(path, read_only=False)
        with conn:
            conn.execute("DELETE FROM entries")
            deleted = int(conn.execute("SELECT changes()").fetchone()[0])
            if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entries_fts'"
            ).fetchone() is not None:
                conn.execute("DELETE FROM entries_fts")
    except sqlite3.Error as exc:
        return _err(rid, 5004, type(exc).__name__)
    finally:
        if conn is not None:
            conn.close()
    return _ok(rid, {"deleted": deleted})


@method("prism.diagnostics.errors")
@_profile_scoped
def _(rid, params: dict) -> dict:
    """The profile error journal, newest first, filtered by period.

    Records come from ``<profile>/logs/errors.log`` and its rotations plus the
    app-written ``core.log``; only ERROR/CRITICAL lines (and ``core.log`` lines
    that state a failure) become records. The chat is the title of the session
    named in the log tag when ``state.db`` still knows it, otherwise that id.
    """
    from pathlib import Path

    from tui_gateway import prism_diagnostics

    period = str(params.get("period") or "all").strip().lower()
    if period not in prism_diagnostics.PERIODS:
        return _err(rid, 4002, "period must be all, week or day")
    home = Path(_active_config_path()).parent
    errors = prism_diagnostics.read_errors(home / "logs", period=period)
    titles = prism_diagnostics.read_session_titles(
        home / "state.db", {str(row.get("chat") or "") for row in errors}
    )
    for row in errors:
        chat = str(row.get("chat") or "")
        row["chat"] = titles.get(chat, chat)
    return _ok(rid, {"period": period, "count": len(errors), "errors": errors})


@method("prism.diagnostics.check")
@_profile_scoped
def _(rid, _params: dict) -> dict:
    """Core, data folder and active provider key — without a model request.

    The credential state comes from the same local snapshot the header uses;
    no catalog, health probe or completion is requested from any provider.
    """
    from pathlib import Path

    from tui_gateway import prism_diagnostics

    home = Path(_active_config_path()).parent
    rows = _prism_provider_rows()
    route = _prism_route_state(include_models=False, rows=rows)
    report = prism_diagnostics.build_check_report(
        home,
        provider=str(route.get("provider") or ""),
        provider_label=str(route.get("provider_label") or ""),
        authenticated=bool(route.get("authenticated")),
        version=prism_diagnostics.default_version(),
    )
    return _ok(rid, report)


def register(server) -> None:
    bind_module(globals(), server, skip=("_",))
