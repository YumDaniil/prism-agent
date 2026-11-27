"""Provider-neutral Research contracts and a deterministic core service."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Callable, Literal, Protocol
from urllib.parse import parse_qsl, urlencode, urldefrag, urlsplit, urlunsplit

from .contracts import Capability, ModeId, ResultStatus, ValidationError


class ResearchMode(StrEnum):
    QUICK = "quick"
    DEEP = "deep"


class QueryVariantKind(StrEnum):
    EXACT = "exact"
    BROAD = "broad"
    CONTRARIAN = "contrarian"
    PRIMARY_SOURCE = "primary_source"


class SourceAvailability(StrEnum):
    ACCESSIBLE = "accessible"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    CONTRADICTED = "contradicted"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class QuestionAnalysis:
    question_type: str
    entities: tuple[str, ...]
    temporal_scope: str | None
    version: str | None
    atomic_subtasks: tuple[str, ...]


@dataclass(frozen=True)
class QueryVariant:
    kind: QueryVariantKind
    query: str


def analyze_question(question: str) -> QuestionAnalysis:
    """Make a deterministic decomposition without sending data anywhere."""
    normalized = " ".join(question.split())
    lowered = normalized.lower()
    question_type = "comparison" if any(x in lowered for x in ("compare", "versus", " vs ")) else (
        "when" if lowered.startswith(("when ", "what date", "which year")) else
        "why" if lowered.startswith("why ") else "factual"
    )
    entities = tuple(dict.fromkeys(re.findall(r"\b[A-Z][\w.-]*(?:\s+[A-Z][\w.-]*)*", normalized)))
    temporal = next(iter(re.findall(r"\b(?:19|20)\d{2}(?:[-/]\d{1,2})?\b|\b(?:today|yesterday|current|latest)\b", normalized, re.I)), None)
    version = next(iter(re.findall(r"\b(?:v(?:ersion)?\s*)?\d+(?:\.\d+)+(?:[-+][\w.-]+)?\b", normalized, re.I)), None)
    return QuestionAnalysis(question_type, entities, temporal, version, (normalized,))


def expand_queries(analysis: QuestionAnalysis) -> tuple[QueryVariant, ...]:
    question = analysis.atomic_subtasks[0]
    return tuple(QueryVariant(kind, query) for kind, query in (
        (QueryVariantKind.EXACT, question),
        (QueryVariantKind.BROAD, f"{question} background context"),
        (QueryVariantKind.CONTRARIAN, f"{question} criticism correction disputed"),
        (QueryVariantKind.PRIMARY_SOURCE, f"{question} official report original source"),
    ))


class ResearchErrorKind(StrEnum):
    SEARCH = "search_error"
    EXTRACT = "extract_error"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class SearchError(RuntimeError):
    """A search adapter could not complete its request."""


class ExtractError(RuntimeError):
    """An extraction adapter could not produce source content."""


class ResearchCancelled(RuntimeError):
    """Raised internally so cancellation can never be retried as a provider error."""


@dataclass(frozen=True)
class ResearchRequest:
    user_input: str
    mode: ResearchMode | str = ResearchMode.QUICK
    requested_capabilities: frozenset[Capability] = field(
        default_factory=lambda: frozenset({Capability.WEB_SEARCH, Capability.WEB_EXTRACT})
    )
    allow_sensitive_search: bool = False
    freshness_cutoff: datetime | None = None

    def __post_init__(self) -> None:
        normalized = " ".join(self.user_input.split())
        if not normalized:
            raise ValidationError("research request user_input must be non-empty")
        object.__setattr__(self, "user_input", normalized)
        object.__setattr__(self, "mode", ResearchMode(self.mode))
        if self.freshness_cutoff is not None and self.freshness_cutoff.tzinfo is None:
            raise ValidationError("freshness_cutoff must be timezone-aware")
        capabilities = frozenset(Capability(item) for item in self.requested_capabilities)
        if not capabilities.issubset({Capability.WEB_SEARCH, Capability.WEB_EXTRACT}):
            raise ValidationError("research requests may only request read-only web capabilities")
        object.__setattr__(self, "requested_capabilities", capabilities)


@dataclass(frozen=True)
class QuerySubtask:
    name: str
    queries: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.queries:
            raise ValidationError("query subtask needs a name and at least one query")
        object.__setattr__(self, "queries", tuple(" ".join(q.split()) for q in self.queries))


@dataclass(frozen=True)
class QueryPlan:
    mode: ResearchMode
    subtasks: tuple[QuerySubtask, ...]
    analysis: QuestionAnalysis | None = None

    @classmethod
    def from_request(cls, request: ResearchRequest) -> "QueryPlan":
        question = request.user_input
        analysis = analyze_question(question)
        variants = expand_queries(analysis)
        subtasks = (
            QuerySubtask("primary", tuple(variant.query for variant in variants)),
        )
        if request.mode is ResearchMode.DEEP:
            subtasks += (
                QuerySubtask("context", (f"{question} background", f"{question} timeline")),
            )
        return cls(ResearchMode(request.mode), subtasks, analysis)


@dataclass(frozen=True)
class EvidenceSpan:
    span_id: str
    text: str

    def __post_init__(self) -> None:
        if not self.span_id.strip() or not self.text.strip():
            raise ValidationError("evidence spans need ids and non-empty text")


_CONTENT_BINDING_KEY = secrets.token_bytes(32)


class _BoundEvidenceSpans(tuple):
    """Tuple-compatible evidence collection with a hidden factory binding."""

    def __new__(cls, values=(), binding: bytes | None = None):
        instance = super().__new__(cls, values)
        object.__setattr__(instance, "_integrity_binding", binding)
        return instance

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("evidence integrity bindings are immutable")


def _evidence_binding_payload(source_id: str, canonical_url: str, content_hash: str,
                              evidence_spans: tuple[EvidenceSpan, ...]) -> bytes:
    spans = tuple((span.span_id, span.text) for span in evidence_spans)
    return repr((source_id, canonical_url, content_hash, spans)).encode("utf-8")


def _make_evidence_binding(source_id: str, canonical_url: str, content_hash: str,
                           evidence_spans: tuple[EvidenceSpan, ...]) -> bytes:
    return hmac.new(
        _CONTENT_BINDING_KEY,
        _evidence_binding_payload(source_id, canonical_url, content_hash, evidence_spans),
        hashlib.sha256,
    ).digest()


def _has_valid_evidence_binding(source: "SourceRecord") -> bool:
    spans = source.evidence_spans
    binding = getattr(spans, "_integrity_binding", None)
    if not isinstance(spans, _BoundEvidenceSpans) or not isinstance(binding, bytes):
        return False
    expected = _make_evidence_binding(
        source.source_id, source.canonical_url, source.content_hash, spans
    )
    return hmac.compare_digest(binding, expected)


@dataclass(frozen=True)
class ExtractedClaim:
    """Provider-neutral, explicitly annotated position from an evidence span."""

    claim: str
    relation: Literal["supports", "opposes"]
    claim_id: str
    evidence_span_id: str = "content-1"
    quality: float = 0.5

    def __post_init__(self) -> None:
        if not self.claim.strip() or not self.claim_id.strip():
            raise ValidationError("extracted claims need text and a claim_id")
        if self.relation not in {"supports", "opposes"}:
            raise ValidationError("claim relation must be supports or opposes")
        if not 0 <= self.quality <= 1:
            raise ValidationError("claim quality must be between 0 and 1")


@dataclass(frozen=True)
class SourceRecord:
    source_id: str
    canonical_url: str
    title: str
    source_type: str
    retrieved_at: datetime
    content_hash: str
    evidence_spans: tuple[EvidenceSpan, ...]
    published_at: datetime | None = None
    availability: SourceAvailability = SourceAvailability.ACCESSIBLE
    stale: bool = False
    independent_group: str = ""
    rank_score: float = 0.0
    duplicate_of: str | None = None

    @classmethod
    def from_content(
        cls, *, url: str, title: str, source_type: str, retrieved_at: datetime,
        content: str, evidence_spans: tuple[EvidenceSpan, ...], published_at: datetime | None = None,
        independent_group: str = "",
    ) -> "SourceRecord":
        if retrieved_at.tzinfo is None or (published_at is not None and published_at.tzinfo is None):
            raise ValidationError("source dates must be timezone-aware")
        evidence_spans = tuple(evidence_spans)
        if any(span.text not in content for span in evidence_spans):
            raise ValidationError("evidence span text must be present in extracted source content")
        canonical = canonicalize_url(url)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        source_id = hashlib.sha256(f"{canonical}\n{digest}".encode()).hexdigest()[:16]
        binding = _make_evidence_binding(source_id, canonical, digest, evidence_spans)
        bound_spans = _BoundEvidenceSpans(evidence_spans, binding)
        return cls(source_id, canonical, title.strip(), source_type.strip(), retrieved_at, digest, bound_spans, published_at=published_at, independent_group=independent_group.strip())


def canonicalize_url(url: str) -> str:
    without_fragment, _ = urldefrag(url.strip())
    parts = urlsplit(without_fragment)
    if not parts.scheme or not parts.netloc:
        raise ValidationError(f"source URL must be absolute: {url!r}")
    path = parts.path or "/"
    query = urlencode(sorted((key, value) for key, value in parse_qsl(parts.query) if not key.lower().startswith(("utm_", "fbclid"))))
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path.rstrip("/") or "/", query, ""))


@dataclass(frozen=True)
class Citation:
    source_id: str
    evidence_span_id: str


@dataclass(frozen=True)
class SourceLedger:
    sources: tuple[SourceRecord, ...] = ()

    def __post_init__(self) -> None:
        if len({source.source_id for source in self.sources}) != len(self.sources):
            raise ValidationError("source ledger contains duplicate source ids")

    def get(self, source_id: str) -> SourceRecord:
        for source in self.sources:
            if source.source_id == source_id:
                return source
        raise ValidationError(f"citation references unknown source: {source_id!r}")

    def evidence(self, source_id: str, span_id: str) -> EvidenceSpan:
        source = self.get(source_id)
        if not _has_valid_evidence_binding(source):
            raise ValidationError(
                f"citation references source without a valid evidence integrity binding: {source_id!r}"
            )
        for span in source.evidence_spans:
            if span.span_id == span_id:
                return span
        raise ValidationError(f"citation references unknown evidence span: {span_id!r}")

    def citation(self, source_id: str, evidence_span_id: str) -> Citation:
        self.evidence(source_id, evidence_span_id)
        return Citation(source_id, evidence_span_id)


def validate_citations(citations: tuple[Citation, ...], ledger: SourceLedger) -> None:
    """Reject citations that do not resolve to an extracted evidence span."""
    for citation in citations:
        ledger.citation(citation.source_id, citation.evidence_span_id)


def render_citations(answer: str, citations: tuple[Citation, ...], ledger: SourceLedger) -> str:
    """Render only ledger-backed references; callers must verify claims separately."""
    validate_citations(citations, ledger)
    suffix = " ".join(f"[{item.source_id}:{item.evidence_span_id}]" for item in citations)
    return f"{answer.strip()} {suffix}".strip()


def _content_key(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def _contains_text_sequence(text: str, phrase: str) -> bool:
    """Match a literal ordered phrase, ignoring only punctuation differences."""
    text_tokens = re.findall(r"[\w]+", text.casefold())
    phrase_tokens = re.findall(r"[\w]+", phrase.casefold())
    if not phrase_tokens or len(phrase_tokens) > len(text_tokens):
        return False
    width = len(phrase_tokens)
    return any(text_tokens[index:index + width] == phrase_tokens for index in range(len(text_tokens) - width + 1))


def _requires_explicit_freshness_cutoff(question: str) -> bool:
    return bool(re.search(r"\b(?:latest|current(?:ly)?)\b", question, re.IGNORECASE))


def rank_sources(sources: tuple[SourceRecord, ...], *, question: str, now: datetime | None = None) -> tuple[SourceRecord, ...]:
    """Rank fetched content; snippets never enter this function as evidence."""
    now = now or datetime.now(timezone.utc)
    terms = set(re.findall(r"[\w-]{3,}", question.lower()))
    ranked = []
    for source in sources:
        content_terms = set(re.findall(r"[\w-]{3,}", " ".join(span.text for span in source.evidence_spans).lower()))
        directness = len(terms & content_terms) / max(len(terms), 1)
        primary = 0.25 if source.source_type.lower() in {"official", "primary", "government", "paper"} else 0.0
        freshness = 0.0 if source.stale else 0.15
        availability = 0.2 if source.availability is SourceAvailability.ACCESSIBLE else -1.0
        score = round(directness * 0.45 + primary + freshness + availability, 6)
        ranked.append(SourceRecord(**{**source.__dict__, "rank_score": score}))
    return tuple(sorted(ranked, key=lambda item: (-item.rank_score, item.canonical_url)))


def deduplicate_sources(sources: tuple[SourceRecord, ...]) -> tuple[SourceRecord, ...]:
    """Collapse URL, content, and syndication duplicates, keeping the ranked winner."""
    kept: list[SourceRecord] = []
    for source in sorted(sources, key=lambda item: (-item.rank_score, item.canonical_url)):
        duplicate = next((item for item in kept if item.canonical_url == source.canonical_url or item.content_hash == source.content_hash), None)
        if duplicate:
            continue
        kept.append(source)
    return tuple(kept)


@dataclass(frozen=True)
class ClaimVerification:
    claim: str
    status: VerificationStatus
    supporting_citations: tuple[Citation, ...] = ()
    contradictory_citations: tuple[Citation, ...] = ()
    confidence: float = 0.0
    independent_groups: tuple[str, ...] = ()
    corroborated: bool = False
    reason: str = ""


@dataclass(frozen=True)
class Contradiction:
    claim: str
    opposing_claim: str
    claim_citations: tuple[Citation, ...]
    opposing_citations: tuple[Citation, ...]
    weight_reason: str = ""
    selected_position: str | None = None
    unresolved_conflict: bool = True
    position_metadata: tuple[dict[str, Any], ...] = ()

    @property
    def positions(self) -> tuple[str, str]:
        return self.claim, self.opposing_claim


def _source_group(source: SourceRecord) -> str:
    """Use adapter-provided publisher identity, with hostname legacy fallback."""
    return source.independent_group or urlsplit(source.canonical_url).netloc


def verify_claims(
    claims: tuple[str, ...], ledger: SourceLedger, *, mode: ResearchMode | str = ResearchMode.QUICK,
    independent_group_threshold: int | None = None, freshness_cutoff: datetime | None = None,
    contradictions: tuple[Contradiction, ...] = (),
) -> tuple[ClaimVerification, ...]:
    """Verify against extracted spans and materialize supplied opposing positions."""
    mode = ResearchMode(mode)
    if independent_group_threshold is not None and (
        isinstance(independent_group_threshold, bool)
        or not isinstance(independent_group_threshold, int)
        or independent_group_threshold < 1
    ):
        raise ValidationError("independent_group_threshold must be a positive integer")
    configured_threshold = independent_group_threshold if independent_group_threshold is not None else (2 if mode is ResearchMode.DEEP else 1)
    threshold = max(2, configured_threshold)
    if freshness_cutoff is not None and freshness_cutoff.tzinfo is None:
        raise ValidationError("freshness_cutoff must be timezone-aware")
    results = []
    for claim in claims:
        support: list[Citation] = []
        contradiction: list[Citation] = []
        support_groups: dict[str, Citation] = {}
        rejected_reasons: set[str] = set()
        opposition_only_citations = {
            citation
            for item in contradictions
            if not item.claim and _contains_text_sequence(claim, item.opposing_claim)
            for citation in item.opposing_citations
        }
        seen_content: set[str] = set()
        for source in ledger.sources:
            if not _has_valid_evidence_binding(source):
                rejected_reasons.add("source evidence integrity binding is missing or invalid")
                continue
            if freshness_cutoff is not None:
                if source.published_at is None:
                    rejected_reasons.add("undated source cannot satisfy freshness-required claim")
                    continue
                if source.published_at < freshness_cutoff:
                    rejected_reasons.add("source is older than freshness cutoff")
                    continue
            for span in source.evidence_spans:
                if _contains_text_sequence(span.text, claim):
                    citation = ledger.citation(source.source_id, span.span_id)
                    if citation in opposition_only_citations:
                        continue
                    content_key = source.content_hash
                    if content_key not in seen_content:
                        seen_content.add(content_key)
                        support_groups.setdefault(_source_group(source), citation)
                    else:
                        rejected_reasons.add("syndicated copies do not count as independent corroboration")
                # Negation words and generic correction prose are not semantic
                # annotations.  Providers must supply ExtractedClaim records
                # for an opposing position; arbitrary text remains uncertain.
        explicit_conflicts: list[Citation] = []
        for item in contradictions:
            claim_side = _contains_text_sequence(claim, item.claim)
            opposing_side = _contains_text_sequence(claim, item.opposing_claim)
            if not claim_side and not opposing_side:
                continue

            def eligible(citations: tuple[Citation, ...], position: str) -> tuple[Citation, ...]:
                accepted = []
                for citation in citations:
                    span = ledger.evidence(citation.source_id, citation.evidence_span_id)
                    source = ledger.get(citation.source_id)
                    if not _has_valid_evidence_binding(source):
                        continue
                    if freshness_cutoff is not None and (
                        source.published_at is None or source.published_at < freshness_cutoff
                    ):
                        continue
                    if _contains_text_sequence(span.text, position):
                        accepted.append(citation)
                return tuple(accepted)

            claim_citations = eligible(item.claim_citations, item.claim)
            opposing_citations = eligible(item.opposing_citations, item.opposing_claim)
            if not item.claim:
                if opposing_citations:
                    explicit_conflicts.extend(opposing_citations)
                continue
            if not claim_citations or not opposing_citations:
                continue
            if claim_side:
                for citation in claim_citations:
                    source = ledger.get(citation.source_id)
                    support_groups.setdefault(_source_group(source), citation)
                explicit_conflicts.extend(opposing_citations)
            if opposing_side:
                for citation in opposing_citations:
                    source = ledger.get(citation.source_id)
                    support_groups.setdefault(_source_group(source), citation)
                explicit_conflicts.extend(claim_citations)

        support = list(support_groups.values())
        contradiction = list(dict.fromkeys(explicit_conflicts))
        groups = tuple(sorted(support_groups))
        corroborated = len(groups) >= threshold
        if contradiction:
            status = VerificationStatus.CONTRADICTED
        elif support and corroborated:
            status = VerificationStatus.VERIFIED
        else:
            status = VerificationStatus.UNCERTAIN
        reason = "explicit opposing positions are present" if contradiction else ""
        if rejected_reasons:
            reason = "; ".join(sorted(rejected_reasons)) + (f"; {reason}" if reason else "")
        elif support and not corroborated:
            reason = f"insufficient independent corroboration: {len(groups)}/{threshold} groups"

        confidence = 0.0
        if support:
            quality = sum(1.0 if ledger.get(item.source_id).source_type.lower() in {"official", "primary", "government", "paper"} else 0.6 for item in support)
            confidence = min(1.0, round(quality / max(len(support), 1), 6))
        if contradiction:
            confidence = min(confidence, 0.5)
        results.append(ClaimVerification(claim, status, tuple(support), tuple(contradiction), confidence, groups, corroborated, reason))
    return tuple(results)


@dataclass(frozen=True)
class SearchResponse:
    urls: tuple[str, ...]
    candidates: tuple["DiscoveryCandidate", ...] = ()


@dataclass(frozen=True)
class DiscoveryCandidate:
    url: str
    title: str = ""
    snippet: str = ""
    query_kind: QueryVariantKind = QueryVariantKind.EXACT
    published_at: datetime | None = None


@dataclass(frozen=True)
class ExtractResponse:
    url: str
    title: str
    source_type: str
    content: str
    canonical_url: str | None = None
    published_at: datetime | None = None
    availability: SourceAvailability = SourceAvailability.ACCESSIBLE
    unavailable_reason: str | None = None
    independent_group: str | None = None
    extracted_claims: tuple[ExtractedClaim, ...] = ()


class SearchProvider(Protocol):
    def search(self, query: str, *, timeout_seconds: float, cancellation: threading.Event) -> SearchResponse: ...


class ExtractProvider(Protocol):
    def extract(self, url: str, *, timeout_seconds: float, cancellation: threading.Event) -> ExtractResponse: ...


@dataclass(frozen=True)
class ResearchResult:
    status: ResultStatus
    answer: str
    mode_id: ModeId
    mode_version: str
    ledger: SourceLedger = field(default_factory=SourceLedger)
    citations: tuple[Citation, ...] = ()
    verified_facts: tuple[str, ...] = ()
    inferences: tuple[str, ...] = ()
    uncertainties: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    contradictions: tuple[Contradiction, ...] = ()
    claim_verifications: tuple[ClaimVerification, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def direct_answer(self) -> str:
        return self.answer

    @property
    def source_list(self) -> tuple[SourceRecord, ...]:
        return tuple(
            source if _has_valid_evidence_binding(source) else replace(source, evidence_spans=())
            for source in self.ledger.sources
        )

    @property
    def evidence(self) -> tuple[EvidenceSpan, ...]:
        return tuple(
            span
            for source in self.ledger.sources
            if _has_valid_evidence_binding(source)
            for span in source.evidence_spans
        )

    @classmethod
    def from_claims(
        cls, *, request: ResearchRequest, answer: str, claims: tuple[str, ...],
        ledger: SourceLedger, contradictions: tuple[Contradiction, ...] = (),
    ) -> "ResearchResult":
        mode = ResearchMode(request.mode)
        threshold = 2
        verifications = verify_claims(
            claims, ledger, mode=mode, independent_group_threshold=threshold,
            freshness_cutoff=request.freshness_cutoff,
            contradictions=contradictions,
        )
        verified = tuple(item.claim for item in verifications if item.status is VerificationStatus.VERIFIED)
        uncertain = tuple(item.claim for item in verifications if item.status is VerificationStatus.UNCERTAIN)
        cutoff = request.freshness_cutoff
        stale = tuple(source.source_id for source in ledger.sources if source.stale or (cutoff and source.published_at and source.published_at < cutoff))
        undated = tuple(source.source_id for source in ledger.sources if source.published_at is None)
        groups = sorted({_source_group(source) for source in ledger.sources})
        insufficient = {item.claim: item.reason for item in verifications if item.reason}
        freshness_rejected = [
            f"{source.source_id}:undated source cannot satisfy freshness-required claim"
            for source in ledger.sources if cutoff and source.published_at is None
        ] + [
            f"{source.source_id}:source is older than freshness cutoff"
            for source in ledger.sources if cutoff and source.published_at and source.published_at < cutoff
        ]
        metadata = {
            "mode": ResearchMode(request.mode).value,
            "freshness": {"cutoff": cutoff.isoformat() if cutoff else None, "stale_source_ids": sorted(stale), "undated_source_ids": sorted(undated)},
            "coverage": {"claims": len(claims), "supported": len(verified), "uncertain": len(uncertain), "ratio": round(len(verified) / len(claims), 6) if claims else 1.0},
            "sources_consulted": sorted(source.source_id for source in ledger.sources),
            "sources_rejected": sorted(freshness_rejected),
            "independent_groups": groups,
            "corroboration": {"threshold": threshold, "groups": groups, "insufficient_claims": insufficient, "state": "limited_single_source" if mode is ResearchMode.QUICK and len(groups) < 2 else "corroborated" if any(item.corroborated for item in verifications) else "insufficient"},
            "coverage": {"claims": len(claims), "supported": len(verified), "corroborated": sum(item.corroborated for item in verifications), "uncertain": len(uncertain), "ratio": round(len(verified) / len(claims), 6) if claims else 1.0},
            "state_namespace": "mode/research",
        }
        if uncertain:
            answer = f"{answer.strip()} [needs-verification: {', '.join(uncertain)}]"
        return cls(ResultStatus.SUCCESS, answer.strip(), ModeId.RESEARCH, "1.1.0", ledger,
                   tuple(dict.fromkeys(
                       citation
                       for item in verifications
                       for citation in item.supporting_citations + item.contradictory_citations
                   )),
                   verified, (), uncertain, (), contradictions, verifications, metadata)

    def receipt(self) -> dict[str, Any]:
        """Return a stable, secret-free mode-local audit receipt."""
        return {
            "mode": self.metadata.get("mode"),
            "mode_version": self.mode_version,
            "state_namespace": "mode/research",
            "query_plan": self.metadata.get("query_plan", {}),
            "contradiction_pass": self.metadata.get("contradiction_pass", False),
            "sources_consulted": sorted(self.metadata.get("sources_consulted", [])),
            "sources_rejected": sorted(self.metadata.get("sources_rejected", [])),
            "evidence_coverage": self.metadata.get("coverage", {}),
            "independent_groups": sorted(self.metadata.get("independent_groups", [])),
            "corroboration_threshold": self.metadata.get("corroboration", {}).get("threshold"),
            "corroboration_state": self.metadata.get("corroboration", {}).get("state"),
            "insufficient_sources": self.metadata.get("corroboration", {}).get("insufficient_claims", {}),
            "unresolved_gaps": sorted(self.uncertainties),
            "freshness": self.metadata.get("freshness", {}),
            "contradictions": [
                {
                    "positions": list(item.positions),
                    "claim_citations": [citation.__dict__ for citation in item.claim_citations],
                    "opposing_citations": [citation.__dict__ for citation in item.opposing_citations],
                    "selected_position": item.selected_position,
                    "unresolved_conflict": item.unresolved_conflict,
                    "weight_reason": item.weight_reason,
                    "position_metadata": list(item.position_metadata),
                }
                for item in self.contradictions
            ],
        }

    @classmethod
    def success(cls, *, request: ResearchRequest, answer: str, verified_facts: tuple[str, ...], citations: tuple[Citation, ...], ledger: SourceLedger = SourceLedger()) -> "ResearchResult":
        validate_citations(citations, ledger)
        result = cls.from_claims(
            request=request,
            answer=answer,
            claims=tuple(verified_facts),
            ledger=ledger,
        )
        return replace(result, mode_version="1.0.0")


class ResearchService:
    """Run evidence-first research through injected search/extract adapters."""

    def __init__(self, *, search: SearchProvider, extract: ExtractProvider, session: Any | None = None, timeout_seconds: float = 30.0, retry_attempts: int = 0, now: Callable[[], datetime] | None = None) -> None:
        self.search = search
        self.extract = extract
        self.session = session
        self.timeout_seconds = timeout_seconds
        self.retry_attempts = max(0, int(retry_attempts))
        self.now = now or (lambda: datetime.now(timezone.utc))

    def run(self, request: ResearchRequest, *, session_id: str, cancellation: threading.Event | None = None) -> ResearchResult:
        if not request.allow_sensitive_search and re.search(r"(?:sk-[A-Za-z0-9]{16,}|-----BEGIN .*PRIVATE KEY-----|\b\S+@\S+\.\S+\b)", request.user_input):
            return self._failure("sensitive_query_requires_explicit_consent")
        if request.freshness_cutoff is None and _requires_explicit_freshness_cutoff(request.user_input):
            reason = (
                "An explicit freshness_cutoff is required to verify latest/current requests; "
                "provide a cutoff before research. No age threshold was assumed."
            )
            return ResearchResult(
                status=ResultStatus.SUCCESS,
                answer=reason,
                mode_id=ModeId.RESEARCH,
                mode_version="1.1.0",
                uncertainties=(reason,),
                metadata={
                    "mode": ResearchMode(request.mode).value,
                    "freshness": {"cutoff": None, "required": True},
                    "freshness_requirement": "explicit_cutoff_required",
                    "coverage": {"claims": 0, "supported": 0, "corroborated": 0, "uncertain": 1, "ratio": 0.0},
                    "sources_consulted": [],
                    "sources_rejected": [],
                },
            )
        cancellation = cancellation or threading.Event()
        plan = QueryPlan.from_request(request)
        urls: list[str] = []
        try:
            for subtask in plan.subtasks:
                for query in subtask.queries:
                    response = self._with_retry(lambda: self.search.search(query, timeout_seconds=self.timeout_seconds, cancellation=cancellation), cancellation)
                    # Candidate snippets are discovery metadata only; only the
                    # later extractor can create evidence spans.
                    urls.extend(response.urls or tuple(candidate.url for candidate in response.candidates))
                    if cancellation.is_set():
                        return self._failure("cancelled")
            unique_urls = list(dict.fromkeys(canonicalize_url(url) for url in urls))
            sources: list[SourceRecord] = []
            annotations: list[tuple[ExtractedClaim, str]] = []
            rejected: list[str] = []
            for url in unique_urls:
                response = self._with_retry(lambda: self.extract.extract(url, timeout_seconds=self.timeout_seconds, cancellation=cancellation), cancellation)
                if cancellation.is_set():
                    return self._failure("cancelled")
                if response.availability is not SourceAvailability.ACCESSIBLE:
                    rejected.append(f"{canonicalize_url(response.canonical_url or response.url)}:{response.unavailable_reason or response.availability.value}")
                    continue
                if not response.content.strip():
                    raise ExtractError("empty extracted content")
                content = response.content.strip()
                spans_by_id: dict[str, EvidenceSpan] = {}
                valid_annotations: list[ExtractedClaim] = []
                for item in response.extracted_claims:
                    if item.claim not in response.content:
                        rejected.append(f"{canonicalize_url(response.canonical_url or response.url)}:claim evidence span was not found in extracted content")
                        continue
                    if _content_key(item.claim) == _content_key(content):
                        rejected.append(f"{canonicalize_url(response.canonical_url or response.url)}:claim evidence span covers the entire extracted page")
                        continue
                    existing_span = spans_by_id.get(item.evidence_span_id)
                    if existing_span is None:
                        spans_by_id[item.evidence_span_id] = EvidenceSpan(item.evidence_span_id, item.claim)
                    elif item.claim not in existing_span.text:
                        rejected.append(f"{canonicalize_url(response.canonical_url or response.url)}:claim does not match its evidence span")
                        continue
                    valid_annotations.append(item)
                source = SourceRecord.from_content(
                    url=response.canonical_url or response.url, title=response.title, source_type=response.source_type,
                    retrieved_at=self.now(), content=response.content,
                    evidence_spans=tuple(spans_by_id.values()),
                )
                stale = bool(response.published_at and (self.now() - response.published_at).days > 365)
                source = SourceRecord(**{**source.__dict__, "published_at": response.published_at, "stale": stale, "independent_group": response.independent_group or urlsplit(source.canonical_url).netloc})
                if request.freshness_cutoff is not None:
                    if source.published_at is None:
                        rejected.append(f"{source.source_id}:undated source cannot satisfy freshness-required claim")
                        continue
                    if source.published_at < request.freshness_cutoff:
                        rejected.append(f"{source.source_id}:source is older than freshness cutoff")
                        continue
                sources.append(source)
                annotations.extend((item, source.source_id) for item in valid_annotations)
        except ResearchCancelled:
            return self._failure("cancelled")
        except TimeoutError:
            return self._failure("timeout")
        except SearchError:
            return self._failure("search_error")
        except ExtractError:
            return self._failure("extract_error")
        except Exception:
            return self._failure("provider_error")
        if not sources:
            return self._failure("no_sources")
        ranked = rank_sources(tuple(sources), question=request.user_input)
        ledger = SourceLedger(deduplicate_sources(ranked))
        if not ledger.sources:
            return self._failure("no_accessible_evidence")
        claims = tuple(dict.fromkeys(item.claim for item, _ in annotations))
        contradictions = self._explicit_contradictions(tuple(annotations), ledger)
        result = ResearchResult.from_claims(
            request=request,
            answer=f"Research completed from {len(ledger.sources)} source(s).",
            claims=claims,
            ledger=ledger,
            contradictions=contradictions,
        )
        result.metadata.update({
            "query_plan": {"mode": plan.mode.value, "subtasks": [{"name": item.name, "queries": list(item.queries)} for item in plan.subtasks]},
            "contradiction_pass": plan.mode is ResearchMode.DEEP,
            "contradiction_state": "unresolved_conflict" if any(item.unresolved_conflict for item in contradictions) else "weighted_resolution" if contradictions else "no_explicit_conflict",
            "sources_rejected": sorted(set(result.metadata.get("sources_rejected", [])) | set(rejected)),
        })
        if self.session is not None:
            self.session.save_mode_state(session_id, {"mode": "research", "namespace": "mode/research", "source_ids": [source.source_id for source in ledger.sources]})
        return result

    @staticmethod
    def _explicit_contradictions(annotations: tuple[tuple[ExtractedClaim, str], ...], ledger: SourceLedger) -> tuple[Contradiction, ...]:
        by_id: dict[str, dict[str, list[tuple[ExtractedClaim, str]]]] = {}
        for annotation, source_id in annotations:
            by_id.setdefault(annotation.claim_id, {"supports": [], "opposes": []})[annotation.relation].append((annotation, source_id))
        contradictions = []
        for positions in by_id.values():
            if not positions["opposes"]:
                continue
            supporting, opposing = positions["supports"], positions["opposes"]
            if not supporting:
                for item, source_id in opposing:
                    citation = ledger.citation(source_id, item.evidence_span_id)
                    metadata = ({
                        "claim": item.claim, "quality": item.quality, "source_id": source_id,
                        "source_group": _source_group(ledger.get(source_id)),
                        "freshness": "stale" if ledger.get(source_id).stale else "current",
                    },)
                    contradictions.append(Contradiction(
                        "", item.claim, (), (citation,),
                        "explicit opposing annotation without a paired supporting position",
                        None, True, metadata,
                    ))
                continue
            support_citations = tuple(ledger.citation(source_id, item.evidence_span_id) for item, source_id in supporting)
            opposing_citations = tuple(ledger.citation(source_id, item.evidence_span_id) for item, source_id in opposing)
            support_score = sum(item.quality for item, _ in supporting)
            oppose_score = sum(item.quality for item, _ in opposing)
            selected = None
            unresolved = abs(support_score - oppose_score) < 0.05
            if not unresolved:
                selected = supporting[0][0].claim if support_score > oppose_score else opposing[0][0].claim
            reason = f"explicit opposing annotations; scores supports={support_score:.3f}, opposes={oppose_score:.3f}"
            metadata = tuple(
                {"claim": item.claim, "quality": item.quality, "source_id": source_id,
                 "source_group": _source_group(ledger.get(source_id)),
                 "freshness": "stale" if ledger.get(source_id).stale else "current"}
                for item, source_id in supporting + opposing
            )
            contradictions.append(Contradiction(
                supporting[0][0].claim, opposing[0][0].claim,
                support_citations, opposing_citations, reason, selected, unresolved, metadata,
            ))
        return tuple(contradictions)

    def _with_retry(self, operation, cancellation: threading.Event):
        """Retry transient adapter failures without retrying cancellation."""
        attempts = self.retry_attempts + 1
        for attempt in range(attempts):
            if cancellation.is_set():
                raise ResearchCancelled
            try:
                return operation()
            except ResearchCancelled:
                raise
            except Exception:
                if cancellation.is_set():
                    raise ResearchCancelled
                if attempt + 1 >= attempts:
                    raise
                time.sleep(0)

    @staticmethod
    def _failure(error: str) -> ResearchResult:
        return ResearchResult(ResultStatus.FAILED, "Research did not complete; no verified success is available.", ModeId.RESEARCH, "1.0.0", errors=(error,), metadata={"cancelled": error == "cancelled"})


__all__ = [
    "Citation", "ClaimVerification", "DiscoveryCandidate", "EvidenceSpan", "ExtractedClaim", "ExtractError", "ExtractProvider",
    "ExtractResponse", "QueryPlan", "QuerySubtask", "QueryVariant", "QueryVariantKind", "QuestionAnalysis",
    "ResearchMode", "ResearchRequest", "ResearchResult", "ResearchService", "SearchError", "SearchProvider",
    "SearchResponse", "SourceAvailability", "SourceLedger", "SourceRecord", "VerificationStatus", "Contradiction", "ResearchCancelled",
    "analyze_question", "canonicalize_url", "deduplicate_sources", "expand_queries", "rank_sources", "verify_claims",
    "render_citations", "validate_citations",
]
