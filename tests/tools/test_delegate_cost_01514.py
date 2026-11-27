"""0.1.5.14 — per-subagent usage and cost accounting.

Covers the two defects from the release note: a child with real tokens must
report its full usage and a cost priced at its model rate; an unknown tariff
must be ``cost_usd=None`` + ``cost_status="unavailable"``, never ``0.0``.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from tools.delegate_cost import (
    COST_UNAVAILABLE,
    DelegationUsage,
    aggregate_child_results,
    resolve_delegation_cost,
    usage_from_child,
)


class FakeChild:
    """Minimal child surface read by tools.delegate_cost."""

    def __init__(self, **kw):
        self.model = kw.get("model", "deepseek/deepseek-v4.1-flash")
        self.provider = kw.get("provider", "commandcode")
        self.base_url = kw.get("base_url", "https://api.commandcode.ai/provider/v1")
        self.api_key = kw.get("api_key", "")
        self.session_input_tokens = kw.get("input", 0)
        self.session_output_tokens = kw.get("output", 0)
        self.session_cache_read_tokens = kw.get("cache_read", 0)
        self.session_cache_write_tokens = kw.get("cache_write", 0)
        self.session_reasoning_tokens = kw.get("reasoning", 0)
        self.session_prompt_tokens = kw.get("prompt", 0)
        self.session_completion_tokens = kw.get("completion", 0)
        self.session_api_calls = kw.get("api_calls", 1)
        self.session_estimated_cost_usd = kw.get("cost", 0.0)
        self.session_cost_status = kw.get("cost_status", "unknown")


def test_usage_captures_input_output_and_cache_buckets():
    child = FakeChild(input=1000, output=200, cache_read=3000, cache_write=500, reasoning=50, api_calls=3)
    usage = usage_from_child(child, api_calls=3)
    assert usage.as_dict() == {
        "input": 1000,
        "output": 200,
        "cache_read": 3000,
        "cache_write": 500,
        "reasoning": 50,
        "prompt": 4500,
        "total": 4700,
    }
    assert usage.prompt_tokens == 4500
    assert usage.total_tokens == 4700


def test_usage_falls_back_to_legacy_prompt_completion_counters():
    child = FakeChild(prompt=1200, completion=80, cache_read=200, cache_write=0)
    usage = usage_from_child(child, api_calls=2)
    assert usage.input_tokens == 1000  # 1200 prompt - 200 cache read
    assert usage.output_tokens == 80
    assert usage.total_tokens == 1280


def test_known_tariff_prices_all_buckets_at_the_model_rate():
    child = FakeChild(input=1_000_000, output=1_000_000, cache_read=1_000_000)
    usage = usage_from_child(child, api_calls=1)
    cost = resolve_delegation_cost(child, usage)
    # $0.15 input + $0.60 output + $0.003 cache read
    assert cost.amount_usd == pytest.approx(0.753)
    assert cost.status == "estimated"
    assert cost.source == "official_docs_snapshot"
    assert cost.pricing_version == "commandcode-pricing-2026-11"


def test_unknown_tariff_is_null_and_unavailable():
    child = FakeChild(model="mystery-model-xyz", provider="mystery", input=25_000, output=400)
    usage = usage_from_child(child, api_calls=2)
    cost = resolve_delegation_cost(child, usage)
    assert cost.amount_usd is None
    assert cost.status == COST_UNAVAILABLE
    assert "no pricing entry" in cost.note


def test_zero_api_calls_is_an_exact_zero():
    child = FakeChild(input=0, output=0, api_calls=0)
    cost = resolve_delegation_cost(child, usage_from_child(child, api_calls=0))
    assert cost.amount_usd == 0.0
    assert cost.status == "estimated"


def test_subscription_included_route_is_zero_included():
    child = FakeChild(model="gpt-5.6-sol", provider="openai-codex", base_url="", input=1000, output=100)
    cost = resolve_delegation_cost(child, usage_from_child(child, api_calls=1))
    assert cost.amount_usd == 0.0
    assert cost.status == "included"


def test_provider_reported_cost_wins():
    child = FakeChild(
        model="mystery-model-xyz", provider="mystery", input=5000, output=500,
        cost=0.42, cost_status="actual",
    )
    cost = resolve_delegation_cost(child, usage_from_child(child, api_calls=1))
    assert cost.amount_usd == 0.42
    assert cost.status == "actual"


def test_positive_child_estimate_is_a_fallback_when_snapshot_misses():
    child = FakeChild(
        model="mystery-model-xyz", provider="mystery", input=5000, output=500,
        cost=0.17, cost_status="estimated",
    )
    cost = resolve_delegation_cost(child, usage_from_child(child, api_calls=1))
    assert cost.amount_usd == 0.17
    assert cost.status == "estimated"


def test_aggregate_two_children_sums_usage_and_cost():
    results = [
        {
            "task_index": 0, "api_calls": 2,
            "tokens": {"input": 1000, "output": 100, "cache_read": 500, "cache_write": 50, "reasoning": 5, "total": 1650},
            "cost_usd": 0.012, "cost_status": "estimated",
        },
        {
            "task_index": 1, "api_calls": 3,
            "tokens": {"input": 2000, "output": 200, "cache_read": 700, "cache_write": 25, "reasoning": 7, "total": 2925},
            "cost_usd": 0.021, "cost_status": "estimated",
        },
    ]
    summary = aggregate_child_results(results)
    assert summary["usage"] == {
        "input": 3000, "output": 300, "cache_read": 1200, "cache_write": 75,
        "reasoning": 12, "prompt": 4275, "total": 4575,
    }
    assert summary["total_cost_usd"] == pytest.approx(0.033)
    assert summary["cost_status"] == "estimated"
    assert summary["cost_complete"] is True
    assert summary["priced_children"] == 2
    assert summary["unpriced_children"] == 0


def test_aggregate_partial_batch_is_a_lower_bound_not_a_fake_total():
    results = [
        {"task_index": 0, "api_calls": 1, "tokens": {"input": 100, "output": 10},
         "cost_usd": 0.005, "cost_status": "estimated"},
        {"task_index": 1, "api_calls": 1, "tokens": {"input": 200, "output": 20},
         "cost_usd": None, "cost_status": "unavailable"},
    ]
    summary = aggregate_child_results(results)
    assert summary["total_cost_usd"] == pytest.approx(0.005)
    assert summary["cost_status"] == "partial"
    assert summary["cost_complete"] is False
    assert summary["priced_children"] == 1
    assert summary["unpriced_children"] == 1


def test_aggregate_with_no_priced_child_is_unavailable():
    summary = aggregate_child_results([
        {"tokens": {"input": 100, "output": 10}, "cost_usd": None, "cost_status": "unavailable"},
    ])
    assert summary["total_cost_usd"] is None
    assert summary["cost_status"] == "unavailable"
    assert summary["cost_complete"] is False


# ── the delegate result entry uses this contract ─────────────────────────────

def _result_entry(child):
    from tools.delegate_tool_child_run import _SchemaOutcome, _build_result_entry

    result = {
        "final_response": "done",
        "completed": True,
        "interrupted": False,
        "api_calls": child.session_api_calls,
        "messages": [],
    }
    return _build_result_entry(child, result, 0, 1.0, _SchemaOutcome(None, None, [], 0))


def test_result_entry_reports_known_cost_and_full_tokens():
    child = FakeChild(input=1_000_000, output=1_000_000, reasoning=123, api_calls=2)
    entry = _result_entry(child)
    assert entry["tokens"] == {
        "input": 1_000_000,
        "output": 1_000_000,
        "cache_read": 0,
        "cache_write": 0,
        "reasoning": 123,
        "prompt": 1_000_000,
        "total": 2_000_000,
    }
    assert entry["cost_usd"] == pytest.approx(0.75)
    assert entry["cost_status"] == "estimated"
    assert entry["cost_source"] == "official_docs_snapshot"
    assert entry["pricing_version"] == "commandcode-pricing-2026-11"
    assert entry["_child_cost_usd"] == pytest.approx(0.75)


def test_result_entry_reports_null_for_an_unknown_tariff():
    child = FakeChild(model="mystery-model-xyz", provider="mystery", input=25_000, output=500, api_calls=1)
    entry = _result_entry(child)
    assert entry["tokens"]["input"] == 25_000
    assert entry["cost_usd"] is None
    assert entry["cost_status"] == "unavailable"
    assert "_child_cost_usd" in entry and entry["_child_cost_usd"] is None
    assert "cost_note" in entry


# ── integration: the real parallel-batch path ────────────────────────────────

def _parallel_batch(entries=None):
    """Two children run through _execute_and_aggregate's thread-pool path."""
    from tools.delegate_tool_dispatch import _execute_and_aggregate

    parent = SimpleNamespace(
        session_id="parent-01514",
        _current_turn_id="turn-1",
        _memory_manager=None,
        session_estimated_cost_usd=0.0,
        session_cost_source="none",
        session_cost_status="unknown",
        _subagent_finalization_lock=threading.RLock(),
        context_compressor=None,
    )

    if entries is None:
        entries = {
            0: {
                "task_index": 0, "status": "completed", "summary": "A", "api_calls": 2, "duration_seconds": 0.1,
                "tokens": {"input": 1000, "output": 100, "cache_read": 500, "cache_write": 50, "reasoning": 5, "total": 1650},
                "cost_usd": 0.012, "cost_status": "estimated", "_child_role": "leaf", "_child_cost_usd": 0.012,
            },
            1: {
                "task_index": 1, "status": "completed", "summary": "B", "api_calls": 3, "duration_seconds": 0.1,
                "tokens": {"input": 2000, "output": 200, "cache_read": 700, "cache_write": 25, "reasoning": 7, "total": 2925},
                "cost_usd": 0.021, "cost_status": "estimated", "_child_role": "leaf", "_child_cost_usd": 0.021,
            },
        }

    def run_child(i, task, child):
        return dict(entries[i])

    batch = SimpleNamespace(
        task_list=[{"goal": "A"}, {"goal": "B"}],
        children=[(0, {"goal": "A"}, object()), (1, {"goal": "B"}, object())],
        parent_agent=parent,
        max_children=2,
        live_deleg_id=None,
        live_writers=[None, None],
        live_paths=[],
        overall_start=0.0,
        group=None,
        unit_id=None,
        run_child=run_child,
    )
    return _execute_and_aggregate(batch, honor_parent_interrupt=False), parent


def test_two_parallel_subagents_aggregate_usage_and_cost():
    combined, parent = _parallel_batch()
    assert combined["usage"] == {
        "input": 3000, "output": 300, "cache_read": 1200, "cache_write": 75,
        "reasoning": 12, "prompt": 4275, "total": 4575,
    }
    assert combined["total_cost_usd"] == pytest.approx(0.033)
    assert combined["cost_status"] == "estimated"
    assert combined["cost_complete"] is True
    # Parent session rollup still receives both children's spend.
    assert parent.session_estimated_cost_usd == pytest.approx(0.033)
    assert parent.session_cost_source == "subagent"
    assert parent.session_cost_status == "estimated"
    # Internal fields are stripped from the model-visible entries.
    for entry in combined["results"]:
        assert "_child_cost_usd" not in entry
        assert "_child_role" not in entry


def test_two_parallel_subagents_keep_an_unknown_child_honest():
    combined, parent = _parallel_batch({
        0: {
            "task_index": 0, "status": "completed", "summary": "A", "api_calls": 2, "duration_seconds": 0.1,
            "tokens": {"input": 1000, "output": 100, "total": 1100},
            "cost_usd": 0.012, "cost_status": "estimated", "_child_role": "leaf", "_child_cost_usd": 0.012,
        },
        1: {
            "task_index": 1, "status": "completed", "summary": "B", "api_calls": 3, "duration_seconds": 0.1,
            "tokens": {"input": 2000, "output": 200, "total": 2200},
            "cost_usd": None, "cost_status": "unavailable", "_child_role": "leaf", "_child_cost_usd": None,
        },
    })
    assert combined["total_cost_usd"] == pytest.approx(0.012)
    assert combined["cost_status"] == "partial"
    assert combined["cost_complete"] is False
    assert combined["unpriced_children"] == 1
    by_index = {entry["task_index"]: entry for entry in combined["results"]}
    assert by_index[1]["cost_usd"] is None
    assert by_index[1]["cost_status"] == "unavailable"
    # Only known spend reaches the parent; the unknown child is not a fake zero.
    assert parent.session_estimated_cost_usd == pytest.approx(0.012)
