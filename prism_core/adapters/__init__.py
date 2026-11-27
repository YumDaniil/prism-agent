"""Compatibility adapters kept below the Prism core contract."""

from .hermes_compat import (
    HermesCompatibilityAdapter,
    HermesExecutionBackend,
    HermesExecutionRequest,
    HermesExecutionResponse,
    HermesExecutionStatus,
    HermesModelGateway,
    HermesRuntimeExecutionBackend,
    create_hermes_execution_backend,
)

__all__ = [
    "HermesCompatibilityAdapter",
    "HermesExecutionBackend",
    "HermesExecutionRequest",
    "HermesExecutionResponse",
    "HermesExecutionStatus",
    "HermesModelGateway",
    "HermesRuntimeExecutionBackend",
    "create_hermes_execution_backend",
]
