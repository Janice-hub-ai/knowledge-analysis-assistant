"""Document upload/job and redacted model-configuration HTTP contracts."""

from dataclasses import replace
import io
import json
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest
import yaml

from src.core.settings import REPO_ROOT, load_settings
from src.libs.loader.document_loader import DocumentLoader
from src.web.app import create_app
from src.web import management


@pytest.fixture
def config(tmp_path, monkeypatch):
    path = tmp_path / "settings.yaml"
    value = yaml.safe_load((REPO_ROOT / "config/settings.yaml").read_text(encoding="utf-8"))
    value["vector_store"]["persist_directory"] = str(tmp_path / "chroma")
    value["llm"].pop("api_key", None)
    value["embedding"].pop("api_key", None)
    path.write_text(yaml.safe_dump(value, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr(management, "load_settings", lambda: load_settings(path))
    monkeypatch.setattr(management.config_service, "DEFAULT_SETTINGS_PATH", path)
    monkeypatch.setattr(management.config_service, "REPO_ROOT", tmp_path)
    for key in management.config_service.PROVIDER_ENV_KEYS.values():
        monkeypatch.setenv(key, "test-secret-existing")
    return path


def wait_job(client, job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        data = client.get(f"/api/v1/ingestions/{job_id}").json()
        if data["status"] in {"succeeded", "failed"}:
            return data
        time.sleep(.02)
    raise AssertionError("Job did not finish")


def test_upload_tracks_real_stages_and_preserves_file_name(tmp_path, config):
    calls = []
    def runner(path, collection, settings, progress):
        calls.append((path.name, path.read_text(encoding="utf-8"), collection))
        progress("load", 2, 6)
        progress("embed", 5, 6)
        return {"chunk_count": 3, "image_count": 0, "skipped": False}
    with TestClient(create_app(tmp_path / "history.db", ingestion_runner=runner)) as client:
        response = client.post("/api/v1/ingestions", data={"collection": "my_docs"},
                               files={"file": ("操作说明.txt", "你好知识库".encode(), "text/plain")})
        assert response.status_code == 202
        job = wait_job(client, response.json()["id"])
        assert job["status"] == "succeeded" and job["progress"] == 100
        assert job["result"]["chunk_count"] == 3
        assert calls == [("操作说明.txt", "你好知识库", "my_docs")]
        assert "file_path" not in job
        assert client.get("/api/v1/ingestions").json()["items"][0]["id"] == job["id"]
    with TestClient(create_app(tmp_path / "history.db")) as restarted:
        assert restarted.get(f"/api/v1/ingestions/{job['id']}").json()["status"] == "succeeded"


def test_failed_import_does_not_claim_success_or_leak_exception(tmp_path, config):
    def broken(*args):
        raise RuntimeError("sk-private-secret C:/private/path")
    with TestClient(create_app(tmp_path / "history.db", ingestion_runner=broken)) as client:
        response = client.post("/api/v1/ingestions", data={"collection": "my_docs"}, files={"file": ("a.txt", b"abc")})
        job = wait_job(client, response.json()["id"])
        assert job["status"] == "failed" and job["progress"] < 100
        assert "secret" not in json.dumps(job) and "private" not in json.dumps(job)


@pytest.mark.parametrize("name,collection,content,status", [
    ("bad.exe", "my_docs", b"hello", 422),
    ("a.txt", "../invalid", b"hello", 422),
    ("empty.md", "my_docs", b"", 413),
])
def test_upload_validation(tmp_path, config, name, collection, content, status):
    with TestClient(create_app(tmp_path / "history.db")) as client:
        response = client.post("/api/v1/ingestions", data={"collection": collection}, files={"file": (name, content)})
        assert response.status_code == status
        assert client.get("/api/v1/ingestions").json()["items"] == []


def test_model_config_is_persisted_without_returning_secrets(tmp_path, config):
    with TestClient(create_app(tmp_path / "history.db")) as client:
        public = client.get("/api/v1/settings")
        assert public.status_code == 200
        assert "test-secret-existing" not in public.text and '"api_key"' not in public.text
        value = public.json()["llm"]
        response = client.put("/api/v1/settings/llm", json={"provider": "deepseek", "model": "custom-model",
            "base_url": "https://api.deepseek.com", "temperature": .2, "max_tokens": 500, "api_key": "new-secret-for-test"})
        assert response.status_code == 200
        assert response.json()["llm"]["model"] == "custom-model"
        assert response.json()["llm"]["key_configured"]
        assert "new-secret-for-test" not in response.text
        assert load_settings(config).llm.model == "custom-model"
        assert "new-secret-for-test" in (tmp_path / ".env.local").read_text()
        assert "new-secret-for-test" not in config.read_text()
        assert client.put("/api/v1/settings/llm", json={"provider": "bad-provider", "model": "bad"}).status_code == 422
        assert client.put("/api/v1/settings/llm", json={"provider": "deepseek", "model": "model", "api_key": "bad\nsecret"}).status_code == 422
        assert client.put("/api/v1/settings/knowledge", json={"collection_name": "new_knowledge"}).status_code == 200
        assert load_settings(config).vector_store.collection_name == "new_knowledge"


def test_connection_test_uses_unsaved_input_without_saving(tmp_path, config, monkeypatch):
    factory = Mock()
    factory.list_providers.return_value = ["deepseek"]
    factory.create.return_value.chat.return_value = SimpleNamespace(content="连接成功")
    monkeypatch.setattr("src.libs.llm.LLMFactory", factory)
    before = config.read_bytes()
    with TestClient(create_app(tmp_path / "history.db")) as client:
        response = client.post("/api/v1/settings/llm/test", json={"provider": "deepseek", "model": "test-model", "api_key": "temporary-secret"})
        assert response.status_code == 200
        assert factory.create.call_args.kwargs["api_key"] == "temporary-secret"
        assert factory.create.call_args.args[0].llm.model == "test-model"
        assert config.read_bytes() == before and not (tmp_path / ".env.local").exists()
        factory.create.side_effect = RuntimeError("private-provider-response-secret")
        failed = client.post("/api/v1/settings/llm/test", json={"provider": "deepseek", "model": "test-model"})
        assert failed.status_code == 503 and "secret" not in failed.text


def test_embedding_change_is_blocked_for_existing_knowledge(tmp_path, config, monkeypatch):
    with TestClient(create_app(tmp_path / "history.db")) as client:
        monkeypatch.setattr(client.app.state.management, "catalog", lambda: (["my_docs"], True))
        response = client.put("/api/v1/settings/embedding", json={"provider": "qwen", "model": "different-model", "dimensions": 1024})
        assert response.status_code == 409 and response.json()["code"] == "EMBEDDING_IN_USE"


def test_model_changes_and_document_delete_rejected_while_importing(tmp_path, config):
    from threading import Event
    entered, release = Event(), Event()
    def runner(*args):
        entered.set()
        assert release.wait(5)
        return {"chunk_count": 1, "image_count": 0}
    with TestClient(create_app(tmp_path / "history.db", ingestion_runner=runner)) as client:
        client.post("/api/v1/ingestions", data={"collection": "my_docs"}, files={"file": ("a.txt", b"abc")})
        try:
            assert entered.wait(3)
            assert client.put("/api/v1/settings/llm", json={"provider": "deepseek", "model": "model"}).status_code == 409
            assert client.delete("/api/v1/documents/anything?collection=my_docs").status_code == 409
        finally:
            release.set()


def test_document_listing_and_delete_resolve_server_paths(tmp_path, config, monkeypatch):
    service = Mock()
    path = tmp_path / "management/data/uploads/job/资料.txt"
    path.parent.mkdir(parents=True)
    path.write_text("内容", encoding="utf-8")
    service.list_documents.return_value = [{"source_hash": "a" * 64, "source_path": str(path),
        "chunk_count": 2, "image_count": 0, "processed_at": "2026-11-22"}]
    service.delete_document.return_value = SimpleNamespace(success=True)
    monkeypatch.setattr("src.observability.dashboard.services.data_service.DataService", lambda: service)
    with TestClient(create_app(tmp_path / "history.db")) as client:
        monkeypatch.setattr(client.app.state.management, "catalog", lambda: (["my_docs"], True))
        response = client.get("/api/v1/documents?collection=my_docs")
        assert response.json()["items"][0]["file_name"] == "资料.txt"
        assert "file_path" not in response.text and str(tmp_path) not in response.text
        deleted = client.delete(f"/api/v1/documents/{'a' * 64}?collection=my_docs")
        assert deleted.status_code == 200 and not path.exists()


@pytest.mark.parametrize("suffix,encoding", [(".txt", "utf-8"), (".md", "utf-8-sig"), (".txt", "gb18030")])
def test_text_loader_keeps_hash_metadata(tmp_path, suffix, encoding):
    path = tmp_path / ("资料" + suffix)
    path.write_bytes("# 示例资料\n这是一段正文。".encode(encoding))
    document = DocumentLoader().load(path)
    assert "这是一段正文" in document.text
    assert document.metadata["source_path"] == str(path.resolve())
    assert len(document.metadata["doc_hash"]) == 64
    assert document.metadata["doc_type"] == suffix[1:]


def test_docx_loader_reads_paragraphs_and_tables(tmp_path):
    path = tmp_path / "a.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>标题</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>表格内容</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
    assert DocumentLoader().load(path).text == "标题\n表格内容"


def test_bm25_deletion_matches_actual_vector_ids(tmp_path):
    from src.ingestion.storage.bm25_indexer import BM25Indexer
    index = BM25Indexer(str(tmp_path / "bm25"))
    index.build([
        {"chunk_id": "sourcepath_0000_abc", "term_frequencies": {"document": 1}, "doc_length": 1},
        {"chunk_id": "another_0000_def", "term_frequencies": {"document": 1}, "doc_length": 1},
    ], collection="manuals")
    assert index.remove_document("unrelated-content-hash", "manuals", chunk_ids=["sourcepath_0000_abc"])
    assert [row["chunk_id"] for row in index._index["document"]["postings"]] == ["another_0000_def"]
