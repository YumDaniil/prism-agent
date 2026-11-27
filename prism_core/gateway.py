"""Provider-neutral model completion boundary for Prism modes."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Iterator, Protocol


class GatewayStatus(StrEnum):
    SUCCESS = "success"
    PENDING_APPROVAL = "pending_approval"
    ERROR = "error"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class GatewayUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class StreamingMetadata:
    streamed: bool = False
    chunks: int = 0
    completed: bool = False


@dataclass(frozen=True)
class GatewayResult:
    status: GatewayStatus
    text: str = ""
    error: str | None = None
    usage: GatewayUsage = field(default_factory=GatewayUsage)
    streaming: StreamingMetadata = field(default_factory=StreamingMetadata)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def success(cls, text: str, *, usage: GatewayUsage | None = None, streaming: StreamingMetadata | None = None, metadata: dict[str, Any] | None = None) -> "GatewayResult":
        return cls(GatewayStatus.SUCCESS, text, usage=usage or GatewayUsage(), streaming=streaming or StreamingMetadata(), metadata=metadata or {})

    @classmethod
    def failure(cls, message: str) -> "GatewayResult":
        return cls(GatewayStatus.ERROR, error=message)

    @classmethod
    def pending_approval(cls, *, metadata: dict[str, Any] | None = None) -> "GatewayResult":
        return cls(GatewayStatus.PENDING_APPROVAL, metadata=metadata or {})

    @classmethod
    def timeout(cls, message: str = "gateway timeout") -> "GatewayResult":
        return cls(GatewayStatus.TIMEOUT, error=message)

    @classmethod
    def cancelled(cls, message: str = "gateway cancelled") -> "GatewayResult":
        return cls(GatewayStatus.CANCELLED, error=message)


class ModelGateway(Protocol):
    def complete(self, request: Any) -> GatewayResult:
        """Return a normalized result; implementations own provider details."""

    def stream(self, request: Any) -> Iterator[str]:
        """Yield text chunks without exposing provider-specific objects."""


class ModelGatewayAdapter:
    """Adapt an injected provider-neutral callable, never importing an SDK."""

    def __init__(self, complete_call, stream_call=None) -> None:
        self._complete_call = complete_call
        self._stream_call = stream_call

    def complete(self, request: Any) -> GatewayResult:
        try:
            value = self._complete_call(request)
        except TimeoutError as exc:
            return GatewayResult.timeout(str(exc) or "gateway timeout")
        except (KeyboardInterrupt, GeneratorExit):
            return GatewayResult.cancelled()
        except Exception as exc:  # provider errors are normalized, not leaked
            return GatewayResult.failure(type(exc).__name__)
        if isinstance(value, GatewayResult):
            return value
        return GatewayResult.success(str(value))

    def stream(self, request: Any) -> Iterator[str]:
        if self._stream_call is None:
            raise NotImplementedError("streaming is not configured")
        for chunk in self._stream_call(request):
            yield str(chunk)


__all__ = ["GatewayResult", "GatewayStatus", "GatewayUsage", "ModelGateway", "ModelGatewayAdapter", "StreamingMetadata"]
