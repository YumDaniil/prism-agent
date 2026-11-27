from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from prism_core.contracts import ValidationError
from prism_cli.research import run_research
from prism_core.research import (
    EvidenceSpan,
    ExtractedClaim,
    ExtractResponse,
    ResearchRequest,
    ResearchService,
    SearchResponse,
    SourceLedger,
    SourceRecord,
    VerificationStatus,
    verify_claims,
)

NOW = datetime(2026, 9, 23, tzinfo=timezone.utc)


def record(url: str, text: str, *, group: str, published_at=NOW) -> SourceRecord:
    source = SourceRecord.from_content(
        url=url,
        title=url,
        source_type="article",
        retrieved_at=NOW,
        content=text,
        evidence_spans=(EvidenceSpan("e1", text),),
        published_at=published_at,
        independent_group=group,
    )
    return source


def test_deep_requires_two_independent_groups_for_verified_claim():
    claim = "Prism launched on 2026-05-01."
    one = record("https://one.example/release", claim, group="publisher-one")
    two = record("https://two.example/report", "Prism launched on 2026-05-01 according to report.", group="publisher-two")

    result = verify_claims((claim,), SourceLedger((one, two)), mode="deep")

    assert result[0].status is VerificationStatus.VERIFIED
    assert result[0].independent_groups == ("publisher-one", "publisher-two")
    assert result[0].corroborated is True


def test_syndicated_identical_text_is_not_independent_corroboration():
    claim = "Prism launched on 2026-05-01."
    one = record("https://one.example/release", claim, group="publisher-one")
    mirror = record("https://mirror.example/copy", claim, group="publisher-two")

    result = verify_claims((claim,), SourceLedger((one, mirror)), mode="deep")

    assert result[0].status is VerificationStatus.UNCERTAIN
    assert result[0].corroborated is False
    assert "syndicated" in result[0].reason


def test_deep_single_group_is_uncertain_with_insufficient_evidence_reason():
    claim = "Prism launched on 2026-05-01."
    one = record("https://one.example/release", claim, group="publisher-one")

    result = verify_claims((claim,), SourceLedger((one,)), mode="deep")

    assert result[0].status is VerificationStatus.UNCERTAIN
    assert "independent" in result[0].reason


def test_freshness_cutoff_excludes_old_source_from_verified_support():
    claim = "Prism launched on 2026-05-01."
    old = record("https://old.example/release", claim, group="old", published_at=datetime(2025, 1, 1, tzinfo=timezone.utc))

    result = verify_claims(
        (claim,), SourceLedger((old,)), mode="deep",
        independent_group_threshold=1, freshness_cutoff=NOW,
    )

    assert result[0].status is VerificationStatus.UNCERTAIN
    assert "freshness" in result[0].reason


def test_undated_source_cannot_close_freshness_required_deep_claim():
    claim = "Prism launched on 2026-05-01."
    undated = record("https://undated.example/release", claim, group="undated", published_at=None)

    result = verify_claims(
        (claim,), SourceLedger((undated,)), mode="deep",
        independent_group_threshold=1, freshness_cutoff=NOW,
    )

    assert result[0].status is VerificationStatus.UNCERTAIN
    assert "undated" in result[0].reason


@pytest.mark.parametrize("threshold", [0, -1])
def test_nonpositive_independence_threshold_is_rejected(threshold):
    claim = "Prism launched on 2026-05-01."
    one = record("https://one.example/release", claim, group="publisher-one")

    with pytest.raises(ValidationError, match="positive integer"):
        verify_claims(
            (claim,), SourceLedger((one,)), mode="deep",
            independent_group_threshold=threshold,
        )


class GateSearch:
    def search(self, query, *, timeout_seconds, cancellation):
        return SearchResponse(("https://one.example/release", "https://two.example/report"))


class GateExtract:
    def extract(self, url, *, timeout_seconds, cancellation):
        group = "publisher-one" if "one.example" in url else "publisher-two"
        return ExtractResponse(
            url=url,
            title=url,
            source_type="article",
            content=("Prism launched on 2026-05-01. Official release details." if "one.example" in url else "Prism launched on 2026-05-01. According to report."),
            published_at=NOW,
            independent_group=group,
            extracted_claims=(ExtractedClaim("Prism launched on 2026-05-01.", "supports", "launch-date"),),
        )


def test_service_receipt_reports_gate_policy_groups_and_coverage():
    result = ResearchService(search=GateSearch(), extract=GateExtract(), now=lambda: NOW).run(
        ResearchRequest("When did Prism launch?", mode="deep", freshness_cutoff=NOW),
        session_id="receipt",
    )

    receipt = result.receipt()
    assert receipt["independent_groups"] == ["publisher-one", "publisher-two"]
    assert receipt["corroboration_threshold"] == 2
    assert receipt["evidence_coverage"]["corroborated"] == 1
    assert receipt["freshness"]["undated_source_ids"] == []


def test_cli_json_exposes_receipt_reasons(tmp_path):
    fixture = tmp_path / "fixture.json"
    fixture.write_text(json.dumps({
        "search": {"default": ["https://one.example/release"]},
        "extract": {"https://one.example/release": {
            "title": "Release", "source_type": "article",
            "content": "Prism launched on 2026-05-01. Official release details follow.",
            "published_at": "2026-09-23T00:00:00+00:00",
            "independent_group": "publisher-one",
            "claims": [{"claim": "Prism launched on 2026-05-01.", "relation": "supports", "claim_id": "launch-date"}],
        }},
    }), encoding="utf-8")

    payload = run_research(
        query="When did Prism launch?", depth="deep", fixture_path=str(fixture),
        live=False, timeout=1, retries=0, provider="openai-codex", model="gpt-5.6-luna",
    )

    assert "receipt" in payload
    assert payload["receipt"]["corroboration_threshold"] == 2
    assert payload["receipt"]["evidence_coverage"]["uncertain"] >= 1
    assert payload["receipt"]["unresolved_gaps"]
