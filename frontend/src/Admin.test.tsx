import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Administration from './Admin';

let fetchMock: ReturnType<typeof vi.fn>;
const finished = { id: 'eval1', name: '问答质量检查', collection: 'manuals', backend: 'custom', status: 'succeeded',
  created_at: '2026-11-23T00:00:00Z', completed: 1, total: 1, aggregate_metrics: { hit_rate: 1, mrr: .5 },
  report: { query_count: 1, total_elapsed_ms: 35, aggregate_metrics: { hit_rate: 1, mrr: .5 },
    query_results: [{ query: '如何使用？', metrics: { hit_rate: 1, mrr: .5 }, retrieved_chunk_ids: ['c1'], elapsed_ms: 35 }] } };

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.open = true; } });
  fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace('/api/v1', ''); let data: unknown = {};
    if (path === '/settings') data = { collections: ['manuals'], default_collection: 'manuals' };
    else if (path === '/admin/overview') data = { collections: [{ name: 'manuals', documents: 1, chunks: 2, images: 0 }], components: [], traces: { query: 2, ingestion: 1 } };
    else if (path === '/admin/prompt') data = { system_prompt: '依据资料回答', default_prompt: '默认提示词' };
    else if (path.startsWith('/documents?')) data = { items: [{ id: 'doc1', file_name: '使用手册.pdf', chunk_count: 2, image_count: 0 }] };
    else if (path.includes('/chunks?')) data = { items: [{ id: 'c1', text: '知识库里的真实正文', metadata: { page: 3 } }], total: 1 };
    else if (path.includes('/images?')) data = { items: [] };
    else if (path.startsWith('/admin/traces?')) data = { items: [{ id: 'trace1', name: '如何使用？', collection: 'manuals', status: 'succeeded', elapsed_ms: 25, stages: 1 }], total: 1 };
    else if (path === '/admin/traces/trace1') data = { trace_id: 'trace1', trace_type: 'query', total_elapsed_ms: 25, metadata: { query: '如何使用？', collection: 'manuals', final_results: [{ chunk_id: 'c1' }] }, stages: [{ stage: 'dense_retrieval', elapsed_ms: 20, data: { chunks: [{ chunk_id: 'c1', text: '检索结果正文' }] } }] };
    else if (path === '/admin/evaluation-options') data = { backends: [{ id: 'custom', label: '检索评估', available: true }, { id: 'ragas', label: '回答评估', available: false }], test_cases: [{ query: '项目示例', expected_chunk_ids: [] }] };
    else if (path.startsWith('/admin/evaluations?')) data = { items: [], total: 0 };
    else if (path === '/admin/evaluations' && init.method === 'POST') data = { ...finished, status: 'queued', completed: 0, report: null };
    else if (path === '/admin/evaluations/eval1') data = finished;
    return { ok: true, json: async () => data };
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const mount = (route: string, changed = vi.fn()) => render(<MemoryRouter initialEntries={[route]}><Administration changed={changed} /></MemoryRouter>);

describe('React management workspace', () => {
  it('navigates through data and displays real chunks and metadata', async () => {
    mount('/admin/data');
    fireEvent.click(await screen.findByRole('button', { name: /使用手册.pdf/ }));
    await screen.findByText('知识库里的真实正文');
    expect(screen.getByText('c1', { selector: 'code' })).toBeTruthy();
    expect(screen.getByText(/"page": 3/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '返回文档列表' }));
    await screen.findByRole('button', { name: /使用手册.pdf/ });
    expect(screen.queryByText('知识库里的真实正文')).toBeNull();
  });

  it('shows trace stages and links to evaluation using the same trace', async () => {
    mount('/admin/queries');
    fireEvent.click(await screen.findByRole('button', { name: /如何使用/ }));
    const evaluate = await screen.findByRole('link', { name: '用此问题创建评估' });
    expect(evaluate.getAttribute('href')).toBe('/admin/evaluations?trace=trace1');
    expect(screen.getByLabelText('阶段耗时')).toBeTruthy();
    expect(screen.getByText('检索结果正文')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '返回记录列表' }));
    await screen.findByRole('button', { name: /如何使用/ });
  });

  it('validates JSON locally and submits a real evaluation with bounded completion refresh', async () => {
    mount('/admin/evaluations');
    await screen.findByRole('option', { name: 'manuals' });
    const text = screen.getByRole('textbox', { name: '测试集 JSON' });
    fireEvent.change(text, { target: { value: '{bad' } });
    fireEvent.click(screen.getByRole('button', { name: '开始评估' }));
    await screen.findByText('JSON 格式不正确，请检查引号、逗号和括号。');
    expect(fetchMock.mock.calls.filter(c => c[1]?.method === 'POST')).toHaveLength(0);
    fireEvent.change(text, { target: { value: JSON.stringify({ test_cases: [{ query: '如何使用？', expected_chunk_ids: ['c1'] }] }) } });
    fireEvent.click(screen.getByRole('button', { name: '开始评估' }));
    const detail = await screen.findByLabelText('评估详情');
    await within(detail).findAllByText('1.0000');
    expect(within(detail).getAllByText('0.5000').length).toBeGreaterThan(0);
    const posted = fetchMock.mock.calls.find(c => c[1]?.method === 'POST');
    expect(JSON.parse(posted![1].body as string)).toMatchObject({ collection: 'manuals', backend: 'custom', top_k: 5, test_cases: [{ expected_chunk_ids: ['c1'] }] });
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 120)); });
    expect(fetchMock.mock.calls.filter(c => c[0].endsWith('/evaluations/eval1')).length).toBeLessThanOrEqual(5);
    expect((screen.getByRole('option', { name: '回答评估（尚未安装依赖）' }) as HTMLOptionElement).disabled).toBe(true);
  });

  it('requires typed confirmation before destructive cleanup', async () => {
    const changed = vi.fn(); mount('/admin', changed);
    await screen.findByText('知识库概况');
    fireEvent.click(screen.getByRole('button', { name: '清空全部知识库' }));
    const confirm = screen.getByRole('button', { name: '确认清空' }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    expect(fetchMock.mock.calls.some(c => c[0].endsWith('/admin/reset'))).toBe(false);
    fireEvent.change(screen.getByRole('textbox', { name: '请输入“清空全部知识库”确认' }), { target: { value: '清空全部知识库' } });
    fireEvent.click(confirm);
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    const request = fetchMock.mock.calls.find(c => c[0].endsWith('/admin/reset'));
    expect(JSON.parse(request![1].body as string)).toEqual({ confirmation: '清空全部知识库' });
  });

  it('saves the prompt without navigating to Streamlit', async () => {
    mount('/admin');
    await screen.findByDisplayValue('依据资料回答');
    fireEvent.change(screen.getByRole('textbox', { name: '系统提示词' }), { target: { value: '新的问答规则' } });
    fireEvent.click(screen.getByRole('button', { name: '保存提示词' }));
    await screen.findByText('提示词已保存，后续回答将使用新设置。');
    const request = fetchMock.mock.calls.find(c => c[1]?.method === 'PUT');
    expect(JSON.parse(request![1].body as string)).toEqual({ system_prompt: '新的问答规则' });
    expect(screen.getAllByRole('link').every(a => !a.getAttribute('href')?.includes('8501'))).toBe(true);
  });
});
