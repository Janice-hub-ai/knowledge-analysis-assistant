"""Opt-in live smoke test. Uses configured models; removes its own test records."""

import argparse
import json
import shutil
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    import httpx

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--seed-sample", action="store_true", help="创建临时样例集合，调用当前 Embedding/LLM，完成后清理")
    parser.add_argument("--question", default="请根据资料概括主要内容，并注明参考来源。")
    args = parser.parse_args()
    chat_id, sample_store, index_path = None, None, None
    with httpx.Client(base_url=args.url, timeout=180, trust_env=False) as client:
        def call(method, path, **kwargs):
            response = client.request(method, "/api/v1" + path, **kwargs)
            response.raise_for_status()
            return response.json()
        try:
            assert call("GET", "/health")["status"] == "ok"
            if args.seed_sample:
                from src.core.settings import load_settings, resolve_path
                from src.core.types import Chunk
                from src.ingestion.embedding.sparse_encoder import SparseEncoder
                from src.ingestion.storage.bm25_indexer import BM25Indexer
                from src.libs.embedding import EmbeddingFactory
                from src.libs.vector_store import VectorStoreFactory

                settings = load_settings()
                name = "web_smoke_" + uuid4().hex
                texts = [
                    "仅用于功能验收的样例资料：示例知识问答助手的核对方法是，先阅读回答中的引用编号，再展开参考资料，检查文件名、页码和原文摘要。",
                    "仅用于功能验收的样例资料：当知识库没有足够资料时，示例知识问答助手应明确告知没有足够依据，不编造结论。",
                ]
                vectors = EmbeddingFactory.create(settings).embed(texts)
                sample_store = VectorStoreFactory.create(settings, collection_name=name)
                chunks = [Chunk(id=f"{name}_{i}", text=text, metadata={"source_path": "网页验收样例.txt"}) for i, text in enumerate(texts)]
                sample_store.upsert([{"id": chunk.id, "vector": vector, "metadata": {
                    "source_path": "网页验收样例.txt", "text": chunk.text,
                }} for chunk, vector in zip(chunks, vectors)])
                index_path = resolve_path(f"data/db/bm25/{name}").resolve()
                BM25Indexer(index_dir=str(index_path)).build(SparseEncoder().encode(chunks), collection=name)
                question = "示例知识问答助手中，使用者应该如何核对回答依据？"
            else:
                catalog = call("GET", "/collections")
                if not catalog["items"]:
                    print("没有已入库资料。请先在后台导入，或使用 --seed-sample 进行临时样例验收。")
                    return 2
                name, question = catalog["default_collection"], args.question

            assert name in call("GET", "/collections")["items"]
            chat_id = call("POST", "/conversations", json={"collection": name})["id"]
            payload = {"question": question, "request_id": uuid4().hex}
            result = call("POST", f"/conversations/{chat_id}/messages", json=payload)
            assistant = result["assistant_message"]
            assert assistant["content"].strip() and assistant["sources"], "未返回有来源的回答"
            if args.seed_sample:
                assert any(term in assistant["content"] for term in ("引用", "参考资料", "编号"))
            replay = call("POST", f"/conversations/{chat_id}/messages", json=payload)
            assert replay["assistant_message"]["id"] == assistant["id"]
            mid = assistant["id"]
            call("PUT", f"/messages/{mid}/feedback", json={"value": "like"})
            call("PUT", f"/messages/{mid}/favorite", json={"is_favorite": True})
            detail = call("GET", f"/conversations/{chat_id}")
            assert len(detail["messages"]) == 2 and detail["messages"][-1]["is_favorite"]
            assert detail["messages"][-1]["feedback"] == "like"
            assert client.get(f"/chat/{chat_id}").status_code == 200
            assert client.get("/api/v1/not-a-route").status_code == 404
            print(json.dumps({"status": "passed", "sources": len(assistant["sources"]),
                              "elapsed_ms": result["elapsed_ms"], "answer": assistant["content"]}, ensure_ascii=False))
            return 0
        finally:
            if chat_id:
                client.delete(f"/api/v1/conversations/{chat_id}").raise_for_status()
            if sample_store is not None:
                sample_store.client.delete_collection(sample_store.collection_name)
            if index_path is not None and index_path.exists():
                from src.core.settings import resolve_path
                root = resolve_path("data/db/bm25").resolve()
                if index_path.is_relative_to(root) and index_path.name.startswith("web_smoke_"):
                    shutil.rmtree(index_path)


if __name__ == "__main__":
    sys.exit(main())
