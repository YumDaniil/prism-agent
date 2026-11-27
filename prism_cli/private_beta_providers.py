"""Private-beta provider overlay for Prism's isolated runtime config."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable, Mapping
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from hermes_cli.models import CANONICAL_PROVIDERS

_PROVIDER_SPECS = {
    "alpha-ai": ("Alpha AI", "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY"),
    "opencode-go": ("OpenCode Go", "OPENCODE_GO_API_KEY"),
    "opencode-zen": ("OpenCode Zen", "OPENCODE_ZEN_API_KEY"),
    "minimax": ("MiniMax", "MINIMAX_API_KEY"),
    "deepseek": ("DeepSeek API", "DEEPSEEK_API_KEY"),
    "ollama-cloud": ("Ollama Cloud", "OLLAMA_API_KEY"),
    "openrouter": ("OpenRouter", "OPENROUTER_API_KEY"),
    "anthropic": ("Anthropic", "ANTHROPIC_API_KEY"),
    "xai": ("xAI", "XAI_API_KEY"),
    "nvidia": ("NVIDIA NIM", "NVIDIA_API_KEY"),
    "xiaomi": ("Xiaomi MiMo", "XIAOMI_API_KEY"),
    "arcee": ("Arcee AI", "ARCEEAI_API_KEY"),
    "gmi": ("GMI Cloud", "GMI_API_KEY"),
    "azure-foundry": ("Azure Foundry", "AZURE_FOUNDRY_API_KEY"),
    "alibaba-coding-plan-cn": ("Alibaba Cloud (Coding Plan, China)", "ALIBABA_CODING_PLAN_CN_API_KEY"),
    "alibaba-coding-plan": ("Alibaba Cloud (Coding Plan)", "ALIBABA_CODING_PLAN_API_KEY"),
    "alibaba-token-plan-cn": ("Alibaba Cloud (Token Plan, China)", "ALIBABA_TOKEN_PLAN_CN_API_KEY"),
    "alibaba-token-plan": ("Alibaba Cloud (Token Plan)", "ALIBABA_TOKEN_PLAN_API_KEY"),
    "alibaba-cn": ("Alibaba Cloud DashScope (China)", "DASHSCOPE_API_KEY"),
    "commandcode": ("CommandCode", "COMMANDCODE_API_KEY"),
    "commandcode-anthropic": ("CommandCode (Anthropic)", "COMMANDCODE_API_KEY"),
    "deepinfra": ("DeepInfra", "DEEPINFRA_API_KEY"),
    # 0.1.10.60: hermes_cli resolves Copilot from GITHUB_TOKEN (AIAgent, the
    # Copilot auth exchange and `hermes model` all read it first), so Prism
    # injects that same variable instead of a Prism-only COPILOT_GITHUB_TOKEN
    # the runtime never looked at — a saved key then behaved as "no key".
    "copilot": ("GitHub Copilot", "GITHUB_TOKEN"),
}
_PRIVATE_BETA_DIRECT_PROVIDER_IDS = frozenset({
    "opencode-go", "opencode-zen", "minimax", "deepseek", "ollama-cloud",
    "openrouter", "anthropic", "xai", "nvidia", "xiaomi", "arcee", "gmi", "azure-foundry",
    "alibaba-coding-plan-cn", "alibaba-coding-plan",
    "alibaba-token-plan-cn", "alibaba-token-plan", "alibaba-cn",
    "commandcode", "commandcode-anthropic", "deepinfra", "copilot",
})
_PRIVATE_BETA_PROVIDER_IDS = frozenset({"alpha-ai", *_PRIVATE_BETA_DIRECT_PROVIDER_IDS})
_CUSTOM_PROVIDER_IDS = frozenset({"alpha-ai"})
_PROVIDER_BASE_URL_ENVIRONMENT_NAMES = {"azure-foundry": "AZURE_FOUNDRY_BASE_URL"}
_API_MODES = {"chat_completions", "codex_responses", "anthropic_messages"}
_DIRECT_MODEL_CATALOG_CACHE: dict[str, list[str]] = {}
_DIRECT_MODEL_CATALOG_CACHE_LOCK = threading.Lock()


def _core_preview_scratch_root() -> Path:
    source_file = Path(__file__).resolve(strict=False)
    source_root = source_file.parents[1]
    if source_root.name == "Source" and source_root.parent.name == "PrismRuntime":
        resources_root = source_root.parent.parent
        suffix = resources_root.parts[-6:]
        if (
            len(suffix) != 6
            or suffix[0] != "apps"
            or suffix[1] != "macos"
            or suffix[2] != "build"
            or not suffix[3].endswith(".app")
            or suffix[3] == ".app"
            or suffix[4] != "Contents"
            or suffix[5] != "Resources"
        ):
            raise ValueError("Core preview requires the Prism app bundle from this checkout")
        checkout_root = resources_root
        for _ in range(6):
            checkout_root = checkout_root.parent
    else:
        checkout_root = source_root

    checkout_root = checkout_root.resolve(strict=False)
    hermes_directory = checkout_root / "hermes_cli"
    source_marker = hermes_directory / "providers.py"
    if (
        hermes_directory.is_symlink()
        or not hermes_directory.is_dir()
        or source_marker.is_symlink()
        or not source_marker.is_file()
    ):
        raise ValueError("Core preview requires the Prism source checkout")
    scratch_root = checkout_root / ".prism-build-scratch"
    if scratch_root.is_symlink() or not scratch_root.is_dir():
        raise ValueError("Core-preview checkout scratch must be a real directory")
    return scratch_root.resolve(strict=False)


def validate_private_beta_runtime_home(
    prism_home: object,
    hermes_home: object,
    private_beta_runtime_home: object,
    *,
    user_home: object | None = None,
    core_preview: bool = False,
) -> Path:
    """Require the runtime to be Prism's canonical app-owned beta directory."""
    values = (prism_home, hermes_home, private_beta_runtime_home)
    if any(not isinstance(value, (str, os.PathLike)) or not str(value).strip() for value in values):
        raise ValueError("All private-beta runtime home paths must be set")
    resolved = tuple(Path(str(value)).expanduser().resolve(strict=False) for value in values)
    if resolved[0] != resolved[1] or resolved[0] != resolved[2]:
        raise ValueError("Prism and Hermes runtime namespaces must share the isolated beta home")
    home_value = user_home if user_home is not None else os.environ.get("HOME") or Path.home()
    resolved_user_home = Path(str(home_value)).expanduser().resolve(strict=False)
    if core_preview:
        scratch_root = _core_preview_scratch_root()
        try:
            relative_home = resolved[0].relative_to(scratch_root)
        except ValueError:
            raise ValueError("Core-preview runtime home must stay inside the same checkout scratch directory") from None
        if resolved[0] != resolved_user_home or not relative_home.parts:
            raise ValueError("Core-preview runtime home must match an isolated home inside the same checkout scratch")
        return resolved[0]

    expected = (
        resolved_user_home
        / "Library" / "Application Support" / "Prism Agent" / "Private Beta" / "Runtime"
    ).resolve(strict=False)
    if resolved[0] != expected:
        raise ValueError("Private-beta runtime home must be inside Prism Agent's app-owned namespace")
    return resolved[0]


# Registry providers outside _PROVIDER_SPECS are routed with the credential
# variable their Hermes provider profile already declares (GEMINI_API_KEY,
# GLM_API_KEY, KIMI_API_KEY, …). Only these families are trusted: OAuth,
# external-process and bespoke auth routes cannot be driven by a saved API key,
# and adding them would advertise a route that can only fail.
_BETA_API_KEY_AUTH_TYPES = frozenset({"api_key", "copilot"})
# The free/sentinel routes are deliberately excluded: `custom` is a placeholder
# and `opencode-free` is the keyless tier, neither is a saved-key provider.
_BETA_EXCLUDED_EXTRA_IDS = frozenset({"custom", "opencode-free"})
# Every registry provider outside _PROVIDER_SPECS; _registered_profile_route()
# narrows it to the ones a saved API key can actually drive.
_BETA_EXTRA_PROVIDER_IDS = frozenset(
    str(getattr(profile, "slug", "") or "")
    for profile in CANONICAL_PROVIDERS
    if str(getattr(profile, "slug", "") or "")
) - _PRIVATE_BETA_PROVIDER_IDS


def _registered_profile_route(provider_id: str) -> bool:
    """Whether *provider_id* is an API-key route the shared provider registry can run."""
    if provider_id not in _BETA_EXTRA_PROVIDER_IDS or provider_id in _BETA_EXCLUDED_EXTRA_IDS:
        return False
    try:
        from providers import get_provider_profile

        profile = get_provider_profile(provider_id)
        canonical = str(getattr(profile, "name", "") or "")
        auth_type = str(getattr(profile, "auth_type", "") or "")
        env_vars = tuple(getattr(profile, "env_vars", ()) or ())
        return (
            profile is not None
            and canonical.rsplit(":", 1)[-1].rsplit(".", 1)[-1] == provider_id
            and auth_type in _BETA_API_KEY_AUTH_TYPES
            and bool(env_vars)
        )
    except Exception:  # noqa: BLE001 - a broken registry hides routes, never fails a turn
        return False


def private_beta_direct_provider_ids() -> frozenset[str]:
    """Every provider route the Prism runtime may execute.

    0.1.10.60: this used to be the fixed 22-ID list, so a provider whose key
    the person had saved (zai, gemini, nous, kimi, …) was rejected with
    "Unsupported Prism model provider". The route is now accepted whenever it
    is a registry API-key provider; the per-turn gate still requires that
    provider's own credential, so an unconfigured route fails with a clear
    "no app-owned credential" instead of being silently unsupported.
    """
    return frozenset(
        provider_id
        for provider_id in _PRIVATE_BETA_PROVIDER_IDS | _BETA_EXTRA_PROVIDER_IDS
        if provider_id in _PROVIDER_SPECS or _registered_profile_route(provider_id)
    )


def private_beta_api_key_environment_name(provider_id: str) -> str | None:
    """The credential variable Prism injects for *provider_id*, if it owns one."""
    provider_id = str(provider_id or "").strip().lower()
    if provider_id in _PROVIDER_SPECS:
        return _PROVIDER_SPECS[provider_id][1]
    if _registered_profile_route(provider_id):
        try:
            from providers import get_provider_profile

            env_vars = tuple(getattr(get_provider_profile(provider_id), "env_vars", ()) or ())
        except Exception:  # noqa: BLE001
            return None
        return str(env_vars[0]) if env_vars else None
    return None


def _route_credential(provider_id: str, environment: Mapping[str, str]) -> str:
    """The saved app-owned credential for *provider_id*, or ""."""
    key_env = private_beta_api_key_environment_name(provider_id)
    if not key_env:
        return ""
    value = environment.get(key_env)
    return value.strip() if isinstance(value, str) else ""


def private_beta_direct_model_catalog(provider_id: str) -> list[str] | None:
    """Fetch only the active direct provider's live catalog using its Prism-owned key.

    ``None`` means this is not a Prism private-beta route. For a beta route, every
    missing-key, inactive-provider, unsupported-profile, or network-error case is
    an authoritative empty result so callers cannot expose a static fallback.
    """
    provider_id = str(provider_id or "").strip().lower()
    if provider_id not in private_beta_direct_provider_ids():
        return None
    environment = os.environ
    if environment.get("PRISM_PRIVATE_BETA_BUILD") != "1":
        return None
    try:
        validate_private_beta_model_route(provider_id, "__catalog__", environment)
    except (TypeError, ValueError):
        return []

    api_key = _route_credential(provider_id, environment)
    if not api_key:
        return []
    try:
        from providers import get_provider_profile

        profile = get_provider_profile(provider_id)
        if provider_id == "copilot":
            if not (profile and profile.auth_type == "copilot"):
                return []
            from hermes_cli.models import fetch_github_model_catalog

            catalog = fetch_github_model_catalog(api_key=api_key)
            if not isinstance(catalog, (list, tuple)):
                return []
            live_models = [item.get("id") for item in catalog if isinstance(item, Mapping)]
        else:
            if not (profile and profile.auth_type == "api_key"):
                return []
            if provider_id == "ollama-cloud":
                import urllib.request

                from hermes_cli.urllib_security import open_credentialed_url

                request = urllib.request.Request("https://ollama.com/api/tags")
                request.add_header("Authorization", f"Bearer {api_key}")
                request.add_header("Accept", "application/json")
                with open_credentialed_url(request, timeout=10) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                entries = payload.get("models", []) if isinstance(payload, Mapping) else []
                live_models = [
                    entry if isinstance(entry, str) else entry.get("model") or entry.get("name")
                    for entry in entries
                    if isinstance(entry, (str, Mapping))
                ]
            else:
                base_url = profile.base_url
                if provider_id == "minimax":
                    base_url = "https://api.minimax.io/v1"
                elif provider_id == "deepseek":
                    base_url = "https://api.deepseek.com"
                base_url_environment_name = _PROVIDER_BASE_URL_ENVIRONMENT_NAMES.get(provider_id)
                if base_url_environment_name:
                    base_url = _validated_base_url(environment.get(base_url_environment_name))
                if not base_url:
                    return []
                live_models = profile.fetch_models(api_key=api_key, base_url=base_url)
    except Exception:
        return []

    if not isinstance(live_models, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for model_id in live_models:
        if not isinstance(model_id, str):
            continue
        model_id = model_id.strip()
        endpoint_family = model_id.rsplit("/", 1)[-1].lower()
        if provider_id == "opencode-zen" and endpoint_family.startswith(("gemini-", "jev-")):
            continue
        if model_id and model_id not in seen:
            seen.add(model_id)
            result.append(model_id)
    return result


class PrivateBetaModelCatalogUnavailable(RuntimeError):
    """The active registered provider did not return a usable live catalog."""


def _route_display_name(provider_id: str) -> str:
    """The picker label: Prism's overlay name, else the registry's display name."""
    spec = _PROVIDER_SPECS.get(provider_id)
    if spec is not None:
        return spec[0]
    try:
        from providers import get_provider_profile

        profile = get_provider_profile(provider_id)
        label = str(getattr(profile, "display_name", "") or "") if profile is not None else ""
    except Exception:  # noqa: BLE001
        label = ""
    return label or provider_id


def _cached_route_models(provider_id: str, *, refresh: bool) -> list[str]:
    """Model ids for one keyed route: cache first, one live fetch only when needed."""
    with _DIRECT_MODEL_CATALOG_CACHE_LOCK:
        model_ids = list(_DIRECT_MODEL_CATALOG_CACHE.get(provider_id, []))
    if model_ids and not refresh:
        return model_ids
    model_ids = list(private_beta_direct_model_catalog(provider_id) or [])
    if model_ids:
        with _DIRECT_MODEL_CATALOG_CACHE_LOCK:
            _DIRECT_MODEL_CATALOG_CACHE[provider_id] = list(model_ids)
    return model_ids


def private_beta_direct_model_options_payload(
    *,
    current_provider: str = "",
    current_model: str = "",
    refresh: bool = False,
) -> dict | None:
    """Build the picker payload for **every** keyed Prism route.

    0.1.10.60: this used to describe only `PRISM_PRIVATE_BETA_ACTIVE_PROVIDER`,
    so the model picker offered a single provider even when several had saved
    keys. Every route with a saved credential is now listed (the active one
    first), plus the active route itself when it has no key yet, so the person
    can still see what they must configure. A provider's `models` stays a live
    catalog result — a route whose API could not be read is listed with an
    empty list rather than invented ids.

    A live fetch happens on an explicit refresh, or on a cold per-process
    cache for the active route. The in-memory cache contains model IDs only;
    it is discarded with the isolated Gateway process and never stores
    credentials.
    """
    if os.environ.get("PRISM_PRIVATE_BETA_BUILD") != "1":
        return None
    environment = os.environ
    active_provider = (environment.get("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER") or "").strip().lower()
    available = private_beta_direct_provider_ids()
    if active_provider not in available:
        return None

    current_provider = current_provider if isinstance(current_provider, str) else ""
    current_model = current_model if isinstance(current_model, str) else ""

    keyed = [
        provider_id
        for provider_id in _ordered_beta_provider_ids()
        if provider_id in available and _route_credential(provider_id, environment)
    ]
    ordered = [active_provider, *(pid for pid in keyed if pid != active_provider)]

    providers: list[dict] = []
    for provider_id in ordered:
        is_active = provider_id == active_provider
        authenticated = bool(_route_credential(provider_id, environment))
        if is_active:
            model_ids = _cached_route_models(provider_id, refresh=refresh)
            if refresh and not model_ids:
                # An explicit refresh that cannot read the active catalog is an
                # error the settings window reports, not an empty success.
                raise PrivateBetaModelCatalogUnavailable
        else:
            model_ids = _cached_route_models(provider_id, refresh=False)
        providers.append({
            "slug": provider_id,
            "name": _route_display_name(provider_id),
            "models": model_ids,
            "authenticated": authenticated,
            "is_current": is_active,
        })

    active_models = next(
        (row["models"] for row in providers if row["slug"] == active_provider), []
    )
    is_current = current_provider == active_provider and current_model in active_models
    return {
        "provider": active_provider,
        "model": current_model if is_current else "",
        "providers": providers,
    }


def _ordered_beta_provider_ids() -> list[str]:
    """Prism overlay routes in their declared order, then shared-registry routes."""
    registrable = tuple(
        provider_id
        for provider_id in sorted(_BETA_EXTRA_PROVIDER_IDS)
        if _registered_profile_route(provider_id)
    )
    return [*_PROVIDER_SPECS, *registrable]


def validate_private_beta_model_route(
    provider: object,
    model: object,
    environment: Mapping[str, str],
) -> None:
    """The single decision point for whether a Prism model route may run.

    0.1.10.60: the route list is no longer the fixed 22-ID set. Any provider
    the beta runtime can run (see `private_beta_direct_provider_ids`) is a
    valid route, and the gate below only insists that *this* provider has its
    own saved credential — the same standard alpha-ai and openai-codex meet.

    0.1.10.61: the `PRISM_PRIVATE_BETA_BUILD` flag no longer decides anything
    here. It is a bundle-selection switch, not a permission: the Flutter client
    starts the core without the parent environment, so the flag is absent and
    every keyed route was refused before this check ran. A saved key grants the
    route in either case; a missing key fails with the provider named.
    """
    route = provider.strip().lower() if isinstance(provider, str) else ""
    if route.startswith("custom:") and route != "custom:alpha-ai":
        raise ValueError("This private-beta provider must use its registered route ID")
    if not route:
        raise ValueError("A provider route is required for the selected model")
    provider = route
    allowed_beta_routes = {"custom:alpha-ai", *private_beta_direct_provider_ids()}
    if provider not in allowed_beta_routes:
        raise ValueError(f"Unsupported Prism model provider: {provider}")
    provider_id = provider if provider in _PROVIDER_SPECS else next((
        candidate for candidate in _PROVIDER_SPECS
        if provider == f"custom:{candidate}"
    ), None)
    if provider_id is None:
        # A shared-registry API-key route: the registry owns its endpoint and
        # auth exchange, so there is no Prism overlay to check.
        if not _registered_profile_route(provider):
            raise ValueError(f"Unsupported Prism model provider: {provider}")
        provider_id = provider
    if not isinstance(model, str) or not model.strip():
        raise ValueError("A model ID is required for the selected provider")
    # The key is what grants a route: a saved credential must work even when
    # the bundle's enabled list or the last active provider names another
    # route (the UI can switch routes faster than the runtime variables are
    # refreshed). `__catalog__` is the picker's own read and needs only the key.
    if not _route_credential(provider_id, environment):
        # 0.1.10.61: the one refusal a person can act on — name the route and
        # say plainly that it has no saved key.
        raise ValueError(
            f"Провайдер {provider_id} не имеет сохранённого ключа "
            "(the selected Prism provider has no saved key: add it in Settings)"
        )
    base_url_environment_name = _PROVIDER_BASE_URL_ENVIRONMENT_NAMES.get(provider_id)
    if base_url_environment_name:
        _validated_base_url(environment.get(base_url_environment_name))


def _validated_base_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A provider base URL is required")
    raw = value.strip()
    try:
        parsed = urlsplit(raw)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("The provider base URL is invalid") from exc
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("The provider base URL must not contain credentials, query, or fragment")
    if parsed.scheme == "http":
        import ipaddress

        is_loopback = hostname.lower() == "localhost"
        try:
            is_loopback = is_loopback or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            pass
        if not is_loopback:
            raise ValueError("Remote provider base URLs must use HTTPS")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


def merge_private_beta_custom_providers(
    custom_providers: object,
    provider_settings: object,
    *,
    enabled_provider_ids: Iterable[str],
) -> list[object]:
    """Replace only Prism-owned beta rows; preserve other user custom-provider entries."""
    if custom_providers is None:
        existing: list[object] = []
    elif isinstance(custom_providers, list):
        existing = custom_providers
    else:
        raise ValueError("custom_providers must be a list before applying Prism beta routes")
    if not isinstance(provider_settings, Mapping):
        raise ValueError("Private-beta provider settings must be an object")
    provider_settings = {
        provider_id: settings
        for provider_id, settings in provider_settings.items()
        if provider_id in _CUSTOM_PROVIDER_IDS
    }

    enabled = set(enabled_provider_ids)
    if not enabled.issubset(private_beta_direct_provider_ids()):
        raise ValueError("The bundle enabled an unsupported private-beta provider")

    owned_key_envs = {key_env for _, key_env in _PROVIDER_SPECS.values()}
    owned_ids = set(private_beta_direct_provider_ids()) | {"alpha-ai"}
    merged = []
    for entry in existing:
        if isinstance(entry, Mapping) and entry.get("key_env") in owned_key_envs:
            continue
        if isinstance(entry, Mapping):
            name = entry.get("name")
            provider_key = entry.get("provider_key")
            normalized_name = str(name or "").strip().lower().replace(" ", "-")
            if normalized_name in owned_ids or provider_key in owned_ids:
                raise ValueError("A user custom provider conflicts with a reserved Prism beta provider ID")
        merged.append(entry)

    for provider_id in _CUSTOM_PROVIDER_IDS:
        if provider_id not in enabled:
            continue
        settings = provider_settings.get(provider_id)
        if settings is None:
            continue
        if not isinstance(settings, Mapping):
            raise ValueError("Private-beta provider settings must be an object")
        if set(settings) - {"base_url", "api_mode"}:
            raise ValueError("Private-beta provider settings may contain only base_url and api_mode")
        base_url = _validated_base_url(settings.get("base_url"))
        api_mode = settings.get("api_mode")
        if api_mode not in _API_MODES:
            raise ValueError("The provider API compatibility mode is unsupported")
        name, key_env = _PROVIDER_SPECS[provider_id]
        merged.append({
            "name": name,
            "base_url": base_url,
            "api_mode": api_mode,
            "key_env": key_env,
        })
    return merged


def apply_private_beta_provider_overlay() -> None:
    """Apply the app-owned endpoint overlay to the app's isolated runtime config."""
    if os.environ.get("PRISM_PRIVATE_BETA_BUILD") != "1":
        raise RuntimeError("Private-beta runtime flag is required")
    runtime_home = validate_private_beta_runtime_home(
        os.environ.get("PRISM_HOME"),
        os.environ.get("HERMES_HOME"),
        os.environ.get("PRISM_PRIVATE_BETA_RUNTIME_HOME"),
        core_preview=os.environ.get("PRISM_PRIVATE_BETA_CORE_PREVIEW") == "1",
    )
    config_path = os.environ.get("PRISM_PRIVATE_BETA_PROVIDER_CONFIG", "").strip()
    if not config_path:
        raise RuntimeError("Private-beta provider settings path is required")
    settings_path = Path(config_path).expanduser().resolve(strict=False)
    expected_settings_path = (runtime_home / "private-beta-providers.json").resolve(strict=False)
    if settings_path != expected_settings_path:
        raise RuntimeError("Private-beta provider settings must remain inside the app-owned runtime")
    try:
        payload = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Private-beta provider settings could not be read") from exc
    if not isinstance(payload, dict) or set(payload) != {"providers"}:
        raise RuntimeError("Private-beta provider settings have an invalid format")
    enabled_ids = {
        value for value in os.environ.get("PRISM_PRIVATE_BETA_ENABLED_PROVIDERS", "").split(",")
        if value
    }
    active_provider_id = os.environ.get("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER", "").strip()
    active_provider_settings = payload["providers"] if isinstance(payload["providers"], Mapping) else {}
    if active_provider_id:
        registered_route = (
            active_provider_id in _PRIVATE_BETA_DIRECT_PROVIDER_IDS
            or _registered_profile_route(active_provider_id)
        )
        active_key_env = private_beta_api_key_environment_name(active_provider_id)
        if active_provider_id not in _PROVIDER_SPECS and not registered_route:
            raise RuntimeError("The active private-beta provider is not enabled in this bundle")
        if active_provider_id not in enabled_ids:
            # A provider with a saved key is a valid route on its own (0.1.10.60):
            # the bundle's static enabled list no longer vetoes it.
            if not (active_key_env and (os.environ.get(active_key_env) or "").strip()):
                raise RuntimeError("The active private-beta provider is not enabled in this bundle")
        if registered_route:
            if active_provider_id in active_provider_settings:
                raise RuntimeError("Registered private-beta providers do not accept endpoint overrides")
            base_url_environment_name = _PROVIDER_BASE_URL_ENVIRONMENT_NAMES.get(active_provider_id)
            if base_url_environment_name:
                _validated_base_url(os.environ.get(base_url_environment_name))
        elif not isinstance(active_provider_settings.get(active_provider_id), Mapping):
            raise RuntimeError("The active private-beta custom provider has no saved endpoint settings")
        if not (active_key_env and (os.environ.get(active_key_env) or "").strip()):
            raise RuntimeError("The active private-beta provider has no app-owned credential")
    else:
        active_key_env = None
    # Provider IDs may share one credential variable; a shared variable is not a foreign credential.
    active_base_url_environment_name = _PROVIDER_BASE_URL_ENVIRONMENT_NAMES.get(active_provider_id)
    if any(
        (provider_id != active_provider_id)
        and (key_env != active_key_env)
        and (os.environ.get(key_env) or "").strip()
        for provider_id, (_, key_env) in _PROVIDER_SPECS.items()
    ):
        raise RuntimeError("Unselected private-beta provider credentials must not enter the runtime")
    if any(
        (provider_id != active_provider_id)
        and (environment_name != active_base_url_environment_name)
        and (os.environ.get(environment_name) or "").strip()
        for provider_id, environment_name in _PROVIDER_BASE_URL_ENVIRONMENT_NAMES.items()
    ):
        raise RuntimeError("Unselected private-beta provider endpoints must not enter the runtime")
    from hermes_cli.config import load_config, save_config

    config = load_config()
    current = config.get("custom_providers", [])
    merged = merge_private_beta_custom_providers(
        current,
        payload["providers"],
        enabled_provider_ids=enabled_ids,
    )
    if merged != current:
        config["custom_providers"] = merged
        save_config(config)
