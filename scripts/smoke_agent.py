"""Opt-in real-model acceptance; touches only its own unique sample collection."""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    import httpx
    from src.chat.agent_service import KnowledgeAgentService
    from src.core.settings import REPO_ROOT, load_settings, resolve_path
    from src.web.admin import read_jsonl
    from src.web.management import vector_client

    parser = argparse.ArgumentParser()
    parser.add_argument('--provider', choices=['current', 'qwen', 'both'], default='both')
    parser.add_argument('--http', action='store_true', help='Also exercise the deployed HTTP Agent and request replay')
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    token = uuid4().hex[:12]
    collection = 'agent_check_' + token
    original_settings = load_settings()
    config_hash = hashlib.sha256((REPO_ROOT / 'config/settings.yaml').read_bytes()).hexdigest()
    jobs = []
    chats = []
    results = []
    with httpx.Client(base_url='http://127.0.0.1:8000/api/v1', timeout=240, trust_env=False) as client:
        def call(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()

        def wait_import(ident):
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                value = call('GET', '/ingestions/' + ident)
                if value['status'] in {'succeeded', 'failed'}:
                    if value['status'] != 'succeeded':
                        raise RuntimeError('Sample ingestion failed')
                    return
                time.sleep(.5)
            raise RuntimeError('Sample ingestion timed out')

        def trace_for(ident):
            rows = read_jsonl(resolve_path('logs/traces.jsonl'))
            return next(r for r in reversed(rows) if r.get('metadata', {}).get('request_id') == ident
                and r.get('metadata', {}).get('operation') == 'agent_run')

        try:
            fixtures = [('晨星产品.txt', f'验收批次 {token}。晨星产品支持 CSV 导入，每天最多导入 120 份。'),
                        ('远帆产品.txt', f'验收批次 {token}。远帆产品支持 PDF 导入，每天最多导入 240 份。')]
            for name, text in fixtures:
                job = call('POST', '/ingestions', data={'collection': collection},
                    files={'file': (name, text.encode('utf-8'), 'text/plain')})
                jobs.append(job['id'])
                wait_import(job['id'])
            providers = ['current', 'qwen'] if args.provider == 'both' else [args.provider]
            for provider in providers:
                settings = original_settings
                if provider == 'qwen':
                    settings = replace(settings, llm=replace(settings.llm, provider='qwen', model='qwen-plus',
                        api_key=None, base_url='https://dashscope.aliyuncs.com/compatible-mode/v1',
                        azure_endpoint=None, deployment_name=None, max_tokens=2048))
                agent = KnowledgeAgentService(settings_factory=lambda: settings)
                for label, question in [
                    ('single', '晨星产品支持什么格式导入，每天上限多少？'),
                    ('multi', '请分别检索晨星产品和远帆产品的导入能力：先检索晨星，再换关键词单独检索远帆。必须分别调用两次 search_knowledge，再比较两者格式与每天份数，并引用依据。')]:
                    ident = uuid4().hex
                    answer, sources = agent.answer(question, collection=collection, request_id=ident, conversation_id=collection)
                    trace = trace_for(ident)
                    calls = trace['metadata']['retrieval_calls']
                    assert sources and '[1]' in answer
                    assert '120' in answer
                    if label == 'multi':
                        assert calls >= 2 and '240' in answer
                        assert {s['file_name'] for s in sources} == {'晨星产品.txt', '远帆产品.txt'}
                    else:
                        assert calls == 1
                    results.append({'provider': settings.llm.provider, 'model': settings.llm.model,
                        'scenario': label, 'retrieval_calls': calls, 'model_calls': trace['metadata']['model_calls'],
                        'sources': len(sources), 'status': 'passed'})
            if args.http:
                assert call('GET', '/admin/chat-mode')['mode'] == 'agent', 'HTTP mode must already be Agent'
                chat = call('POST', '/conversations', json={'collection': collection})['id']
                chats.append(chat)
                body = {'question': '晨星产品支持什么格式导入，每天上限多少？', 'request_id': uuid4().hex}
                route = f'/conversations/{chat}/messages'
                first = call('POST', route, json=body)
                replay = call('POST', route, json=body)
                assert first['assistant_message']['sources']
                assert first['assistant_message']['id'] == replay['assistant_message']['id']
                assert len(call('GET', '/conversations/' + chat)['messages']) == 2
                results.append({'scenario': 'http_replay', 'status': 'passed'})
            print(json.dumps({'status': 'passed', 'checks': results}, ensure_ascii=False))
        finally:
            for chat in chats:
                call('DELETE', '/conversations/' + chat)
            for doc in call('GET', '/documents', params={'collection': collection})['items']:
                call('DELETE', '/documents/' + doc['id'], params={'collection': collection})
            vectors = vector_client(original_settings)
            if vectors is not None and collection in [c.name for c in vectors.list_collections()]:
                vectors.delete_collection(collection)
            with sqlite3.connect(REPO_ROOT / 'data/db/web_ingestions.sqlite3') as db:
                for ident in jobs:
                    db.execute('DELETE FROM ingestions WHERE id=?', (ident,))
                    directory = (REPO_ROOT / 'data/uploads' / ident).resolve()
                    if directory.is_relative_to((REPO_ROOT / 'data/uploads').resolve()) and directory.exists():
                        shutil.rmtree(directory)
            index = resolve_path(f'data/db/bm25/{collection}').resolve()
            if index.is_relative_to(resolve_path('data/db/bm25').resolve()) and index.name.startswith('agent_check_') and index.exists():
                shutil.rmtree(index)
            assert hashlib.sha256((REPO_ROOT / 'config/settings.yaml').read_bytes()).hexdigest() == config_hash


if __name__ == '__main__':
    main()
