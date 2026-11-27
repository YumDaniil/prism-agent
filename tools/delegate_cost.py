"""Per-delegation usage and cost accounting.

A subagent's token counters live on the child agent (``session_input_tokens`` and
friends); its dollar estimate lives on ``session_estimated_cost_usd`` only when
the pricing layer recognised the route. That estimate is initialised to ``0.0``,
so "unknown tariff" and "genuinely free" were indistinguishable in the result
entry. This module separates them:

* every child exposes the full token buckets (input/output/cache/reasoning);
* cost is recomputed from those buckets with ``estimate_usage_cost`` for the
  child's own model/provider route (so an unmetered child turn cannot erase it);
* an unknown tariff becomes ``amount_usd=None`` + ``status="unavailable"``,
  never a fabricated ``0.0``; ``included`` (subscription) remains a real zero;
* batch results aggregate usage and known cost, and say ``partial`` when only
  some children could be priced.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Optional

logger = logging.getLogger("tools.delegate_tool")

# Statuses that mean "a real dollar amount is present".
KNOWN_COST_STATUSES = frozenset({"actual", "reported", "estimated", "included"})
COST_UNAVAILABLE = "unavailable"


def _int(value: Any) -> int:
    """Non-negative int for a counter that may be None/MagicMock/negative."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def _float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value.strip() else None


@dataclass(frozen=True)
class DelegationUsage:
    """Aggregate token buckets for one child (or a batch of children)."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    api_calls: int = 0

    @property
    def prompt_tokens(self) -> int:
        """Billed prompt tokens: uncached input + cache reads + cache writes."""
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.output_tokens

    def as_dict(self) -> Dict[str, int]:
        """Model-visible result shape.

        ``input`` is uncached input; ``prompt`` is the billed prompt total
        (uncached input + cache reads + cache writes); ``total`` adds output.
        """
        return {
            "input": self.input_tokens,
            "output": self.output_tokens,
            "cache_read": self.cache_read_tokens,
            "cache_write": self.cache_write_tokens,
            "reasoning": self.reasoning_tokens,
            "prompt": self.prompt_tokens,
            "total": self.total_tokens,
        }

    def as_canonical(self):
        from agent.usage_pricing import CanonicalUsage

        return CanonicalUsage(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_read_tokens=self.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens,
            reasoning_tokens=self.reasoning_tokens,
            request_count=max(1, self.api_calls),
        )

    def plus_entry(self, tokens: Any, api_calls: Any = 0) -> "DelegationUsage":
        tokens = tokens if isinstance(tokens, dict) else {}
        return DelegationUsage(
            input_tokens=self.input_tokens + _int(tokens.get("input")),
            output_tokens=self.output_tokens + _int(tokens.get("output")),
            cache_read_tokens=self.cache_read_tokens + _int(tokens.get("cache_read")),
            cache_write_tokens=self.cache_write_tokens + _int(tokens.get("cache_write")),
            reasoning_tokens=self.reasoning_tokens + _int(tokens.get("reasoning")),
            api_calls=self.api_calls + _int(api_calls),
        )


@dataclass(frozen=True)
class DelegationCost:
    """Dollar outcome for one child. ``amount_usd is None`` iff unavailable."""

    amount_usd: Optional[float]
    status: str
    source: str = "none"
    pricing_version: Optional[str] = None
    note: Optional[str] = None


def usage_from_child(child: Any, api_calls: Any = None) -> DelegationUsage:
    """Read the child's session counters (falling back to legacy prompt/completion)."""
    cache_read = _int(getattr(child, "session_cache_read_tokens", 0))
    cache_write = _int(getattr(child, "session_cache_write_tokens", 0))
    input_tokens = _int(getattr(child, "session_input_tokens", 0))
    output_tokens = _int(getattr(child, "session_output_tokens", 0))
    prompt_total = _int(getattr(child, "session_prompt_tokens", 0))
    completion_total = _int(getattr(child, "session_completion_tokens", 0))
    # Older/partial children populate only prompt/completion; prompt INCLUDES cache buckets.
    if not input_tokens and prompt_total:
        input_tokens = max(0, prompt_total - cache_read - cache_write)
    if not output_tokens and completion_total:
        output_tokens = completion_total
    calls = _int(api_calls) or _int(getattr(child, "session_api_calls", 0))
    return DelegationUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_write_tokens=cache_write,
        reasoning_tokens=_int(getattr(child, "session_reasoning_tokens", 0)),
        api_calls=calls,
    )


def resolve_delegation_cost(child: Any, usage: DelegationUsage) -> DelegationCost:
    """Price one child's aggregate usage at ITS model/provider rates.

    Priority: provider-reported cost → recomputed from this child's buckets →
    the child's own positive estimate. A zero from an unknown tariff is never
    trusted: it becomes ``unavailable``/``None``.
    """
    model = _text(getattr(child, "model", None))
    provider = _text(getattr(child, "provider", None))
    base_url = _text(getattr(child, "base_url", None))
    api_key = _text(getattr(child, "api_key", None))
    own_status = (_text(getattr(child, "session_cost_status", None)) or "").lower()
    own_amount = _float(getattr(child, "session_estimated_cost_usd", None))

    if usage.api_calls == 0 and usage.total_tokens == 0:
        # No request was made: the exact spend is zero, not an unknown tariff.
        return DelegationCost(0.0, "estimated", "none")
    if own_status in {"actual", "reported"} and own_amount is not None:
        return DelegationCost(own_amount, own_status, "provider")

    if model and usage.total_tokens > 0:
        try:
            from agent.usage_pricing import estimate_usage_cost

            priced = estimate_usage_cost(
                model, usage.as_canonical(), provider=provider, base_url=base_url, api_key=api_key,
            )
        except Exception:  # pricing must never break a delegation result
            logger.debug("Subagent cost pricing failed for model=%s provider=%s", model, provider, exc_info=True)
            priced = None
        if priced is not None and priced.amount_usd is not None:
            status = priced.status if priced.status in KNOWN_COST_STATUSES else "estimated"
            return DelegationCost(
                float(priced.amount_usd), status, priced.source, priced.pricing_version,
            )

    # The child already priced part of its own run (e.g. a route our snapshot
    # cannot see but the child's accounting recognised). Trust a positive
    # amount even when the status string or the token counters are missing; a
    # zero from an unknown tariff is never trusted.
    if own_amount is not None and own_amount > 0.0:
        status = own_status if own_status in KNOWN_COST_STATUSES else "estimated"
        return DelegationCost(own_amount, status, "agent")
    if own_status == "included" and own_amount is not None:
        return DelegationCost(own_amount, "included", "agent")
    if usage.total_tokens <= 0:
        return DelegationCost(
            None, COST_UNAVAILABLE, "none", None,
            "the child reported API calls but no usage tokens",
        )

    return DelegationCost(
        None, COST_UNAVAILABLE, "none", None,
        "no pricing entry for the child's model/provider route",
    )


def aggregate_child_results(results: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Batch summary: summed tokens, summed KNOWN cost, and an honest status.

    ``cost_status`` is ``partial`` when at least one child was priced and at
    least one was not; ``total_cost_usd`` is then a lower bound. With no priced
    child the total is ``None`` and the status is ``unavailable``.
    """
    usage = DelegationUsage()
    total_cost = 0.0
    priced = 0
    unpriced = 0
    all_included = True
    for entry in results:
        if not isinstance(entry, dict):
            continue
        tokens = entry.get("tokens")
        usage = usage.plus_entry(tokens, entry.get("api_calls"))
        cost = entry.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            total_cost += float(cost)
            priced += 1
            if entry.get("cost_status") != "included":
                all_included = False
        else:
            unpriced += 1

    if priced and not unpriced:
        status = "included" if all_included else "estimated"
        amount: Optional[float] = round(total_cost, 6)
        complete = True
    elif priced:
        status = "partial"
        amount = round(total_cost, 6)
        complete = False
    else:
        status = COST_UNAVAILABLE
        amount = None
        complete = False
    return {
        "usage": usage.as_dict(),
        "total_cost_usd": amount,
        "cost_status": status,
        "cost_complete": complete,
        "priced_children": priced,
        "unpriced_children": unpriced,
    }
