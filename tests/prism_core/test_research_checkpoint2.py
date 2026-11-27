from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from prism_core.contracts import ValidationError
from prism_core.research import (
    ClaimVerification,
    Citation,
    Contradiction,
    DiscoveryCandidate,
    EvidenceSpan,
    ExtractedClaim,
    ExtractResponse,
    QueryPlan,
    QueryVariantKind,
    ResearchRequest,
    ResearchService,
    SearchResponse,
    SourceAvailability,
    SourceLedger,
    SourceRecord,
    VerificationStatus,
    deduplicate_sources,
    expand_queries,
    rank_sources,
    verify_claims,
    analyze_question,
)

NOW = datetime(2026, 9, 23, tzinfo=timezone.utc)


def source(url: str, text: str, *, source_type: str = "article", published_at=None, availability=SourceAvailability.ACCESSIBLE):
    return SourceRecord.from_content(
        url=url,
        title=url.rsplit("/", 1)[-1],
        source_type=source_type,
        retrieved_at=NOW,
        content=text,
        evidence_spans=(EvidenceSpan("e1", text),),
    ).__class__(
        **{
            **SourceRecord.from_content(
                url=url, title=url.rsplit("/", 1)[-1], source_type=source_type,
                retrieved_at=NOW, content=text, evidence_spans=(EvidenceSpan("e1", text),)
            ).__dict__,
            "published_at": published_at,
            "availability": availability,
            "stale": bool(published_at and NOW - published_at > timedelta(days=365)),
        }
    )


def test_question_decomposition_and_query_diversity():
    analysis = analyze_question("When did Prism 2.1 launch in 2026?")
    assert analysis.question_type == "when"
    assert "Prism" in analysis.entities
    assert analysis.temporal_scope == "2026"
    assert analysis.version == "2.1"
    variants = expand_queries(analysis)
    assert {item.kind for item in variants} == {
        QueryVariantKind.EXACT, QueryVariantKind.BROAD,
        QueryVariantKind.CONTRARIAN, QueryVariantKind.PRIMARY_SOURCE,
    }
    assert len({item.query for item in variants}) == 4


def test_query_plan_keeps_expansion_in_deep_mode():
    plan = QueryPlan.from_request(ResearchRequest("Prism launch", mode="deep"))
    assert len(plan.subtasks) == 2
    assert len(plan.subtasks[0].queries) == 4


def test_ranking_prefers_primary_fresh_accessible_content():
    primary = source("https://official.test/release", "Prism launch happened in 2026.", source_type="official")
    old = source("https://blog.test/post", "Prism launch happened in 2020.", published_at=NOW - timedelta(days=900))
    blocked = source("https://blocked.test/post", "Prism launch happened in 2026.", availability=SourceAvailability.BLOCKED)
    ranked = rank_sources((old, blocked, primary), question="Prism launch 2026", now=NOW)
    assert ranked[0].canonical_url == primary.canonical_url
    assert ranked[-1].availability is SourceAvailability.BLOCKED
    assert ranked[1].stale is True


def test_dedup_collapses_tracking_url_and_syndicated_content():
    first = source("https://one.test/a?utm_source=x", "The same press release text.", source_type="official")
    mirror = source("https://two.test/copy", "The same press release text.")
    assert len(deduplicate_sources((first, mirror))) == 1


def test_evidence_matching_has_coverage_gate_and_rejects_fabricated_citation():
    record = source("https://official.test/release", "Prism launched on 2026-05-01.", source_type="official")
    ledger = SourceLedger((record,))
    verified = verify_claims(("Prism launched on 2026-05-01.", "Prism has 100 users."), ledger)
    assert verified[0].status is VerificationStatus.UNCERTAIN
    assert verified[1].status is VerificationStatus.UNCERTAIN
    assert verified[0].supporting_citations == (Citation(record.source_id, "e1"),)
    with pytest.raises(ValidationError):
        ledger.citation("fabricated-source", "e1")


def test_quick_claim_requires_distinct_source_corroboration():
    claim = "Prism launched in 2026."
    first = source("https://one.test/release", claim)
    second = source("https://two.test/report", f"Independent report confirms {claim}")

    result = verify_claims((claim,), SourceLedger((first, second)), mode="quick")[0]

    assert result.status is VerificationStatus.VERIFIED
    assert result.independent_groups == ("one.test", "two.test")
    assert result.supporting_citations == (Citation(first.source_id, "e1"), Citation(second.source_id, "e1"))


def test_legacy_source_record_spans_cannot_verify_without_content_binding():
    claim = "Prism launched in 2026."

    def legacy_record(source_id: str, url: str, group: str) -> SourceRecord:
        return SourceRecord(
            source_id, url, "Legacy", "article", NOW, "0" * 64,
            (EvidenceSpan("e1", claim),), None, SourceAvailability.ACCESSIBLE,
            False, group, 0.0, None,
        )

    first = legacy_record("legacy-one", "https://one.test/release", "publisher-one")
    second = legacy_record("legacy-two", "https://two.test/report", "publisher-two")

    result = verify_claims((claim,), SourceLedger((first, second)), mode="quick")[0]

    assert result.status is VerificationStatus.UNCERTAIN
    assert result.supporting_citations == ()
    assert "integrity" in result.reason


def test_explicit_opposing_positions_are_materialized_as_contradicted_claims():
    first_claim = "Prism launched in 2025."
    opposing_claim = "Prism launched in 2026."
    first = source("https://first.test/release", first_claim)
    second = source("https://second.test/correction", opposing_claim)
    ledger = SourceLedger((first, second))
    contradiction = Contradiction(
        first_claim,
        opposing_claim,
        (Citation(first.source_id, "e1"),),
        (Citation(second.source_id, "e1"),),
        weight_reason="explicit opposing positions",
    )

    results = verify_claims(
        (first_claim, opposing_claim), ledger, contradictions=(contradiction,)
    )

    assert tuple(item.status for item in results) == (
        VerificationStatus.CONTRADICTED,
        VerificationStatus.CONTRADICTED,
    )
    assert results[0].contradictory_citations == (Citation(second.source_id, "e1"),)
    assert results[1].contradictory_citations == (Citation(first.source_id, "e1"),)


def test_near_match_with_a_conflicting_number_is_not_verified():
    claim = "Prism launched in 2026 with 2.1 million users."
    record = source(
        "https://official.test/metrics",
        "Prism launched in 2026 with 2.0 million users.",
    )

    result = verify_claims((claim,), SourceLedger((record,)))[0]

    assert result.status is VerificationStatus.UNCERTAIN
    assert result.supporting_citations == ()


def test_source_record_rejects_evidence_span_absent_from_extracted_content():
    with pytest.raises(ValidationError, match="evidence span.*extracted source content"):
        SourceRecord.from_content(
            url="https://official.test/release",
            title="Release",
            source_type="official",
            retrieved_at=NOW,
            content="Prism launched in 2026.",
            evidence_spans=(EvidenceSpan("fabricated", "Prism launched in 2099."),),
        )


def test_deep_verification_requires_independent_groups_but_quick_allows_one():
    first = source("https://one.test/release", "Prism launched in 2026.")
    ledger = SourceLedger((first,))

    quick = verify_claims(("Prism launched in 2026.",), ledger, mode="quick")[0]
    deep = verify_claims(("Prism launched in 2026.",), ledger, mode="deep")[0]

    assert quick.status is VerificationStatus.UNCERTAIN
    assert quick.supporting_citations == (Citation(first.source_id, "e1"),)
    assert deep.status is VerificationStatus.UNCERTAIN
    assert deep.corroborated is False
    assert deep.reason == "insufficient independent corroboration: 1/2 groups"


def test_deep_verification_counts_two_groups_and_not_syndicated_copies():
    first = source("https://one.test/release", "Prism launched in 2026.")
    second = source("https://two.test/report", "Independent report confirms Prism launched in 2026.")
    syndicated = source("https://mirror.test/copy", "Prism launched in 2026.")

    result = verify_claims(
        ("Prism launched in 2026.",),
        SourceLedger((first, second, syndicated)),
        mode="deep",
    )[0]

    assert result.status is VerificationStatus.VERIFIED
    assert result.corroborated is True
    assert result.independent_groups == ("one.test", "two.test")
    assert len(result.supporting_citations) == 2


def test_unstructured_negation_does_not_create_contradiction():
    record = source("https://secondary.test/correction", "The earlier claim is false: Prism launched in 2025.")
    result = verify_claims(("Prism launched in 2025.",), SourceLedger((record,)))
    assert result[0].status is VerificationStatus.UNCERTAIN
    assert not result[0].contradictory_citations


def test_explicit_claim_annotations_are_provider_neutral_and_have_evidence():
    assert ExtractedClaim("Prism launched in 2025.", "supports", "launch-date", "e1", .9).relation == "supports"
    with pytest.raises(ValidationError):
        ExtractedClaim("Prism launched in 2025.", "opposes", "", "e1", .9)


class CorpusSearch:
    def search(self, query, *, timeout_seconds, cancellation):
        return SearchResponse((), candidates=(
            DiscoveryCandidate(
                "https://official.test/release", "Release",
                "Snippet-only claim: Prism has 100 users.",
            ),
            DiscoveryCandidate(
                "https://blocked.test/login", "Login wall",
                "Snippet-only claim: Prism launched in 2099.",
            ),
        ))


class CorpusExtract:
    def extract(self, url, *, timeout_seconds, cancellation):
        if "blocked" in url:
            return ExtractResponse(url, "Login wall", "article", "", availability=SourceAvailability.BLOCKED, unavailable_reason="login_wall")
        claim = "Prism launched on 2026-05-01."
        page = f"{claim} Background context from the extracted page."
        return ExtractResponse(
            url, "Release", "official", page,
            extracted_claims=(ExtractedClaim(claim, "supports", "launch-date", "release-span"),),
        )


def test_service_never_promotes_blocked_or_snippet_only_candidates():
    result = ResearchService(search=CorpusSearch(), extract=CorpusExtract()).run(
        ResearchRequest("When did Prism launch?"), session_id="fixture-corpus"
    )
    assert result.ledger.sources
    assert all(item.availability is SourceAvailability.ACCESSIBLE for item in result.ledger.sources)
    assert "https://blocked.test/login" not in {item.canonical_url for item in result.ledger.sources}
    candidate_snippets = (
        "Snippet-only claim: Prism has 100 users.",
        "Snippet-only claim: Prism launched in 2099.",
    )
    assert result.evidence
    assert all(snippet not in span.text for snippet in candidate_snippets for span in result.evidence)
    assert all("100 users" not in fact and "2099" not in fact for fact in result.verified_facts)


def test_service_rejects_stale_and_undated_sources_when_cutoff_is_requested():
    class Search:
        def search(self, query, *, timeout_seconds, cancellation):
            return SearchResponse(("https://old.test", "https://undated.test"))

    class Extract:
        def extract(self, url, *, timeout_seconds, cancellation):
            published = None if "undated" in url else NOW - timedelta(days=1)
            return ExtractResponse(url, url, "article", "Prism fact.", published_at=published)

    result = ResearchService(search=Search(), extract=Extract()).run(
        ResearchRequest("facts", freshness_cutoff=NOW), session_id="freshness"
    )

    assert result.status.value == "failed"
    assert result.errors == ("no_sources",)


def test_sensitive_query_is_not_sent_without_explicit_consent():
    result = ResearchService(search=CorpusSearch(), extract=CorpusExtract()).run(
        ResearchRequest("Find owner@example.com launch details"), session_id="private"
    )
    assert result.status.value == "failed"
    assert result.errors == ("sensitive_query_requires_explicit_consent",)
