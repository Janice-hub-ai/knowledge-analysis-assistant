"""Real HTTP admin contracts, with isolated stores and injected model/retrieval calls."""
from pathlib import Path
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from src.core.settings import load_settings
from src.core.types import RetrievalResult
from src.web import admin, management
from src.web.app import create_app


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(management.ManagementService, "catalog", lambda self: (["manuals"], True))
    monkeypatch.setattr(admin, "load_settings", lambda: load_settings())
    return tmp_path


def wait_job(client, ident):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        data = client.get(f"/api/v1/admin/evaluations/{ident}").json()
        if data["status"] in {"succeeded", "failed"}:
            return data
        time.sleep(.01)
    pytest.fail("Evaluation did not complete")


def payload(**overrides):
    return {"collection": "manuals", "backend": "custom", "test_cases": [{"query": "问题", "expected_chunk_ids": ["chunk_1"]}], **overrides}


def report(body, settings, progress):
    progress(1)
    return {"evaluator_name": body.backend, "query_count": 1, "query_results": [{"query": "问题", "metrics": {"hit_rate": 1, "mrr": 1}, "retrieved_chunk_ids": ["chunk_1"]}], "aggregate_metrics": {"hit_rate": 1, "mrr": 1}, "total_elapsed_ms": 15}


def test_evaluation_persists_and_keeps_legacy_history(isolated):
    logs = isolated / "logs"
    logs.mkdir()
    (logs / "eval_history.jsonl").write_text('bad\nnull\n' + json.dumps({"timestamp": "2025-01-01", "query_count": 1, "aggregate_metrics": {"hit_rate": .5}, "test_set_path": "C:/secret/test.json"}) + '\n', encoding="utf-8")
    with TestClient(create_app(isolated / "chat.db", management_root=isolated, evaluation_runner=report)) as client:
        result = client.post('/api/v1/admin/evaluations', json=payload())
        assert result.status_code == 202
        ident = result.json()["id"]
        job = wait_job(client, ident)
        assert job['status'] == 'succeeded' and job['completed'] == 1
        assert job['report']['aggregate_metrics']['hit_rate'] == 1
        assert 'payload' not in job
        listing = client.get('/api/v1/admin/evaluations?limit=1').json()
        assert listing['total'] == 2 and len(listing['items']) == 1
        old = client.get('/api/v1/admin/evaluations?page=2&limit=1').json()['items'][0]
        old_detail = client.get('/api/v1/admin/evaluations/' + old['id']).json()
        assert old_detail['report']['test_set_path'] == 'test.json'
    with TestClient(create_app(isolated / "chat.db", management_root=isolated)) as client:
        assert client.get('/api/v1/admin/evaluations/' + ident).json()['report']['query_count'] == 1


def test_failure_is_not_a_zero_score_and_secrets_stay_server_side(isolated):
    def fail(*args):
        raise RuntimeError('sk-privatecredential C:/secret/backend.py')
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated, evaluation_runner=fail)) as client:
        ident = client.post('/api/v1/admin/evaluations', json=payload()).json()['id']
        job = wait_job(client, ident)
        assert job['status'] == 'failed' and job['report'] is None
        assert job['aggregate_metrics'] == {}
        assert 'privatecredential' not in json.dumps(job) and 'backend.py' not in json.dumps(job)


def test_evaluation_validation_and_missing_dependency(isolated, monkeypatch):
    monkeypatch.setattr(admin, 'ragas_available', lambda: False)
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated)) as client:
        result = client.post('/api/v1/admin/evaluations', json=payload(test_cases=[{"query": "问题"}]))
        assert result.status_code == 422 and result.json()['code'] == 'LABELS_REQUIRED'
        result = client.post('/api/v1/admin/evaluations', json=payload(backend='ragas'))
        assert result.status_code == 422 and result.json()['code'] == 'EVALUATOR_UNAVAILABLE'
        options = client.get('/api/v1/admin/evaluation-options').json()
        assert options['backends'][0]['available'] is True
        assert options['backends'][1]['available'] is False
        monkeypatch.setattr(admin, 'ragas_available', lambda: True)
        assert client.post('/api/v1/admin/evaluations', json=payload(backend='ragas')).json()['code'] == 'ANSWER_REQUIRED'
        assert client.post('/api/v1/admin/evaluations', json=payload(top_k=30)).status_code == 422


def test_busy_jobs_protect_reset_model_changes_uploads_and_duplicates(isolated, monkeypatch):
    release = threading.Event()
    entered = threading.Event()
    reset = Mock(return_value={"errors": []})
    monkeypatch.setattr('src.observability.dashboard.services.data_service.DataService.reset_all', reset)
    def run(body, settings, progress):
        entered.set()
        assert release.wait(5)
        return report(body, settings, progress)
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated, evaluation_runner=run)) as client:
        try:
            ident = client.post('/api/v1/admin/evaluations', json=payload()).json()['id']
            assert entered.wait(2)
            assert client.post('/api/v1/admin/evaluations', json=payload()).status_code == 409
            assert client.post('/api/v1/admin/reset', json={"confirmation": "清空全部知识库"}).status_code == 409
            assert client.put('/api/v1/settings/llm', json={"provider": "deepseek", "model": "ignored"}).status_code == 409
            assert client.post('/api/v1/ingestions', data={"collection": "manuals"}, files={"file": ("a.txt", b'hello')}).status_code == 409
            reset.assert_not_called()
        finally:
            release.set()
        assert wait_job(client, ident)['status'] == 'succeeded'


def test_reset_requires_exact_confirmation_and_does_not_remove_conversations(isolated, monkeypatch):
    reset = Mock(return_value={"errors": [], "collections_deleted": 1})
    monkeypatch.setattr('src.observability.dashboard.services.data_service.DataService.reset_all', reset)
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated, collection_provider=lambda: (["manuals"], "manuals"))) as client:
        conversation = client.post('/api/v1/conversations', json={"collection": "manuals"}).json()
        assert client.post('/api/v1/admin/reset', json={"confirmation": "yes"}).status_code == 422
        reset.assert_not_called()
        assert client.post('/api/v1/admin/reset', json={"confirmation": "清空全部知识库"}).json()['cleared'] is True
        assert client.get('/api/v1/conversations/' + conversation['id']).status_code == 200
        reset.return_value = {"errors": ['C:/secret/exception']}
        response = client.post('/api/v1/admin/reset', json={"confirmation": "清空全部知识库"})
        assert response.status_code == 503 and 'secret' not in response.text


def test_trace_filters_pagination_stage_payloads_and_redaction(isolated):
    logs = isolated / 'logs'
    logs.mkdir()
    rows = [{"trace_id": str(i), "trace_type": "query" if i != 1 else "ingestion", "started_at": f"2026-11-{i + 1:02}T00:00:00Z", "total_elapsed_ms": 37,
        "metadata": {"query": "产品说明", "source_path": "C:/private/manual.pdf", "collection": "manuals", "api_key": "my-secret-value", "error": "C:/secret/stack" if i == 2 else None},
        "stages": [{"stage": "dense_retrieval", "elapsed_ms": 12, "data": {"chunks": [{"chunk_id": "c1", "text": "正文", "metadata": {"source_path": "C:/private/manual.pdf"}}]}}]} for i in range(3)]
    (logs / 'traces.jsonl').write_text('invalid\n[]\n' + '\n'.join(json.dumps(r) for r in rows), encoding='utf-8')
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated)) as client:
        response = client.get('/api/v1/admin/traces?kind=query&q=产品&limit=1')
        assert response.status_code == 200 and response.json()['total'] == 2
        assert response.json()['items'][0]['status'] == 'failed'
        detail = client.get('/api/v1/admin/traces/2')
        assert detail.json()['stages'][0]['data']['chunks'][0]['text'] == '正文'
        assert detail.json()['metadata']['source_path'] == 'manual.pdf'
        assert 'my-secret-value' not in detail.text and 'C:/' not in detail.text
        assert client.get('/api/v1/admin/traces?kind=ingestion').json()['total'] == 1
        assert client.get('/api/v1/admin/traces?kind=query&collection=another').json()['total'] == 0
        assert client.get('/api/v1/admin/traces/missing').status_code == 404


def test_document_chunks_images_and_path_confinement(isolated, monkeypatch):
    from src.observability.dashboard.services.data_service import DataService
    monkeypatch.setattr(DataService, 'list_documents', lambda *args: [{'source_hash': 'doc'}])
    records = {'ids': ['c1', 'c2'], 'documents': ['正文一', '正文二'], 'metadatas': [{'source_path': 'C:/private/manual.pdf'}, {'page': 2}]}
    monkeypatch.setattr(DataService, '_ensure_stores', lambda self, *args: setattr(self, '_chroma', SimpleNamespace(collection=SimpleNamespace(get=lambda **kwargs: records))))
    root = isolated / 'data/images/manuals'
    root.mkdir(parents=True)
    (root / 'one.png').write_bytes(b'png')
    outside = isolated / 'outside.png'
    outside.write_bytes(b'not public')
    monkeypatch.setattr(DataService, 'get_images', lambda *args: [
        {'image_id': 'img', 'collection': 'manuals', 'file_path': str(root / 'one.png'), 'page_num': 1},
        {'image_id': 'bad', 'collection': 'manuals', 'file_path': str(outside)},
        {'image_id': 'other', 'collection': 'elsewhere', 'file_path': str(root / 'one.png')}])
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated)) as client:
        response = client.get('/api/v1/admin/documents/doc/chunks?collection=manuals&q=正文二&limit=1')
        assert response.json()['total'] == 1 and response.json()['items'][0]['id'] == 'c2'
        assert client.get('/api/v1/admin/documents/doc/chunks?collection=manuals').json()['items'][0]['metadata']['source_path'] == 'manual.pdf'
        images = client.get('/api/v1/admin/documents/doc/images?collection=manuals').json()['items']
        assert len(images) == 2 and 'file_path' not in images[0]
        assert client.get(images[0]['url']).content == b'png'
        assert client.get('/api/v1/admin/documents/doc/images/bad?collection=manuals').status_code == 404
        assert client.get('/api/v1/admin/documents/doc/images/other?collection=manuals').status_code == 404
        assert client.get('/api/v1/admin/documents/missing/chunks?collection=manuals').status_code == 404


def test_prompt_persists_and_admin_routes_fall_back_only_to_spa(isolated):
    dist = isolated / 'frontend'
    dist.mkdir()
    (dist / 'index.html').write_text('React app', encoding='utf-8')
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated, frontend_dir=dist)) as client:
        assert client.get('/api/v1/admin/prompt').json()['system_prompt']
        assert client.put('/api/v1/admin/prompt', json={"system_prompt": "只根据资料回答"}).status_code == 200
        assert client.put('/api/v1/admin/prompt', json={"system_prompt": " "}).status_code == 422
        for path in ['/admin', '/admin/data', '/admin/ingestions', '/admin/queries', '/admin/evaluations']:
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 302
            assert response.headers['location'].startswith('http://localhost:8501/')
        assert client.get('/api/v1/admin/unknown').status_code == 404
        assert client.get('/admin/missing').status_code == 404
    with TestClient(create_app(isolated / 'chat.db', management_root=isolated)) as client:
        assert client.get('/api/v1/admin/prompt').json()['system_prompt'] == '只根据资料回答'


def test_actual_evaluation_uses_shared_retrieval_and_real_metrics(monkeypatch):
    calls = []
    def retrieve(self, query, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(results=[RetrievalResult('not_expected', .9, '片段'), RetrievalResult('chunk_1', .8, '依据')])
    monkeypatch.setattr('src.core.query_engine.retrieval_service.RetrievalService.retrieve', retrieve)
    progress = []
    result = admin.evaluate_cases(admin.Evaluation(**payload()), load_settings(), progress.append)
    assert result['aggregate_metrics'] == {'hit_rate': 1, 'mrr': .5}
    assert result['query_results'][0]['generated_answer'] is None
    assert calls[0]['collection'] == 'manuals' and calls[0]['source'] == 'web_evaluation'
    assert progress == [1]
    monkeypatch.setattr('src.core.query_engine.retrieval_service.RetrievalService.retrieve', lambda *args, **kwargs: SimpleNamespace(results=[]))
    assert admin.evaluate_cases(admin.Evaluation(**payload()), load_settings(), progress.append)['aggregate_metrics'] == {'hit_rate': 0, 'mrr': 0}
    def fail(*args, **kwargs):
        raise RuntimeError('retrieval unavailable')
    monkeypatch.setattr('src.core.query_engine.retrieval_service.RetrievalService.retrieve', fail)
    with pytest.raises(RuntimeError):
        admin.evaluate_cases(admin.Evaluation(**payload()), load_settings(), progress.append)


def test_interrupted_evaluation_recovers_as_failed(isolated):
    from src.web.admin import AdminService
    from src.web.management import ManagementService
    manager = ManagementService(isolated)
    service = AdminService(manager)
    with service.connect() as db:
        db.execute("INSERT INTO evaluations(id,name,collection,backend,status,total,created_at,updated_at) VALUES ('interrupted','test','manuals','custom','running',1,'now','now')")
    service.close()
    replacement = AdminService(manager)
    try:
        assert replacement.job('interrupted')['status'] == 'failed'
        assert not replacement.busy()
    finally:
        replacement.close()
        manager.close()


def test_ragas_and_composite_evaluate_the_actual_answer(monkeypatch):
    from src.observability.evaluation.ragas_evaluator import RagasEvaluator
    monkeypatch.setattr(RagasEvaluator, '__init__', lambda self, *args, **kwargs: None)
    judged = []
    def judge(self, **kwargs):
        judged.append(kwargs)
        return {key: .8 for key in admin.METRICS['ragas']}
    monkeypatch.setattr(RagasEvaluator, 'evaluate', judge)
    monkeypatch.setattr('src.core.query_engine.retrieval_service.RetrievalService.retrieve', lambda *args, **kwargs: SimpleNamespace(results=[RetrievalResult('chunk_1', .9, '检索依据')]))
    for backend in ('ragas', 'composite'):
        body = admin.Evaluation(**payload(backend=backend, test_cases=[{'query': '问题', 'expected_chunk_ids': ['chunk_1'], 'answer': '真实回答', 'reference_answer': '参考答案'}]))
        result = admin.evaluate_cases(body, load_settings(), lambda value: None)
        assert result['aggregate_metrics']['faithfulness'] == .8
        if backend == 'composite':
            assert result['aggregate_metrics']['hit_rate'] == 1
    assert judged[0]['generated_answer'] == '真实回答'
    assert judged[0]['retrieved_chunks'][0]['text'] == '检索依据'


def test_ragas_uses_selected_provider_addresses_and_environment_keys(monkeypatch):
    import sys
    from types import ModuleType
    from dataclasses import replace
    from src.observability.evaluation.ragas_evaluator import RagasEvaluator
    factory = Mock(return_value='judge')
    embedding = Mock(return_value='vectors')
    llms = ModuleType('ragas.llms')
    llms.llm_factory = factory
    embeddings = ModuleType('ragas.embeddings')
    embeddings.OpenAIEmbeddings = embedding
    monkeypatch.setitem(sys.modules, 'ragas', ModuleType('ragas'))
    monkeypatch.setitem(sys.modules, 'ragas.llms', llms)
    monkeypatch.setitem(sys.modules, 'ragas.embeddings', embeddings)
    clients = []
    def client(**kwargs):
        clients.append(kwargs)
        return kwargs
    monkeypatch.setattr('openai.AsyncOpenAI', client)
    settings = load_settings()
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'local-deepseek')
    monkeypatch.setenv('DASHSCOPE_API_KEY', 'local-qwen')
    settings = replace(settings, llm=replace(settings.llm, provider='deepseek', api_key=None, base_url='https://judge.example/v1'),
        embedding=replace(settings.embedding, provider='qwen', api_key=None, base_url='https://vectors.example/v1'))
    evaluator = object.__new__(RagasEvaluator)
    evaluator.settings = settings
    assert evaluator._build_wrappers() == ('judge', 'vectors')
    assert clients == [{'api_key': 'local-deepseek', 'base_url': 'https://judge.example/v1'}, {'api_key': 'local-qwen', 'base_url': 'https://vectors.example/v1'}]
