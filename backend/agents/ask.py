"""Ask the sources: answer an analyst's question from the documents alone.

A small retrieve-answer-check loop:

1. **Retrieve.** The question and every paragraph are embedded with Gemini
   embeddings; the closest paragraphs are kept, at least one from each source,
   so a comparison question sees every side.
2. **Answer.** Gemini answers from those excerpts only, with the verifier's
   rulings on the subjects they touch, so the answer cannot contradict the
   analysis.
3. **Check the citations.** Every quote must appear verbatim in the paragraph it
   cites (a quote found in another paragraph of the same source is re-pointed).
   If any does not, the model is told which, and answers once more; quotes that
   still fail are dropped and counted, never shown as evidence.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict

import numpy as np
from pydantic import BaseModel, Field

from backend.agents.base import render_prompt
from backend.config import Settings
from backend.llm.provider import LLMProvider
from backend.models.schemas import AnalysisResult, IngestedDocument

MIN_PARAGRAPH_CHARS = 40
TOP_K = 8
MAX_ATTEMPTS = 2


class Citation(BaseModel):
    doc_id: str
    paragraph_index: int = Field(description="The paragraph number shown with the excerpt.")
    quote: str = Field(description="A short span copied verbatim from that paragraph.")


class AnswerDraft(BaseModel):
    """What the model returns."""

    answer: str
    citations: list[Citation] = Field(default_factory=list)
    sources_disagree: bool = False
    answerable: bool = True


class GroundedCitation(Citation):
    source: str
    published: str | None = None


class Answer(BaseModel):
    """What the API returns."""

    question: str
    answer: str
    citations: list[GroundedCitation]
    sources_disagree: bool
    answerable: bool
    #: Quotes the model gave that were not in the sources, so were not shown.
    dropped_citations: int = 0
    #: True if the model had to be asked again because a quote did not check out.
    corrected: bool = False
    related_finding_ids: list[str] = Field(default_factory=list)
    model: str = ""
    paragraphs_searched: int = 0


def _fold(text: str) -> str:
    text = text.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower()


class SourceQA:
    """Answers questions; caches paragraph vectors per analysis."""

    def __init__(self, provider: LLMProvider, settings: Settings, cache_size: int = 32) -> None:
        self.provider = provider
        self.settings = settings
        self._vectors: OrderedDict[str, tuple[list[tuple[str, int, str]], np.ndarray]] = OrderedDict()
        self._lock = threading.Lock()
        self._cache_size = cache_size

    # -- retrieval ---------------------------------------------------------

    def _index(self, analysis_id: str, documents: list[IngestedDocument]):
        with self._lock:
            if analysis_id in self._vectors:
                self._vectors.move_to_end(analysis_id)
                return self._vectors[analysis_id]
        units = [
            (d.meta.doc_id, p.paragraph_index, p.text)
            for d in documents
            for p in d.paragraphs
            if len(p.text) >= MIN_PARAGRAPH_CHARS
        ]
        vectors = _normalize(np.array(self.provider.embed([u[2] for u in units]), dtype=float))
        with self._lock:
            self._vectors[analysis_id] = (units, vectors)
            while len(self._vectors) > self._cache_size:
                self._vectors.popitem(last=False)
        return units, vectors

    def retrieve(self, analysis_id, question, documents) -> list[tuple[str, int, str]]:
        units, vectors = self._index(analysis_id, documents)
        if not units:
            return []
        query = _normalize(np.array(self.provider.embed([question]), dtype=float))[0]
        scores = vectors @ query
        order = list(np.argsort(-scores))
        picked = order[:TOP_K]
        # Every source gets a voice: a comparison question must see each side.
        for doc_id in {u[0] for u in units}:
            if not any(units[i][0] == doc_id for i in picked):
                picked.append(next(i for i in order if units[i][0] == doc_id))
        picked.sort(key=lambda i: (units[i][0], units[i][1]))
        return [units[i] for i in picked]

    # -- answering ---------------------------------------------------------

    def ask(self, question: str, result: AnalysisResult, documents: list[IngestedDocument]) -> Answer:
        metas = {d.meta.doc_id: d.meta for d in documents}
        paragraphs = {(d.meta.doc_id, p.paragraph_index): p.text for d in documents for p in d.paragraphs}
        excerpts = self.retrieve(result.analysis_id, question, documents)
        shown = {(doc_id, index) for doc_id, index, _ in excerpts}

        related = [
            f for f in result.findings
            if f.kind == "CONTRADICTION" and any((e.doc_id, e.paragraph_index) in shown for e in f.evidence)
        ]
        excerpt_text = "\n\n".join(
            f"[{doc_id} · {(metas[doc_id].source_name or metas[doc_id].title)} · "
            f"published {metas[doc_id].published or 'date not stated'} · paragraph {index}]\n{text}"
            for doc_id, index, text in excerpts
        )
        finding_text = "\n".join(
            f"- {f.subject}: {_RULING.get(f.verifier_status, f.verifier_status)}"
            f"{f' ({f.contradiction_type.lower()})' if f.contradiction_type else ''}. "
            f"{f.verifier_reason or f.rationale}"
            for f in related
        ) or "- No contradictions were found on the subjects these excerpts cover."

        model = self.settings.ask_model
        feedback = ""
        corrected = False
        for attempt in range(1, MAX_ATTEMPTS + 1):
            result_ = self.provider.generate_structured(
                prompt=render_prompt(
                    "ask.v1", question=question.strip(), excerpts=excerpt_text,
                    findings=finding_text, feedback=feedback,
                ),
                schema=AnswerDraft,
                model=model,
            )
            draft: AnswerDraft = result_.data
            used_model = result_.usage.model or model
            grounded, bad = self._check(draft, paragraphs, metas)
            if not bad or attempt == MAX_ATTEMPTS:
                break
            corrected = True
            feedback = (
                "## Fix these citations\n\nYour previous answer cited quotes that do not appear "
                "verbatim in the paragraph given. Copy each quote exactly, or drop the statement:\n"
                + "\n".join(f'- {c.doc_id} paragraph {c.paragraph_index}: "{c.quote}"' for c in bad)
                + "\n\n"
            )

        return Answer(
            question=question.strip(),
            answer=draft.answer.strip(),
            citations=grounded,
            sources_disagree=draft.sources_disagree,
            answerable=draft.answerable,
            dropped_citations=len(bad),
            corrected=corrected,
            related_finding_ids=[f.finding_id for f in related],
            model=used_model,
            paragraphs_searched=len(excerpts),
        )

    @staticmethod
    def _check(draft: AnswerDraft, paragraphs, metas):
        grounded: list[GroundedCitation] = []
        bad: list[Citation] = []
        for c in draft.citations:
            quote = _fold(c.quote)
            if not quote or c.doc_id not in metas:
                bad.append(c)
                continue
            index = c.paragraph_index
            if quote not in _fold(paragraphs.get((c.doc_id, index), "")):
                index = next(
                    (i for (d, i), text in paragraphs.items() if d == c.doc_id and quote in _fold(text)),
                    None,
                )
            if index is None:
                bad.append(c)
                continue
            meta = metas[c.doc_id]
            if any(g.doc_id == c.doc_id and g.paragraph_index == index and _fold(g.quote) == quote for g in grounded):
                continue
            grounded.append(GroundedCitation(
                doc_id=c.doc_id, paragraph_index=index, quote=c.quote.strip(),
                source=meta.source_name or meta.title, published=meta.published,
            ))
        return grounded, bad


_RULING = {
    "CONFIRMED": "the sources genuinely disagree (confirmed by the verifier)",
    "NOT_CHECKED": "flagged as a disagreement, not verified",
    "DOWNGRADED": "only an apparent disagreement, explained by the verifier",
    "REJECTED": "a false alarm, rejected by the verifier",
}


def _normalize(vectors: np.ndarray) -> np.ndarray:
    if vectors.ndim != 2 or not len(vectors):
        return vectors
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1.0, norms)
