"""Deterministic citation verifier for grounded policy answers (Zero-hallucination gate).

Every `document_id + chunk_id` pair cited by the LLM MUST exist in the exact
top-k chunks retrieved for that request. Fabricated or mismatched citations
trigger mandatory abstention / human escalation at $0 extra LLM cost.
"""

from __future__ import annotations

from pydantic import BaseModel

from backend.rag.retriever import RetrievedChunk


class CitationRef(BaseModel):
    """Reference to a specific policy document and chunk cited in an answer."""

    document_id: str
    chunk_id: str


class CitationVerificationResult(BaseModel):
    """Outcome of deterministic citation validation."""

    is_valid: bool
    valid_citations: list[CitationRef]
    invalid_citations: list[CitationRef]
    requires_abstention: bool
    reason: str | None = None


def verify_citations(
    cited: list[CitationRef],
    retrieved_chunks: list[RetrievedChunk],
    *,
    is_abstaining: bool = False,
) -> CitationVerificationResult:
    """Verify every cited `(document_id, chunk_id)` came from `retrieved_chunks`."""
    allowed_pairs = {(c.document_id, c.chunk_id) for c in retrieved_chunks}

    valid: list[CitationRef] = []
    invalid: list[CitationRef] = []
    seen: set[tuple[str, str]] = set()

    for ref in cited:
        pair = (ref.document_id.strip(), ref.chunk_id.strip())
        if pair in seen:
            continue
        seen.add(pair)
        normalized = CitationRef(document_id=pair[0], chunk_id=pair[1])
        if pair in allowed_pairs:
            valid.append(normalized)
        else:
            invalid.append(normalized)

    if invalid:
        return CitationVerificationResult(
            is_valid=False,
            valid_citations=valid,
            invalid_citations=invalid,
            requires_abstention=True,
            reason="UNVERIFIED_OR_FABRICATED_CITATION",
        )

    if not valid and not is_abstaining:
        return CitationVerificationResult(
            is_valid=False,
            valid_citations=[],
            invalid_citations=[],
            requires_abstention=True,
            reason="MISSING_REQUIRED_CITATION",
        )

    return CitationVerificationResult(
        is_valid=True,
        valid_citations=valid,
        invalid_citations=[],
        requires_abstention=is_abstaining,
        reason=None,
    )
