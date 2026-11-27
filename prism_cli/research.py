"""Prism Research CLI adapters: fixtures by default, public read-only smoke live."""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from prism_core.research import (
    ExtractResponse,
    ResearchRequest,
    ResearchResult,
    ResearchService,
    SearchError,
    SearchResponse,
    SourceAvailability,
    ExtractedClaim,
)


class FixtureSearch:
    def __init__(self, data: dict[str, Any]):
        self.data = data

    def search(self, query, *, timeout_seconds, cancellation):
        if self.data.get("search_delay"):
            time.sleep(float(self.data["search_delay"]))
        if cancellation.is_set():
            return SearchResponse(())
        if self.data.get("search_error"):
            raise SearchError(self.data["search_error"])
        mapping = self.data.get("search", self.data)
        urls = mapping.get(query, mapping.get("default", ()))
        return SearchResponse(tuple(urls))


class FixtureExtract:
    def __init__(self, data: dict[str, Any]):
        self.data = data

    def extract(self, url, *, timeout_seconds, cancellation):
        item = self.data.get("extract", self.data).get(url)
        if item and item.get("delay"):
            time.sleep(float(item["delay"]))
        if cancellation.is_set():
            return ExtractResponse(url, "cancelled", "fixture", "", availability=SourceAvailability.UNAVAILABLE, unavailable_reason="cancelled")
        item = self.data.get("extract", self.data).get(url)
        if item is None:
            return ExtractResponse(url, "missing", "fixture", "", availability=SourceAvailability.UNAVAILABLE, unavailable_reason="missing_source")
        if item.get("timeout"):
            raise TimeoutError(item["timeout"])
        if item.get("error"):
            raise RuntimeError(item["error"])
        published_at = item.get("published_at")
        return ExtractResponse(
            url, item.get("title", "Fixture source"), item.get("source_type", "article"), item.get("content", ""),
            published_at=datetime.fromisoformat(published_at) if published_at else None,
            availability=SourceAvailability(item.get("availability", "accessible")),
            unavailable_reason=item.get("unavailable_reason"),
            independent_group=item.get("independent_group"),
            extracted_claims=tuple(
                ExtractedClaim(
                    claim=claim["claim"], relation=claim["relation"], claim_id=claim["claim_id"],
                    evidence_span_id=claim.get("evidence_span_id", "content-1"), quality=float(claim.get("quality", 0.5)),
                )
                for claim in item.get("claims", ())
            ),
        )


class WikipediaSearch:
    def search(self, query, *, timeout_seconds, cancellation):
        if cancellation.is_set():
            return SearchResponse(())
        endpoint = "https://en.wikipedia.org/w/rest.php/v1/search/page?q=" + quote(query) + "&limit=3"
        request = Request(endpoint, headers={"User-Agent": "Prism-Research/0.1 (read-only smoke)"})
        with urlopen(request, timeout=timeout_seconds) as response:
            payload = json.load(response)
        pages = payload.get("pages", [])
        return SearchResponse(tuple("https://en.wikipedia.org/wiki/" + quote(page["title"].replace(" ", "_")) for page in pages if page.get("title")))


class WikipediaExtract:
    def extract(self, url, *, timeout_seconds, cancellation):
        if cancellation.is_set():
            return ExtractResponse(url, "cancelled", "public", "", availability=SourceAvailability.UNAVAILABLE, unavailable_reason="cancelled")
        title = url.rsplit("/", 1)[-1]
        endpoint = "https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title, safe="")
        request = Request(endpoint, headers={"User-Agent": "Prism-Research/0.1 (read-only smoke)"})
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                payload = json.load(response)
        except HTTPError as exc:
            return ExtractResponse(url, title, "encyclopedia", "", availability=SourceAvailability.UNAVAILABLE, unavailable_reason=f"http_{exc.code}")
        content = payload.get("extract", "")
        return ExtractResponse(url, payload.get("title", title), "encyclopedia", content, canonical_url=url)


def _result_payload(result: ResearchResult, *, query: str, depth: str, route: str) -> dict[str, Any]:
    return {
        "status": result.status.value,
        "query": query,
        "depth": depth,
        "answer": result.answer,
        "facts": list(result.verified_facts),
        "inferences": list(result.inferences),
        "uncertainties": list(result.uncertainties),
        "citations": [{"source_id": item.source_id, "evidence_span_id": item.evidence_span_id} for item in result.citations],
        "sources": [{"source_id": source.source_id, "url": source.canonical_url, "title": source.title, "evidence": [{"id": span.span_id, "text": span.text} for span in source.evidence_spans]} for source in result.source_list],
        "errors": list(result.errors),
        "contradictions": [
            {
                "positions": list(item.positions), "selected_position": item.selected_position,
                "unresolved_conflict": item.unresolved_conflict, "weight_reason": item.weight_reason,
                "claim_citations": [citation.__dict__ for citation in item.claim_citations],
                "opposing_citations": [citation.__dict__ for citation in item.opposing_citations],
                "position_metadata": list(item.position_metadata),
            }
            for item in result.contradictions
        ],
        "receipt": result.receipt(),
        "metadata": {**result.metadata, "route": route, "external_mcp": False, "credentials_used": False},
    }


def render_text(payload: dict[str, Any]) -> str:
    lines = [f"Status: {payload['status']}", f"Answer: {payload['answer']}", f"Route: {payload['metadata']['route']}", "Facts:"]
    lines.extend(f"- {fact}" for fact in payload["facts"])
    lines.append("Inferences:")
    lines.extend(f"- {item}" for item in payload["inferences"] or ["(none)"])
    lines.append("Uncertainties:")
    lines.extend(f"- {item}" for item in payload["uncertainties"] or ["(none)"])
    lines.append("Contradictions:")
    for item in payload["contradictions"]:
        state = "unresolved" if item["unresolved_conflict"] else f"selected: {item['selected_position']}"
        lines.append(f"- {item['positions'][0]} VS {item['positions'][1]} ({state}; {item['weight_reason']})")
    lines.append("Citations:")
    lines.extend(f"- {item['source_id']}:{item['evidence_span_id']}" for item in payload["citations"] or ["- (none)"])
    lines.append("Evidence:")
    lines.extend(f"- {source['url']}: {span['text']}" for source in payload["sources"] for span in source["evidence"])
    if payload["errors"]:
        lines.append("Errors: " + ", ".join(payload["errors"]))
    return "\n".join(lines)


def run_research(*, query: str, depth: str, fixture_path: str | None, live: bool, timeout: float, retries: int, provider: str, model: str, freshness_cutoff: datetime | None = None, cancellation: threading.Event | None = None) -> dict[str, Any]:
    if not query.strip():
        raise ValueError("query must be non-empty")
    if live:
        search, extract, route = WikipediaSearch(), WikipediaExtract(), f"{provider}/{model} via public read-only search/extract"
    else:
        if not fixture_path:
            raise ValueError("one of --fixture or --live is required")
        data = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        search, extract, route = FixtureSearch(data), FixtureExtract(data), "offline-fixture/search-extract"
    result = ResearchService(search=search, extract=extract, timeout_seconds=timeout, retry_attempts=retries).run(ResearchRequest(query, mode=depth, freshness_cutoff=freshness_cutoff), session_id="cli-research", cancellation=cancellation)
    return _result_payload(result, query=query, depth=depth, route=route)
