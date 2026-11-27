from datetime import datetime, timezone

import pytest

from prism_core.contracts import ValidationError
from prism_core.research import (
    Citation,
    Contradiction,
    EvidenceSpan,
    ExtractedClaim,
    ExtractResponse,
    SearchResponse,
    ResearchService,
    ResearchRequest,
    ResearchResult,
    SourceAvailability,
    SourceLedger,
    SourceRecord,
    VerificationStatus,
    render_citations,
    validate_citations,
)

NOW = datetime(2026, 9, 23, tzinfo=timezone.utc)


def record(url, text, *, published_at=NOW, source_type="official", span_id="e1"):
    return SourceRecord.from_content(
        url=url,
        title=url,
        source_type=source_type,
        retrieved_at=NOW,
        content=text,
        evidence_spans=(EvidenceSpan(span_id, text),),
        published_at=published_at,
    )


def test_inline_renderer_requires_ledger_evidence_and_marks_unsupported_claim():
    source = record("https://example.test/fact", "Prism launched in 2026.")
    ledger = SourceLedger((source,))
    citation = Citation(source.source_id, "e1")
    assert render_citations("Prism launched in 2026.", (citation,), ledger).endswith(
        f"[{source.source_id}:e1]"
    )
    with pytest.raises(ValidationError):
        validate_citations((Citation("fabricated", "e1"),), ledger)
    result = ResearchResult.from_claims(
        request=ResearchRequest("When did Prism launch?"),
        answer="Prism launched in 2026.",
        claims=("Prism launched in 2026.", "Prism has 10 users."),
        ledger=ledger,
    )
    assert result.verified_facts == ()
    assert "Prism launched in 2026." in result.uncertainties
    assert "Prism has 10 users." in result.uncertainties
    assert "needs-verification" in result.direct_answer


def test_wrong_evidence_span_is_rejected():
    source = record("https://example.test/fact", "A fact.")
    with pytest.raises(ValidationError):
        validate_citations((Citation(source.source_id, "not-e1"),), SourceLedger((source,)))


def test_contradiction_keeps_both_positions_and_weight_reason():
    first = record("https://official.test/release", "Prism launched in 2025.", source_type="official")
    correction = record("https://official.test/correction", "Correction: Prism launched in 2026.", source_type="government")
    result = ResearchResult.from_claims(
        request=ResearchRequest("When did Prism launch?", mode="deep"),
        answer="Prism launched in 2026.",
        claims=("Prism launched in 2026.",),
        ledger=SourceLedger((first, correction)),
        contradictions=(Contradiction("Prism launched in 2025.", "Prism launched in 2026.",
                                       (Citation(first.source_id, "e1"),), (Citation(correction.source_id, "e1"),),
                                       "correction is newer and government source"),),
    )
    assert result.contradictions[0].positions == ("Prism launched in 2025.", "Prism launched in 2026.")
    assert "government source" in result.contradictions[0].weight_reason
    assert result.claim_verifications[0].status is VerificationStatus.CONTRADICTED


def test_freshness_metadata_marks_stale_and_undated_sources():
    old = record("https://old.test", "Old fact.", published_at=datetime(2024, 1, 1, tzinfo=timezone.utc))
    undated = record("https://undated.test", "Undated fact.", published_at=None)
    result = ResearchResult.from_claims(
        request=ResearchRequest("facts", freshness_cutoff=NOW), answer="facts", claims=(),
        ledger=SourceLedger((old, undated)),
    )
    assert result.metadata["freshness"]["stale_source_ids"] == [old.source_id]
    assert result.metadata["freshness"]["undated_source_ids"] == [undated.source_id]


def test_receipt_order_and_state_are_deterministic_and_mode_local():
    sources = (record("https://z.test", "Z."), record("https://a.test", "A."))
    result = ResearchResult.from_claims(
        request=ResearchRequest("facts", mode="quick"), answer="facts", claims=(),
        ledger=SourceLedger(sources),
    )
    receipt = result.receipt()
    assert receipt["sources_consulted"] == sorted(receipt["sources_consulted"])
    assert receipt["mode"] == "quick"
    assert receipt["state_namespace"] == "mode/research"
    assert "secrets" not in repr(receipt).lower()
    assert result.receipt() == receipt


def test_service_receipt_keeps_two_explicit_positions_and_unresolved_state():
    class Search:
        def search(self, query, *, timeout_seconds, cancellation):
            return SearchResponse(("https://a.test", "https://b.test"))

    class Extract:
        def extract(self, url, *, timeout_seconds, cancellation):
            year = "2025" if "a.test" in url else "2026"
            relation = "supports" if "a.test" in url else "opposes"
            return ExtractResponse(
                url, url, "official", f"Prism launched in {year}. Source report details.",
                independent_group=url,
                extracted_claims=(ExtractedClaim(f"Prism launched in {year}.", relation, "launch-date"),),
            )

    result = ResearchService(search=Search(), extract=Extract()).run(
        ResearchRequest("when did Prism launch?"), session_id="contradiction"
    )
    assert len(result.contradictions) == 1
    contradiction = result.contradictions[0]
    assert contradiction.unresolved_conflict
    assert set(contradiction.positions) == {"Prism launched in 2025.", "Prism launched in 2026."}
    assert len(contradiction.claim_citations) == len(contradiction.opposing_citations) == 1
    assert result.receipt()["contradictions"][0]["unresolved_conflict"] is True
    assert len(result.claim_verifications) == 2
    assert all(item.status is VerificationStatus.CONTRADICTED for item in result.claim_verifications)
    assert all(item.contradictory_citations for item in result.claim_verifications)


def test_service_does_not_materialize_a_claim_as_a_span_when_absent_from_content():
    class Search:
        def search(self, query, *, timeout_seconds, cancellation):
            return SearchResponse(("https://source.test/release",))

    class Extract:
        def extract(self, url, *, timeout_seconds, cancellation):
            return ExtractResponse(
                url,
                "Release",
                "official",
                "Prism launched in 2026.",
                extracted_claims=(
                    ExtractedClaim(
                        "Prism launched in 2099.", "supports", "launch-date", "false-span"
                    ),
                ),
            )

    result = ResearchService(search=Search(), extract=Extract(), now=lambda: NOW).run(
        ResearchRequest("When did Prism launch?"), session_id="false-span"
    )

    assert result.status.value == "success"
    assert result.ledger.sources[0].evidence_spans == ()
    assert any("claim evidence span was not found" in item for item in result.metadata["sources_rejected"])
    assert all("2099" not in item.claim for item in result.claim_verifications)


def test_service_evidence_contains_only_claim_spans_not_whole_pages():
    claim = "Prism launched on 2026-05-01."
    page = f"{claim} The page also contains unrelated private context."
    whole_page = "Entire page offered as one claim; this must not become evidence."

    class Search:
        def search(self, query, *, timeout_seconds, cancellation):
            return SearchResponse(("https://source.test/release", "https://source.test/full-page"))

    class Extract:
        def extract(self, url, *, timeout_seconds, cancellation):
            if url.endswith("full-page"):
                return ExtractResponse(
                    url, "Full page", "article", whole_page,
                    extracted_claims=(ExtractedClaim(whole_page, "supports", "whole-page", "whole-page-span"),),
                )
            return ExtractResponse(
                url, "Release", "official", page,
                extracted_claims=(ExtractedClaim(claim, "supports", "launch-date", "claim-span"),),
            )

    result = ResearchService(search=Search(), extract=Extract(), now=lambda: NOW).run(
        ResearchRequest("When did Prism launch?"), session_id="bounded-evidence"
    )

    assert result.evidence == (EvidenceSpan("claim-span", claim),)
    assert page not in {span.text for span in result.evidence}
    assert whole_page not in {span.text for span in result.evidence}
    assert whole_page not in result.verified_facts


def test_legacy_source_spans_cannot_be_cited_or_exposed_as_evidence():
    claim = "Legacy source claims Prism launched in 2026."
    source = SourceRecord(
        "legacy-source", "https://legacy.test/release", "Legacy", "article", NOW,
        "0" * 64, (EvidenceSpan("legacy-span", claim),), None,
        SourceAvailability.ACCESSIBLE, False, "legacy-publisher", 0.0, None,
    )
    ledger = SourceLedger((source,))

    result = ResearchResult.from_claims(
        request=ResearchRequest("When did Prism launch?"),
        answer="Legacy source checked.", claims=(claim,), ledger=ledger,
    )

    assert result.evidence == ()
    assert result.source_list[0].evidence_spans == ()
    assert result.verified_facts == ()
    assert result.citations == ()
    with pytest.raises(ValidationError, match="integrity binding"):
        ledger.citation(source.source_id, "legacy-span")


def test_opposes_only_annotation_is_preserved_without_becoming_support():
    claim = "Prism launched in 2025."

    class Search:
        def search(self, query, *, timeout_seconds, cancellation):
            return SearchResponse(("https://opposition.test/report",))

    class Extract:
        def extract(self, url, *, timeout_seconds, cancellation):
            return ExtractResponse(
                url, "Opposing report", "article", f"{claim} Correction details follow.",
                extracted_claims=(ExtractedClaim(claim, "opposes", "launch-date"),),
            )

    result = ResearchService(search=Search(), extract=Extract(), now=lambda: NOW).run(
        ResearchRequest("When did Prism launch?"), session_id="opposes-only"
    )

    citation = Citation(result.ledger.sources[0].source_id, "content-1")
    assert result.verified_facts == ()
    assert len(result.contradictions) == 1
    assert result.contradictions[0].positions == ("", claim)
    assert result.contradictions[0].claim_citations == ()
    assert result.contradictions[0].opposing_citations == (citation,)
    assert result.contradictions[0].unresolved_conflict is True
    assert result.claim_verifications[0].supporting_citations == ()
    assert result.claim_verifications[0].contradictory_citations == (citation,)
    assert result.claim_verifications[0].status is VerificationStatus.CONTRADICTED
    assert result.citations == (citation,)


@pytest.mark.parametrize(
    "query",
    ("What is the latest Prism version?", "What is the current Prism version?"),
)
def test_latest_or_current_query_requires_explicit_freshness_cutoff(query: str):
    calls = []

    class Search:
        def search(self, query, *, timeout_seconds, cancellation):
            calls.append(query)
            return SearchResponse(())

    class Extract:
        def extract(self, url, *, timeout_seconds, cancellation):
            raise AssertionError("freshness gating must stop before extraction")

    result = ResearchService(search=Search(), extract=Extract()).run(
        ResearchRequest(query), session_id="cutoff-required"
    )

    assert calls == []
    assert result.status.value == "success"
    assert result.verified_facts == ()
    assert result.uncertainties
    assert "freshness_cutoff" in result.answer
    assert result.metadata["freshness_requirement"] == "explicit_cutoff_required"
    assert result.metadata["freshness"]["cutoff"] is None
    assert "days" not in result.answer.lower()
