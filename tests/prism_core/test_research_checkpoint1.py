from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import asdict

import pytest

from prism_core.contracts import Capability, ModeId, ResultStatus, ValidationError
from prism_core.research import (
    Citation,
    EvidenceSpan,
    ExtractedClaim,
    ExtractError,
    ExtractResponse,
    QueryPlan,
    ResearchRequest,
    ResearchResult,
    ResearchService,
    SearchError,
    SearchResponse,
    SourceLedger,
    SourceRecord,
)


class FixtureSearch:
    def search(self, query: str, *, timeout_seconds: float, cancellation) -> SearchResponse:
        return SearchResponse(("https://example.test/article",))


class FixtureExtract:
    def extract(self, url: str, *, timeout_seconds: float, cancellation) -> ExtractResponse:
        return ExtractResponse(
            url=url,
            title="Example article",
            source_type="article",
            content="The project launched in 2026. The page includes release context.",
            extracted_claims=(
                ExtractedClaim("The project launched in 2026.", "supports", "launch-date"),
            ),
        )


def test_research_request_and_result_are_normalized() -> None:
    request = ResearchRequest(user_input="  What happened?  ", mode="deep")
    assert request.user_input == "What happened?"
    assert request.mode == "deep"
    result = ResearchResult.success(
        request=request,
        answer="It launched.",
        verified_facts=("The project launched in 2026.",),
        citations=(),
    )
    assert result.status is ResultStatus.SUCCESS
    assert result.mode_id is ModeId.RESEARCH
    assert result.mode_version == "1.0.0"
    assert result.verified_facts == ()
    assert result.inferences == ()
    assert result.uncertainties == ("The project launched in 2026.",)
    assert result.claim_verifications[0].status.value == "uncertain"


def test_success_constructor_does_not_trust_unverified_facts() -> None:
    claim = "The project launched in 2026."
    result = ResearchResult.success(
        request=ResearchRequest("When did the project launch?"),
        answer="The project launched in 2026.",
        verified_facts=(claim,),
        citations=(),
        ledger=SourceLedger(),
    )

    assert result.status is ResultStatus.SUCCESS
    assert result.verified_facts == ()
    assert result.uncertainties == (claim,)
    assert len(result.claim_verifications) == 1
    assert result.claim_verifications[0].status.value == "uncertain"


def test_success_constructor_verifies_facts_from_independent_cited_sources() -> None:
    claim = "Prism launched in 2026."
    retrieved = datetime(2026, 9, 23, tzinfo=timezone.utc)
    first = SourceRecord.from_content(
        url="https://one.example/release", title="Release", source_type="official",
        retrieved_at=retrieved, content=claim,
        evidence_spans=(EvidenceSpan("e1", claim),), independent_group="publisher-one",
    )
    second_text = f"Independent report confirms: {claim}"
    second = SourceRecord.from_content(
        url="https://two.example/report", title="Report", source_type="article",
        retrieved_at=retrieved, content=second_text,
        evidence_spans=(EvidenceSpan("e1", second_text),), independent_group="publisher-two",
    )
    ledger = SourceLedger((first, second))

    result = ResearchResult.success(
        request=ResearchRequest("When did Prism launch?"),
        answer=claim,
        verified_facts=(claim,),
        citations=(Citation(first.source_id, "e1"), Citation(second.source_id, "e1")),
        ledger=ledger,
    )

    assert result.verified_facts == (claim,)
    assert result.claim_verifications[0].status.value == "verified"


def test_query_plan_has_mode_subtasks_and_multiple_queries() -> None:
    plan = QueryPlan.from_request(ResearchRequest("Prism history", mode="deep"))
    assert plan.mode == "deep"
    assert plan.subtasks
    assert all(task.queries for task in plan.subtasks)
    assert sum(len(task.queries) for task in plan.subtasks) >= 2


def test_source_ledger_records_canonical_source_and_evidence() -> None:
    retrieved = datetime(2026, 9, 23, tzinfo=timezone.utc)
    source = SourceRecord.from_content(
        url="https://example.test/article#tracking",
        title="Example article",
        source_type="article",
        retrieved_at=retrieved,
        content="The project launched in 2026.",
        evidence_spans=(EvidenceSpan("span-1", "The project launched in 2026."),),
    )
    ledger = SourceLedger((source,))
    assert source.canonical_url == "https://example.test/article"
    assert len(source.content_hash) == 64
    assert ledger.get(source.source_id) is source
    assert ledger.evidence(source.source_id, "span-1").text.startswith("The project")


def test_source_record_binding_keeps_legacy_shape_and_hides_unspanned_page_content() -> None:
    page_content = "Visible evidence. PRIVATE PAGE TAIL."
    source = SourceRecord.from_content(
        url="https://example.test/article",
        title="Example",
        source_type="article",
        retrieved_at=datetime.now(timezone.utc),
        content=page_content,
        evidence_spans=(EvidenceSpan("e1", "Visible evidence."),),
    )
    expected_fields = (
        "source_id", "canonical_url", "title", "source_type", "retrieved_at",
        "content_hash", "evidence_spans", "published_at", "availability", "stale",
        "independent_group", "rank_score", "duplicate_of",
    )

    assert tuple(source.__dict__) == expected_fields
    assert tuple(asdict(source)) == expected_fields
    assert "PRIVATE PAGE TAIL" not in repr(source)
    assert "PRIVATE PAGE TAIL" not in repr(asdict(source))
    result = ResearchResult.from_claims(
        request=ResearchRequest("What does the source report?"),
        answer="Source checked.", claims=("Visible evidence.",), ledger=SourceLedger((source,)),
    )
    assert "PRIVATE PAGE TAIL" not in repr(result.metadata)


def test_citation_must_reference_ledger_source_and_evidence() -> None:
    source = SourceRecord.from_content(
        url="https://example.test",
        title="Example",
        source_type="web",
        retrieved_at=datetime.now(timezone.utc),
        content="A fact.",
        evidence_spans=(EvidenceSpan("e1", "A fact."),),
    )
    ledger = SourceLedger((source,))
    citation = ledger.citation(source.source_id, "e1")
    assert citation.source_id == source.source_id
    with pytest.raises(ValidationError):
        ledger.citation("missing", "e1")
    with pytest.raises(ValidationError):
        ledger.citation(source.source_id, "missing")


def test_service_keeps_facts_inferences_and_uncertainties_separate() -> None:
    service = ResearchService(search=FixtureSearch(), extract=FixtureExtract())
    result = service.run(ResearchRequest("When did it launch?"), session_id="research-1")
    assert result.status is ResultStatus.SUCCESS
    assert result.verified_facts == ()
    assert result.inferences == ()
    assert result.uncertainties == ("The project launched in 2026.",)
    assert result.ledger.sources
    assert result.citations


@pytest.mark.parametrize("failure", [SearchError("down"), ExtractError("bad page")])
def test_provider_errors_do_not_become_fabricated_success(failure: Exception) -> None:
    class Failing:
        def search(self, query, *, timeout_seconds, cancellation):
            if isinstance(failure, SearchError):
                raise failure
            return SearchResponse(("https://example.test/article",))

        def extract(self, url, *, timeout_seconds, cancellation):
            raise failure

    result = ResearchService(search=Failing(), extract=Failing()).run(
        ResearchRequest("question"), session_id="research-error"
    )
    assert result.status is ResultStatus.FAILED
    assert not result.citations
    assert result.errors
    assert result.answer != ""


def test_timeout_and_cancellation_are_explicit_failures() -> None:
    class Timeout:
        def search(self, query, *, timeout_seconds, cancellation):
            raise TimeoutError("slow")

    class Cancelled:
        def search(self, query, *, timeout_seconds, cancellation):
            cancellation.set()
            return SearchResponse(())

    timed_out = ResearchService(search=Timeout(), extract=FixtureExtract()).run(
        ResearchRequest("question"), session_id="research-timeout"
    )
    cancelled = ResearchService(search=Cancelled(), extract=FixtureExtract()).run(
        ResearchRequest("question"), session_id="research-cancel"
    )
    assert timed_out.status is ResultStatus.FAILED
    assert "timeout" in timed_out.errors
    assert cancelled.status is ResultStatus.FAILED
    assert "cancelled" in cancelled.errors


def test_research_state_is_mode_local() -> None:
    class Session:
        def __init__(self):
            self.states = {}

        def save_mode_state(self, session_id, state):
            self.states[session_id] = state

    session = Session()
    result = ResearchService(
        search=FixtureSearch(), extract=FixtureExtract(), session=session
    ).run(ResearchRequest("question"), session_id="research-state")
    assert result.status is ResultStatus.SUCCESS
    assert session.states["research-state"]["mode"] == "research"
    assert session.states["research-state"]["namespace"] == "mode/research"
    assert "universal" not in repr(session.states)
    assert "coder" not in repr(session.states)


def test_research_uses_only_read_only_capabilities() -> None:
    request = ResearchRequest("question")
    assert request.requested_capabilities == frozenset(
        {Capability.WEB_SEARCH, Capability.WEB_EXTRACT}
    )
    assert Capability.MEMORY_WRITE not in request.requested_capabilities


def test_same_source_annotation_is_uncertain_and_not_whole_page_claim() -> None:
    claim = "The project launched in 2026."
    content = f"{claim} The page also contains unrelated context."

    class Search:
        def search(self, query, *, timeout_seconds, cancellation):
            return SearchResponse(("https://example.test/article",))

    class Extract:
        def extract(self, url, *, timeout_seconds, cancellation):
            return ExtractResponse(
                url, "Example", "article", content,
                extracted_claims=(ExtractedClaim(claim, "supports", "launch-date"),),
            )

    result = ResearchService(search=Search(), extract=Extract()).run(
        ResearchRequest("When did the project launch?"), session_id="same-source"
    )

    assert result.verified_facts == ()
    assert result.uncertainties == (claim,)
    assert tuple(item.claim for item in result.claim_verifications) == (claim,)
    assert len(result.citations) == 1
    assert result.citations[0].source_id == result.ledger.sources[0].source_id
