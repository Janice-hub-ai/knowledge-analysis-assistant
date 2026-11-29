"""Opt-in live test of web upload -> ingestion -> chat -> document deletion."""

import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    import httpx
    from src.core.settings import REPO_ROOT, load_settings, resolve_path
    from src.web.management import vector_client

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    name = "web_check_" + uuid4().hex[:12]
    text = "网页功能验收样例：资料导入完成后，使用者可以在知识库范围中选择该库并提问。核对回答依据的方法是：阅读回答中的引用编号，展开参考资料，核对文件名和原文摘要。"
    chat_id = job_id = doc_id = evaluation_id = None
    config_path = REPO_ROOT / "config/settings.yaml"
    before = hashlib.sha256(config_path.read_bytes()).hexdigest()
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=180, trust_env=False) as client:
        def call(method, path, **kwargs):
            response = client.request(method, "/api/v1" + path, **kwargs)
            response.raise_for_status()
            return response.json()
        try:
            public = call("GET", "/settings")
            assert "api_key" not in public["llm"]
            current = {key: value for key, value in public["llm"].items() if key not in {"providers", "key_configured"}}
            assert call("POST", "/settings/llm/test", json=current)["success"]
            upload = call("POST", "/ingestions", data={"collection": name},
                          files={"file": ("网页验收资料.txt", text.encode("utf-8"), "text/plain")})
            job_id = upload["id"]
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                job = call("GET", f"/ingestions/{job_id}")
                if job["status"] in {"succeeded", "failed"}:
                    break
                time.sleep(1)
            assert job["status"] == "succeeded", job.get("error")
            docs = call("GET", "/documents", params={"collection": name})["items"]
            assert len(docs) == 1 and docs[0]["file_name"] == "网页验收资料.txt"
            doc_id = docs[0]["id"]
            chat_id = call("POST", "/conversations", json={"collection": name})["id"]
            answer = call("POST", f"/conversations/{chat_id}/messages", json={"question": "使用者应该如何核对回答依据？", "request_id": uuid4().hex})
            sources = answer["assistant_message"]["sources"]
            assert sources and sources[0]["file_name"] == "网页验收资料.txt"
            # Exercise the migrated admin against real indexes and traces too.
            chunks = call("GET", f"/admin/documents/{doc_id}/chunks", params={"collection": name})
            assert chunks["total"] > 0 and chunks["items"][0]["text"]
            assert "source_path" not in chunks["items"][0]["metadata"] or not Path(chunks["items"][0]["metadata"]["source_path"]).is_absolute()
            overview = call("GET", "/admin/overview")
            assert any(c["name"] == name and c["chunks"] > 0 for c in overview["collections"])
            traces = call("GET", "/admin/traces", params={"kind": "query", "collection": name})["items"]
            assert traces and call("GET", f"/admin/traces/{traces[0]['id']}")["stages"]
            evaluation_id = call("POST", "/admin/evaluations", json={"name": "网页迁移验收", "collection": name,
                "backend": "custom", "test_cases": [{"query": "使用者应该如何核对回答依据？",
                    "expected_chunk_ids": [chunks["items"][0]["id"]]}]})["id"]
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                evaluation = call("GET", f"/admin/evaluations/{evaluation_id}")
                if evaluation["status"] in {"succeeded", "failed"}:
                    break
                time.sleep(.5)
            assert evaluation["status"] == "succeeded", evaluation.get("error")
            assert evaluation["report"]["aggregate_metrics"] == {"hit_rate": 1, "mrr": 1}
            call("DELETE", f"/documents/{doc_id}", params={"collection": name})
            doc_id = None
            assert not call("GET", "/documents", params={"collection": name})["items"]
            from src.ingestion.storage.bm25_indexer import BM25Indexer
            index = BM25Indexer(str(resolve_path(f"data/db/bm25/{name}")))
            index.load(name)
            assert not index._index, "Deleted document left BM25 postings"
            assert hashlib.sha256(config_path.read_bytes()).hexdigest() == before
            print(json.dumps({"status": "passed", "chunks": job["result"]["chunk_count"],
                "sources": len(sources), "model_test": True, "bm25_deleted": True,
                "admin_overview": True, "chunk_browser": True, "trace_detail": True,
                "evaluation_metrics": evaluation["report"]["aggregate_metrics"],
                "answer": answer["assistant_message"]["content"]}, ensure_ascii=False))
        finally:
            if evaluation_id:
                with sqlite3.connect(REPO_ROOT / "data/db/web_evaluations.sqlite3") as db:
                    db.execute("DELETE FROM evaluations WHERE id=? AND status IN ('succeeded','failed')", (evaluation_id,))
            if doc_id:
                call("DELETE", f"/documents/{doc_id}", params={"collection": name})
            if chat_id:
                call("DELETE", f"/conversations/{chat_id}")
            vectors = vector_client(load_settings())
            if vectors is not None and name in [c.name for c in vectors.list_collections()]:
                vectors.delete_collection(name)
            if job_id:
                with sqlite3.connect(REPO_ROOT / "data/db/web_ingestions.sqlite3") as db:
                    db.execute("DELETE FROM ingestions WHERE id=?", (job_id,))
                directory = REPO_ROOT / "data/uploads" / job_id
                if directory.exists() and not any(directory.iterdir()):
                    directory.rmdir()
            index_dir = resolve_path(f"data/db/bm25/{name}").resolve()
            if index_dir.is_relative_to(resolve_path("data/db/bm25").resolve()) and index_dir.name.startswith("web_check_"):
                import shutil
                if index_dir.exists():
                    shutil.rmtree(index_dir)


if __name__ == "__main__":
    main()
