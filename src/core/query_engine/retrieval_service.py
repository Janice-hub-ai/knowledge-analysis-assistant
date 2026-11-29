"""Protocol-independent knowledge retrieval shared by HTTP chat and MCP."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from threading import Lock
from typing import Any

from src.core.response.citation_generator import Citation, CitationGenerator
from src.core.settings import Settings, load_settings, resolve_path
from src.core.trace import TraceCollector, TraceContext
from src.core.types import RetrievalResult

logger = logging.getLogger(__name__)


@dataclass
class RetrievalConfig:
    default_top_k: int = 5
    max_top_k: int = 20
    default_collection: str = "default"
    enable_rerank: bool = True


@dataclass
class RetrievedEvidence:
    results: list[RetrievalResult]
    citations: list[Citation]
    content: str

    @property
    def is_empty(self) -> bool:
        return not self.results


class RetrievalService:
    """A request-scoped service; existing indexes remain the source of truth."""

    def __init__(self, settings: Settings | None = None, config: RetrievalConfig | None = None,
                 hybrid_search: Any = None, reranker: Any = None) -> None:
        self._settings = settings
        self.config = config or RetrievalConfig()
        self._hybrid_search = hybrid_search
        self._injected_search = hybrid_search is not None
        self._reranker = reranker
        self._embedding_client = None
        self._query_lock = Lock()

    @property
    def settings(self) -> Settings:
        if self._settings is None:
            self._settings = load_settings()
        return self._settings

    def _ensure_initialized(self, collection: str) -> None:
        if self._injected_search:
            return
        from src.core.query_engine.dense_retriever import create_dense_retriever
        from src.core.query_engine.hybrid_search import create_hybrid_search
        from src.core.query_engine.query_processor import QueryProcessor
        from src.core.query_engine.reranker import create_core_reranker
        from src.core.query_engine.sparse_retriever import create_sparse_retriever
        from src.ingestion.storage.bm25_indexer import BM25Indexer
        from src.libs.embedding.embedding_factory import EmbeddingFactory
        from src.libs.vector_store.vector_store_factory import VectorStoreFactory

        if self._embedding_client is None:
            self._embedding_client = EmbeddingFactory.create(self.settings)
        if self._reranker is None:
            self._reranker = create_core_reranker(settings=self.settings)
        # Reopen stores so dashboard ingestion is visible on the next request.
        vector_store = VectorStoreFactory.create(self.settings, collection_name=collection)
        dense = create_dense_retriever(settings=self.settings,
                                      embedding_client=self._embedding_client, vector_store=vector_store)
        sparse = create_sparse_retriever(
            settings=self.settings,
            bm25_indexer=BM25Indexer(index_dir=str(resolve_path(f"data/db/bm25/{collection}"))),
            vector_store=vector_store,
        )
        sparse.default_collection = collection
        self._hybrid_search = create_hybrid_search(
            settings=self.settings, query_processor=QueryProcessor(),
            dense_retriever=dense, sparse_retriever=sparse,
        )

    def _perform_search(self, query: str, top_k: int, trace: Any = None) -> list[RetrievalResult]:
        if self._hybrid_search is None:
            raise RuntimeError("Hybrid search not initialized")
        results = self._hybrid_search.search(
            query=query, top_k=top_k * 2 if self.config.enable_rerank else top_k,
            filters=None, trace=trace, return_details=False,
        )
        # Propagate failure instead of confusing it with a successful empty search.
        return results if isinstance(results, list) else results.results

    def _apply_rerank(self, query: str, results: list[RetrievalResult], top_k: int,
                      trace: Any = None) -> list[RetrievalResult]:
        if self._reranker is None or not self._reranker.is_enabled:
            return results[:top_k]
        try:
            outcome = self._reranker.rerank(query=query, results=results, top_k=top_k, trace=trace)
            if outcome.used_fallback:
                logger.warning("Rerank fallback: %s", outcome.fallback_reason)
            return outcome.results
        except Exception:
            logger.exception("Reranking failed; keeping hybrid search order")
            return results[:top_k]

    def retrieve(self, query: str, top_k: int | None = None, collection: str | None = None,
                 *, source: str = "internal", request_id: str | None = None,
                 conversation_id: str | None = None, agent_run_id: str | None = None,
                 agent_step: int | None = None) -> RetrievedEvidence:
        if not query or not query.strip():
            raise ValueError("Query cannot be empty")
        limit = min(top_k if top_k is not None else self.config.default_top_k, self.config.max_top_k)
        if limit < 1:
            raise ValueError("top_k must be positive")
        collection = collection or self.config.default_collection
        trace = TraceContext(trace_type="query")
        trace.metadata.update(query=query[:200], top_k=limit, collection=collection,
                              source=source, request_id=request_id, conversation_id=conversation_id)
        if agent_run_id is not None:
            trace.metadata.update(agent_run_id=agent_run_id, agent_step=agent_step)
        # The MCP adapter reuses a service instance; collection switches must not race.
        self._query_lock.acquire()
        try:
            started = time.monotonic()
            self._ensure_initialized(collection)
            elapsed = (time.monotonic() - started) * 1000
            trace.record_stage("initialization", {"collection": collection, "cold_start": elapsed > 500},
                               elapsed_ms=elapsed)
            results = self._perform_search(query, limit, trace)
            if self.config.enable_rerank and results:
                results = self._apply_rerank(query, results, limit, trace)
            results = results[:limit]
            citations = CitationGenerator().generate(results)
            content = "\n\n".join(
                f"[{c.index}] {c.source.replace(chr(92), '/').rsplit('/', 1)[-1]}"
                + (f"，第 {c.page} 页" if c.page is not None else "")
                + f"\n{r.text[:5000]}"
                for r, c in zip(results, citations)
            )
            trace.metadata["final_results"] = [
                {"chunk_id": r.chunk_id, "score": round(r.score, 4), "text": r.text or "",
                 "source": r.metadata.get("source_path", r.metadata.get("source", "")),
                 "title": r.metadata.get("title", "")} for r in results
            ]
            return RetrievedEvidence(results, citations, content)
        except Exception as exc:
            trace.metadata["error"] = str(exc)
            raise
        finally:
            try:
                TraceCollector().collect(trace)
            finally:
                self._query_lock.release()
