"""Prism Core RPC contracts exposed through the Gateway."""

from typing import Literal

from pydantic import AliasChoices, Field

from prism_core.attachments import MAX_ATTACHMENTS, MAX_IMAGE_BYTES, MAX_TOTAL_BYTES

from .base import JsonValue, Params, Payload, Result, WireEnum
from .config_free_tier_control import ModelOptionsParams, ModelOptionsResult
from .registry import event, method

# The one reasoning vocabulary on the wire: ``ultra`` is accepted on input and the
# handler normalizes it to ``max`` before any backend sees it, so a result never
# reports a level the runtime cannot apply.
ReasoningLevel = Literal["off", "low", "medium", "high", "xhigh", "max", "ultra"]
AppliedReasoningLevel = Literal["off", "low", "medium", "high", "xhigh", "max"]


class PrismGenerationSettingsParams(Params):
    reasoning_effort: Literal[
        "auto", "off", "low", "medium", "high", "xhigh", "max", "ultra"
    ] = "auto"
    max_response_tokens: int | None = Field(default=None, ge=128, le=32768, strict=True)
    max_tool_steps: int | None = Field(default=None, ge=1, le=100, strict=True)


class PrismAttachmentParams(Params):
    """One composer attachment.

    A native client may send the bytes inline (``data_base64``) or name a local
    file (``path``) plus its display metadata. The path form keeps multi-megabyte
    images off the JSON-RPC wire; the handler reads and validates the file on the
    core's side before any provider sees it.
    """

    filename: str = Field(min_length=1, max_length=160, strict=True)
    mime_type: str = Field(min_length=1, max_length=64, strict=True)
    data_base64: str | None = Field(
        default=None,
        min_length=1,
        max_length=((MAX_IMAGE_BYTES + 2) // 3) * 4,
        strict=True,
    )
    path: str | None = Field(default=None, min_length=1, max_length=4096, strict=True)
    size: int | None = Field(default=None, ge=1, le=MAX_TOTAL_BYTES, strict=True)


class PrismExecuteParams(Params):
    mode_id: str = "universal"
    mode_version: str | None = None
    input: str
    session_id: str
    action_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("actionId", "action_id"),
        description="Catalog action id; must belong to mode_id. actionId is accepted as an alias.",
    )
    reasoning_level: ReasoningLevel | None = Field(
        default=None,
        validation_alias=AliasChoices("reasoningLevel", "reasoning_level"),
        description=(
            "Reasoning depth for this turn (ultra is normalized to max); "
            "reasoningLevel is accepted as an alias."
        ),
    )
    capabilities: list[str] = Field(default_factory=list)
    workspace: dict[str, JsonValue] = Field(default_factory=dict)
    plan_context: dict[str, JsonValue] | None = None
    generation_settings: PrismGenerationSettingsParams = Field(default_factory=PrismGenerationSettingsParams)
    attachments: list[PrismAttachmentParams] = Field(default_factory=list, max_length=MAX_ATTACHMENTS)
    runtime_session_id: str | None = None
    execution_id: str | None = None


class PrismExecutionStatus(WireEnum):
    success = "success"
    pending_approval = "pending_approval"
    error = "error"
    timeout = "timeout"
    cancelled = "cancelled"


class _Open(Result):
    """A pass-through payload whose shape is owned by the Prism core."""

    model_config = Result.model_config | {"extra": "allow"}


class PrismRouteGetParams(Params):
    session_id: str | None = None
    refresh: bool = False
    include_models: bool = True


method(
    "prism.route.get",
    params=PrismRouteGetParams,
    result=_Open,
    doc=(
        "One coherent route: provider, model, catalog and credential state, so the "
        "client never stitches the header together from separate reads."
    ),
)


method(
    "prism.model.catalog",
    params=ModelOptionsParams,
    result=ModelOptionsResult,
    doc="The active provider/model catalog exposed to the Prism native picker.",
)


class PrismModelSelectParams(Params):
    provider: str = Field(min_length=1, max_length=64, strict=True)
    model: str = Field(min_length=1, max_length=160, strict=True)


class PrismModelOption(Result):
    id: str
    label: str


class PrismModelSelectResult(Result):
    value: str
    model: str
    model_label: str
    provider: str
    models: list[PrismModelOption] = Field(default_factory=list)
    model_count: int = 0


method(
    "prism.model.select",
    params=PrismModelSelectParams,
    result=PrismModelSelectResult,
    doc="Persist the selected provider/model for the next Prism turns and return the updated catalog.",
)


class PrismProviderKeyState(Result):
    """One provider's credential state. ``key_hint`` is a mask (last four
    characters at most); the key itself never travels on this wire."""

    id: str
    label: str
    authenticated: bool = False
    key_hint: str = ""
    can_save_key: bool = False


class PrismSettingsState(Result):
    language: str = "ru"
    launch_open_command_center: bool = False
    refresh_catalog_on_launch: bool = False
    max_tool_steps: int | None = None
    max_response_tokens: int | None = None
    notify_threshold_seconds: int = 30
    show_tool_messages: bool = True
    show_message_timestamps: bool = True
    show_live_response: bool = True
    compact_messages: bool = False
    auto_scroll_to_latest: bool = True
    message_font_size: int = Field(default=13, ge=12, le=18, strict=True)
    # «Расход»: no limit means no warning; the warning fires at 80 % of it.
    usage_limit_usd: float | None = Field(default=None, ge=0, le=1_000_000)
    usage_warning_enabled: bool = True


class PrismCurrentRouteState(Result):
    provider: str = ""
    model: str = ""
    reasoning_level: str = "medium"


class PrismSettingsGetParams(Params):
    # The settings window needs credential rows; the chat handshake only needs
    # the behavior flags, and enumerating providers can take a second.
    include_providers: bool = Field(default=True, strict=True)


class PrismSettingsGetResult(Result):
    settings: PrismSettingsState
    current: PrismCurrentRouteState
    providers: list[PrismProviderKeyState] = Field(default_factory=list)


method(
    "prism.settings.get",
    params=PrismSettingsGetParams,
    result=PrismSettingsGetResult,
    doc=(
        "Read the Prism profile settings (UI behavior and generation limits), the "
        "active route, and each provider's credential state. Only a last-four mask "
        "is returned for a saved key."
    ),
)


class PrismSettingsSetParams(Params):
    """Every field is optional; a present field is written, an absent one is left
    alone. ``null`` clears an optional limit."""

    language: Literal["ru"] | None = None
    launch_open_command_center: bool | None = Field(default=None, strict=True)
    refresh_catalog_on_launch: bool | None = Field(default=None, strict=True)
    max_tool_steps: int | None = Field(default=None, ge=1, le=100, strict=True)
    max_response_tokens: int | None = Field(default=None, ge=128, le=32768, strict=True)
    notify_threshold_seconds: int | None = Field(default=None, ge=5, le=3600, strict=True)
    show_tool_messages: bool | None = Field(default=None, strict=True)
    show_message_timestamps: bool | None = Field(default=None, strict=True)
    show_live_response: bool | None = Field(default=None, strict=True)
    compact_messages: bool | None = Field(default=None, strict=True)
    auto_scroll_to_latest: bool | None = Field(default=None, strict=True)
    message_font_size: int | None = Field(default=None, ge=12, le=18, strict=True)
    usage_limit_usd: float | None = Field(default=None, ge=0, le=1_000_000)
    usage_warning_enabled: bool | None = Field(default=None, strict=True)


class PrismSettingsSetResult(Result):
    settings: PrismSettingsState


method(
    "prism.settings.set",
    params=PrismSettingsSetParams,
    result=PrismSettingsSetResult,
    doc="Persist Prism profile settings; the handler applies the same ranges it reads back.",
)


class PrismModeDefaultModelEntry(Result):
    """One mode's default route. The provider is the catalog slug, never a key."""

    provider: str
    model: str


class PrismModeDefaultModelGetParams(Params):
    pass


class PrismModeDefaultModelGetResult(Result):
    models: dict[str, PrismModeDefaultModelEntry] = Field(default_factory=dict)


method(
    "prism.mode.default_model.get",
    params=PrismModeDefaultModelGetParams,
    result=PrismModeDefaultModelGetResult,
    doc=(
        "Read the default model of every Prism Core mode. An empty map means no "
        "mode has a default; the client keeps the previous choice in that case."
    ),
)


class PrismModeDefaultModelSetParams(Params):
    """`provider` and `model` omitted together clear the mode's default."""

    mode_id: str
    provider: str | None = None
    model: str | None = None


class PrismModeDefaultModelSetResult(PrismModeDefaultModelGetResult):
    mode_id: str = ""
    provider: str = ""
    model: str = ""


method(
    "prism.mode.default_model.set",
    params=PrismModeDefaultModelSetParams,
    result=PrismModeDefaultModelSetResult,
    doc=(
        "Store or clear one mode's default model. The pair must name a model of "
        "the provider's catalog when that catalog is available."
    ),
)


class PrismAboutGetParams(Params):
    pass


class PrismAboutGetResult(Result):
    app: str = "Prism Core"
    version: str = ""
    release_date: str = ""
    profile_home: str = ""
    provider: str = ""
    model: str = ""
    reasoning_level: str = "medium"


method(
    "prism.about.get",
    params=PrismAboutGetParams,
    result=PrismAboutGetResult,
    doc=(
        "Read the build identity of the core serving this profile: version, "
        "release date, profile home and the active route. Never a credential."
    ),
)


class PrismProviderSaveKeyParams(Params):
    provider: str = Field(min_length=1, max_length=64, strict=True)
    api_key: str = Field(min_length=1, max_length=4096, strict=True)
    # Saving a key may also make that provider the active route and pick its
    # model in the same round-trip (`methods_prism.py:1171-1172`).
    activate: bool | None = None
    model: str | None = Field(default=None, max_length=160)


class PrismProviderSaveKeyResult(Result):
    saved: bool = True
    provider: PrismProviderKeyState


method(
    "prism.provider.save_key",
    params=PrismProviderSaveKeyParams,
    result=PrismProviderSaveKeyResult,
    doc=(
        "Save an API key for one provider into the profile credential store. The "
        "answer carries only the credential state and a last-four mask."
    ),
)


class PrismProviderCheckParams(Params):
    provider: str = Field(min_length=1, max_length=64, strict=True)
    api_key: str = Field(default="", max_length=4096, strict=True)


class PrismProviderCheckResult(Result):
    status: Literal["ok", "unauthorized", "unreachable", "no_key", "unsupported"] = "ok"
    models: int = 0


method(
    "prism.provider.check",
    params=PrismProviderCheckParams,
    result=PrismProviderCheckResult,
    doc="Check that a Prism private-beta provider credential and endpoint respond.",
)


class PrismExecuteResult(Result):
    status: PrismExecutionStatus
    final_answer: str
    errors: list[str] = Field(default_factory=list)
    action_id: str | None = None
    reasoning_level: AppliedReasoningLevel | None = None
    reasoning_level_status: Literal["not_requested", "applied", "unsupported"] = "not_requested"
    execution_backend: str | None = None
    side_effects: list[str] | None = None
    tool_calls: list[str] | None = None
    verification_status: str | None = None
    receipt: str | None = None
    pending_approvals: list[str] | None = None
    model_config = Result.model_config | {"extra": "allow"}


class PrismActionCatalogParams(Params):
    mode: str = Field(min_length=1, max_length=32, strict=True)


class PrismActionCatalogEntry(Result):
    id: str
    title: str
    hint: str
    instruction: str


class PrismActionCatalogResult(Result):
    mode: str
    actions: list[PrismActionCatalogEntry]


method(
    "prism.actions.catalog",
    params=PrismActionCatalogParams,
    result=PrismActionCatalogResult,
    doc="List the selectable actions of one Prism mode, with the instruction each one sends to the model.",
)


class PrismCapabilityCatalogParams(Params):
    pass


class PrismCapabilityCatalogResult(Result):
    modes: list[dict[str, JsonValue]]


method(
    "prism.capabilities.list",
    params=PrismCapabilityCatalogParams,
    result=PrismCapabilityCatalogResult,
    doc="List Prism Core modes and their declared capabilities for native clients.",
)


class PrismAutoApproveSetParams(Params):
    enabled: bool = Field(strict=True)
    irreversible: bool | None = Field(default=None, strict=True)


class PrismAutoApproveGetParams(Params):
    pass


class PrismAutoApproveResult(Result):
    enabled: bool
    irreversible: bool = False
    scope: Literal["all_actions"] = "all_actions"


method(
    "prism.approvals.set_auto_approve",
    params=PrismAutoApproveSetParams,
    result=PrismAutoApproveResult,
    doc="Enable or disable the owner's global no-confirmation mode for Prism tool actions.",
)

method(
    "prism.approvals.get_auto_approve",
    params=PrismAutoApproveGetParams,
    result=PrismAutoApproveResult,
    doc="Read the process-wide automatic-approval switch currently applied by Prism Core.",
)


class PrismMailConfigParams(Params):
    pass


class PrismMailConfigResult(Result):
    host: str = ""
    port: int = 993
    username: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    from_address: str = Field(default="", alias="from")
    mailbox: str = "INBOX"
    password_saved: bool = False
    password_source: Literal["keychain", "env"] = "env"
    configured: bool = False


method(
    "prism.mail.get_config",
    params=PrismMailConfigParams,
    result=PrismMailConfigResult,
    doc="Read the Mail account fields saved in config.yaml; the password is never returned.",
)


class PrismMailSetParams(Params):
    host: str = Field(max_length=253)
    port: int = Field(default=993, ge=1, le=65535)
    username: str = Field(max_length=255)
    smtp_host: str = Field(default="", max_length=253)
    smtp_port: int = Field(default=465, ge=1, le=65535)
    from_address: str = Field(default="", alias="from", max_length=320)
    mailbox: str = Field(default="INBOX", max_length=255)
    password: str | None = Field(default=None, max_length=4096)
    clear_password: bool = False


method(
    "prism.mail.set_config",
    params=PrismMailSetParams,
    result=PrismMailConfigResult,
    doc="Save the Mail account fields to config.yaml and the password to the macOS Keychain.",
)


class PrismMailTestParams(Params):
    host: str = Field(default="", max_length=253)
    port: int = Field(default=993, ge=1, le=65535)
    username: str = Field(default="", max_length=255)
    smtp_host: str = Field(default="", max_length=253)
    smtp_port: int = Field(default=465, ge=1, le=65535)
    from_address: str = Field(default="", alias="from", max_length=320)
    mailbox: str = Field(default="INBOX", max_length=255)
    password: str | None = Field(default=None, max_length=4096)
    timeout: float | None = Field(default=None, ge=1, le=60)


class PrismMailTestResult(Result):
    ok: bool
    message: str = ""
    folder_count: int = 0
    folders: list[str] = Field(default_factory=list)
    mailbox: str = ""
    server: str = ""
    elapsed_ms: int = 0
    error: str | None = None
    code: str | None = None
    hint: str | None = None
    model_config = Result.model_config | {"extra": "allow"}


method(
    "prism.mail.test",
    params=PrismMailTestParams,
    result=PrismMailTestResult,
    doc="Log in over IMAP and list mailboxes for the draft or saved Mail account.",
)


method(
    "prism.execute",
    params=PrismExecuteParams,
    result=PrismExecuteResult,
    doc="Execute one request through Prism Core and the configured Hermes-compatible runtime.",
)


class PrismExecutionDeltaPayload(Payload):
    """A text chunk correlated to one active Prism execution and runtime session."""

    execution_id: str
    runtime_session_id: str
    text: str
    done: bool = False


event(
    "prism.execution.delta",
    PrismExecutionDeltaPayload,
    doc="One streamed text chunk correlated to its Prism execution and runtime session.",
)


class PrismExecutionReasoningPayload(Payload):
    """A reasoning chunk: separate from the answer channel on purpose."""

    execution_id: str
    runtime_session_id: str
    text: str


event(
    "prism.execution.reasoning",
    PrismExecutionReasoningPayload,
    doc="One streamed reasoning chunk; never part of the answer text.",
)


class PrismExecutionToolPayload(Payload):
    """Tool lifecycle for the answer's process section."""

    execution_id: str
    runtime_session_id: str
    phase: str
    tool_call_id: str = ""
    name: str
    arguments: JsonValue | None = None
    result: str | None = None
    # Card state. ``running`` is emitted with ``phase=start``; a completion is
    # ``success`` unless the tool reported an explicit failure.
    status: str = "running"
    # Readable failure text, present only when ``status`` is ``error``.
    error: str | None = None
    # Wall-clock epoch seconds and measured duration. ``finished_at`` and
    # ``duration_ms`` are absent while the call is still running.
    started_at: float | None = None
    finished_at: float | None = None
    duration_ms: int | None = None


event(
    "prism.execution.tool",
    PrismExecutionToolPayload,
    doc="A tool started or completed inside one Prism execution.",
)


class PrismUsageSnapshotParams(Params):
    runtime_session_id: str
    session_id: str


class PrismUsageSnapshotResult(Result):
    source: str
    scope: str
    available: bool
    model: str
    input_tokens: int
    output_tokens: int
    # Billed cache traffic. Present as a count for the person; the client does
    # not price it, because the user supplies only input/output rates.
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    api_calls: int
    # Provider-priced estimate for this session, read from the same state.db
    # usage rows that feed the token counters. Always present; ``cost_status``
    # distinguishes a real 0.00 from an unpriced/included route.
    estimated_cost_usd: float = 0.0
    cost_status: str = ""
    cost_source: str = ""


method(
    "prism.usage.snapshot",
    params=PrismUsageSnapshotParams,
    result=PrismUsageSnapshotResult,
    doc="Read token and API-call counters from the matching local Prism runtime session only.",
)


class PrismUsageModelRow(Result):
    """One model that was billed in this profile, for the price editor."""

    provider: str = ""
    model: str = ""
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class PrismUsagePrice(Result):
    """One user-set price: USD per one million tokens."""

    provider: str = Field(min_length=1, max_length=160)
    model: str = Field(min_length=1, max_length=160)
    input_per_million_usd: float = Field(ge=0, le=1_000_000)
    output_per_million_usd: float = Field(ge=0, le=1_000_000)


class PrismUsagePricesGetParams(Params):
    pass


class PrismUsagePricesGetResult(Result):
    prices: list[PrismUsagePrice] = Field(default_factory=list)


method(
    "prism.usage.prices.get",
    params=PrismUsagePricesGetParams,
    result=PrismUsagePricesGetResult,
    doc="Read the user's per-model input/output prices from the profile settings.",
)


class PrismUsagePricesSetParams(Params):
    prices: list[PrismUsagePrice] = Field(default_factory=list, max_length=200)


class PrismUsagePricesSetResult(Result):
    prices: list[PrismUsagePrice] = Field(default_factory=list)


method(
    "prism.usage.prices.set",
    params=PrismUsagePricesSetParams,
    result=PrismUsagePricesSetResult,
    doc=(
        "Replace the user's per-model prices. Each row is USD per one million "
        "input/output tokens; an empty list clears the setting."
    ),
)


class PrismUsageGetParams(Params):
    pass


class PrismUsageGetResult(Result):
    """Profile-wide counters from the local state store.

    ``available`` is false when the store has no measured usage; the counters
    stay present so a client does not have to guess at their shape.
    """

    available: bool = False
    scope: str = "profile"
    source: str = "profile_store"
    sessions: int = 0
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    cost_status: str = "unknown"
    reason: str = ""
    models: list[PrismUsageModelRow] = Field(default_factory=list)


method(
    "prism.usage.get",
    params=PrismUsageGetParams,
    result=PrismUsageGetResult,
    doc=(
        "Read profile-wide requests, token and cost totals from the local state "
        "store. Returns available=false with a reason when nothing was measured."
    ),
)


class PrismRpcListParams(Params):
    pass


class PrismRpcListResult(Result):
    methods: list[str] = Field(default_factory=list)
    count: int = 0


method(
    "prism.rpc.list",
    params=PrismRpcListParams,
    result=PrismRpcListResult,
    doc="List every registered prism.* method so a client can show the real RPC surface.",
)


class PrismSessionTitleParams(Params):
    session_id: str
    title: str | None = Field(
        default=None,
        description="Omitted or null reads the current title; a non-empty string renames the session.",
    )


class PrismSessionTitleResult(Result):
    title: str
    session_key: str


method(
    "prism.session.title",
    params=PrismSessionTitleParams,
    result=PrismSessionTitleResult,
    doc="Read a stored Prism session title when title is omitted or null; rename it with a non-empty string.",
)


class PrismMessageSearchParams(Params):
    query: str = Field(min_length=2, max_length=200, strict=True)
    limit: int = Field(default=50, ge=1, le=50, strict=True)


class PrismMessageSearchHighlight(Result):
    start: int
    end: int


class PrismMessageSearchHit(Result):
    message_id: int
    session_id: str
    session_title: str = ""
    role: str
    snippet: str
    highlights: list[PrismMessageSearchHighlight] = Field(default_factory=list)
    timestamp: float | None = None
    source: str = ""


class PrismMessageSearchResult(Result):
    query: str
    limit: int
    count: int
    has_more: bool = False
    results: list[PrismMessageSearchHit] = Field(default_factory=list)


method(
    "prism.search.messages",
    params=PrismMessageSearchParams,
    result=PrismMessageSearchResult,
    doc=(
        "Search stored message text for the sidebar. Only chats session.list would "
        "show are returned; snippet highlights are character ranges in snippet. "
        "The core sanitizes the query and caps the answer at 50 rows."
    ),
)


class PrismSessionSearchParams(Params):
    query: str = Field(min_length=2, max_length=200, strict=True)
    limit: int = Field(default=50, ge=1, le=50, strict=True)


class PrismSessionSearchHit(Result):
    session_id: str
    title: str = ""
    last_active: float = 0
    source: str = ""


class PrismSessionSearchResult(Result):
    query: str
    limit: int
    count: int
    has_more: bool = False
    results: list[PrismSessionSearchHit] = Field(default_factory=list)


method(
    "prism.search.sessions",
    params=PrismSessionSearchParams,
    result=PrismSessionSearchResult,
    doc=(
        "Match chat titles beyond the sidebar's loaded list. Case-insensitive for "
        "every script (Cyrillic included) and ё/е-insensitive; archived chats are "
        "never returned. Clients already hold titles for loaded rows and merge the "
        "ids by session_id."
    ),
)


class PrismMemorySnapshotParams(Params):
    query: str = Field(default="", max_length=500, strict=True)
    limit: int = Field(default=100, ge=1, le=200, strict=True)


class PrismMemoryEntryResult(Result):
    id: int
    session_id: str
    kind: str = "turn"
    role: str | None = None
    text: str
    created_at: float
    pinned: bool = False


class PrismMemorySnapshotResult(Result):
    """Counters describe the whole database; ``entries`` is the requested page."""

    available: bool
    database_exists: bool
    total_entries: int = 0
    session_count: int = 0
    database_size_bytes: int = 0
    entries: list[PrismMemoryEntryResult] = Field(default_factory=list)
    can_pin: bool = True
    can_delete: bool = True
    can_clear: bool = True
    reason: str = ""


method(
    "prism.memory.snapshot",
    params=PrismMemorySnapshotParams,
    result=PrismMemorySnapshotResult,
    doc=(
        "Read chat-memory counters and a newest-first page, or word matches when "
        "query is non-empty. A missing database is an honest empty snapshot; a "
        "read never creates or edits the file."
    ),
)


class PrismMemoryPinParams(Params):
    id: int = Field(ge=1, strict=True)
    pinned: bool = Field(strict=True)


class PrismMemoryPinResult(Result):
    id: int
    pinned: bool


method(
    "prism.memory.pin",
    params=PrismMemoryPinParams,
    result=PrismMemoryPinResult,
    doc="Pin or unpin one chat-memory entry so automatic trimming keeps it.",
)


class PrismMemoryDeleteParams(Params):
    id: int = Field(ge=1, strict=True)


class PrismMemoryDeleteResult(Result):
    deleted: bool


method(
    "prism.memory.delete",
    params=PrismMemoryDeleteParams,
    result=PrismMemoryDeleteResult,
    doc="Delete one chat-memory entry; false when the id no longer exists.",
)


class PrismMemoryClearParams(Params):
    confirm: bool = Field(strict=True)


class PrismMemoryClearResult(Result):
    deleted: int


method(
    "prism.memory.clear",
    params=PrismMemoryClearParams,
    result=PrismMemoryClearResult,
    doc=(
        "Delete every chat-memory entry. The wire call itself must carry "
        "confirm=true; clients ask the user twice before sending it."
    ),
)


# ── Diagnostics ──────────────────────────────────────────────────────────────────────────────

class PrismDiagnosticsPeriod(WireEnum):
    """The error-journal window: everything, the last seven days, or 24 hours."""

    all = "all"
    day = "day"
    week = "week"


class PrismDiagnosticsErrorsParams(Params):
    period: PrismDiagnosticsPeriod = PrismDiagnosticsPeriod.all


class PrismDiagnosticsError(Result):
    """One recorded failure from the profile's ``logs/`` directory.

    ``time`` is epoch seconds in the profile's local wall clock — the log line
    carries no timezone. ``chat`` is the chat title when the session id in the
    log tag resolves in ``state.db``, otherwise that id (empty when the line
    had no tag). ``code`` is a catalog id from ``prism_diagnostics.ERROR_CODES``
    or an empty string when no kind matched. ``message`` is already redacted.
    """

    time: float
    chat: str = ""
    message: str
    code: str = ""


class PrismDiagnosticsErrorsResult(Result):
    period: PrismDiagnosticsPeriod = PrismDiagnosticsPeriod.all
    count: int = 0
    errors: list[PrismDiagnosticsError] = Field(default_factory=list)


method(
    "prism.diagnostics.errors",
    params=PrismDiagnosticsErrorsParams,
    result=PrismDiagnosticsErrorsResult,
    doc=(
        "Read the profile error journal: newest first, at most 200 records, "
        "filtered by period (all, week or day). Never a credential."
    ),
)


class PrismDiagnosticsCheckItem(Result):
    """One row of «Проверить всё». ``ok`` is the verdict, never a guess."""

    id: Literal["core", "data_folder", "provider_key"]
    title: str
    ok: bool
    detail: str


class PrismDiagnosticsCheckResult(Result):
    checked_at: float
    ok: bool
    passed: int = 0
    total: int = 0
    items: list[PrismDiagnosticsCheckItem] = Field(default_factory=list)


class PrismDiagnosticsCheckParams(Params):
    pass


method(
    "prism.diagnostics.check",
    params=PrismDiagnosticsCheckParams,
    result=PrismDiagnosticsCheckResult,
    doc=(
        "Check Prism Core, the profile data folder (a real write probe) and the "
        "active provider's credential state. No request is sent to a model."
    ),
)

