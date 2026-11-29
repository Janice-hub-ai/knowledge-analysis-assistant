import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import Workspace from './Workspace';
import Answer from './Answer';
import type { Message, Source } from './api';

const source: Source = { index: 1, chunk_id: 'c1', file_name: 'manual.pdf', page: 3, text_snippet: '源文档依据' };
const userMessage: Message = { id: 1, role: 'user', content: '如何操作？', sources: [], created_at: '2026-11-22T00:00:00Z', feedback: null, is_favorite: false };
const assistant: Message = { ...userMessage, id: 2, role: 'assistant', content: '请按照资料操作。[1]', sources: [source] };
let messages: Message[];
let fail = false;
let gate: Promise<void> | null = null;
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  sessionStorage.clear(); messages = []; fail = false; gate = null;
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() });
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.open = true; } });
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => setTimeout(() => callback(0), 0));
  fetchMock = vi.fn(async (url: string, options: RequestInit = {}) => {
    const method = options.method || 'GET';
    const path = url.replace('/api/v1', '');
    let data: unknown = {};
    if (path === '/health') data = { status: 'ok', admin_url: 'http://localhost:8501/' };
    else if (path === '/settings') data = { collections: ['manuals'], default_collection: 'manuals', embedding_locked: false, import_busy: false,
      llm: { provider: 'deepseek', model: 'chosen-model', base_url: 'https://api.deepseek.com', key_configured: true, temperature: 0.2, max_tokens: 1024,
        providers: [{ id: 'deepseek', label: 'DeepSeek', key_configured: true, requires_key: true, defaults: {} }] },
      embedding: { provider: 'qwen', model: 'text-embedding-v4', dimensions: 1024, key_configured: true,
        providers: [{ id: 'qwen', label: '通义千问', key_configured: true, requires_key: true, defaults: {} }] } };
    else if (path === '/ingestions' || path.startsWith('/documents?')) data = { items: [] };
    else if (path === '/collections') data = { items: ['manuals'], default_collection: 'manuals' };
    else if (path === '/conversations' && method === 'POST') data = { id: 'demo', collection: 'manuals' };
    else if (path.startsWith('/conversations?')) data = { items: [], total: 0, page: 1, limit: 20 };
    else if (path === '/conversations/demo/messages') {
      if (gate) await gate;
      if (fail) return { ok: false, json: async () => ({ code: 'GENERATION_FAILED', message: '模型暂时不可用，请重试。' }) };
      messages = [userMessage, assistant];
      data = { user_message: userMessage, assistant_message: assistant, request_id: 'turn', conversation_id: 'demo' };
    } else if (path === '/conversations/demo') data = { id: 'demo', title: '如何操作？', collection: 'manuals', messages };
    return { ok: true, json: async () => data };
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const mount = (route = '/') => render(<MemoryRouter initialEntries={[route]}><Workspace /></MemoryRouter>);
const posts = () => fetchMock.mock.calls.filter(call => call[1]?.method === 'POST');

describe('knowledge workspace', () => {
  it('keeps the frontend focused on chat and opens management in a separate tab', async () => {
    mount();
    const link = await screen.findByRole('link', { name: '管理工作台' });
    expect(link.getAttribute('href')).toBe('http://localhost:8501/');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(screen.queryByRole('link', { name: '文档与知识库' })).toBeNull();
    expect(screen.getByRole('link', { name: '模型与服务' }).getAttribute('href')).toBe('/settings');
    expect(screen.queryByRole('textbox', { name: '系统提示词' })).toBeNull();
    expect(screen.getByRole('textbox', { name: '问题' })).toBeTruthy();
    fireEvent.click(screen.getByRole('link', { name: '知识库管理' }));
    await screen.findByRole('heading', { name: '知识库管理' });
    expect(screen.getByLabelText('选择导入文件')).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: '系统提示词' })).toBeNull();
    fireEvent.click(screen.getByRole('link', { name: '返回问答' }));
    await screen.findByRole('textbox', { name: '问题' });
  });

  it('loads older conversations incrementally without dropping previously loaded chats', async () => {
    const original = fetchMock.getMockImplementation()!;
    const chats = Array.from({ length: 45 }, (_, i) => ({ id: `old-${i}`, title: `历史问题 ${i + 1}` }));
    fetchMock.mockImplementation((url: string, init: RequestInit = {}) => {
      if (url.startsWith('/api/v1/conversations?')) {
        const params = new URL(url, 'http://localhost').searchParams;
        const page = Number(params.get('page') || '1'); const limit = Number(params.get('limit') || '20');
        return Promise.resolve({ ok: true, json: async () => ({ items: chats.slice((page - 1) * limit, page * limit), total: chats.length, page, limit }) });
      }
      return original(url, init);
    });
    mount();
    const recent = screen.getByRole('region', { name: '最近对话' });
    await within(recent).findByRole('link', { name: '历史问题 20' });
    expect(within(recent).queryByRole('link', { name: '历史问题 21' })).toBeNull();
    fireEvent.click(within(recent).getByRole('button', { name: '加载更多对话' }));
    await within(recent).findByRole('link', { name: '历史问题 40' });
    expect(within(recent).getByRole('link', { name: '历史问题 1' })).toBeTruthy();
    fireEvent.click(within(recent).getByRole('button', { name: '加载更多对话' }));
    await within(recent).findByRole('link', { name: '历史问题 45' });
    expect(within(recent).queryByRole('button', { name: '加载更多对话' })).toBeNull();
    expect(within(recent).getAllByRole('link').filter(a => a.getAttribute('href')?.startsWith('/chat/'))).toHaveLength(45);
  });

  it('allows model and API configuration in the frontend while leaving prompts in the dashboard', async () => {
    mount('/settings');
    await screen.findByRole('textbox', { name: '回答模型名称' });
    expect(screen.getByLabelText('回答模型 API Key')).toBeTruthy();
    expect(screen.getByRole('textbox', { name: '回答模型服务地址' })).toBeTruthy();
    expect(screen.getByRole('link', { name: '管理工作台' }).getAttribute('target')).toBe('_blank');
    expect(screen.queryByRole('textbox', { name: '系统提示词' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '新对话' }));
    await screen.findByRole('link', { name: '回答模型：chosen-model' });
  });
  it('reconnects automatically after the backend returns without losing the draft', async () => {
    const healthyFetch = fetchMock.getMockImplementation()!;
    let online = false;
    fetchMock.mockImplementation((...args) => {
      if (!online) return Promise.reject(new TypeError('Failed to fetch'));
      return healthyFetch(...args);
    });
    mount();
    await screen.findByText('暂时无法连接服务，请检查后端是否正在运行。', { selector: '.notice' });
    fireEvent.change(screen.getByRole('textbox', { name: '问题' }), { target: { value: '保留这个问题' } });
    online = true;
    fireEvent(window, new Event('online'));
    await screen.findByRole('option', { name: 'manuals' });
    expect((screen.getByRole('textbox', { name: '问题' }) as HTMLTextAreaElement).value).toBe('保留这个问题');
    expect(posts()).toHaveLength(0);
  });

  it('fills suggestions without sending and hides unsupported controls', async () => {
    const user = userEvent.setup(); mount();
    await screen.findByRole('option', { name: 'manuals' });
    await user.click(screen.getByRole('button', { name: /查找资料/ }));
    expect((screen.getByRole('textbox', { name: '问题' }) as HTMLTextAreaElement).value).toContain('【主题】');
    expect(posts()).toHaveLength(0);
    expect(screen.queryByText('深度思考模式')).toBeNull();
    expect(screen.queryByRole('option', { name: /全部/ })).toBeNull();
  });

  it('shows a real pending question and then a navigable citation', async () => {
    let finish!: () => void;
    gate = new Promise(resolve => { finish = resolve; });
    const user = userEvent.setup(); mount();
    await screen.findByRole('option', { name: 'manuals' });
    await user.type(screen.getByRole('textbox', { name: '问题' }), '如何操作？');
    await user.click(screen.getByRole('button', { name: '发送问题' }));
    await screen.findByText('正在理解问题、查找资料并整理回答……');
    expect(screen.getByText('如何操作？', { selector: '.userbubble' })).toBeTruthy();
    expect((screen.getByRole('button', { name: '发送问题' }) as HTMLButtonElement).disabled).toBe(true);
    await act(async () => { finish(); });
    await user.click(await screen.findByRole('button', { name: '查看参考资料 1' }));
    expect(screen.getByText(/manual.pdf/).closest('details')?.open).toBe(true);
    expect(screen.getByText('源文档依据')).toBeTruthy();
  });

  it('does not submit during IME composition or Shift+Enter', async () => {
    mount(); await screen.findByRole('option', { name: 'manuals' });
    const input = screen.getByRole('textbox', { name: '问题' });
    fireEvent.change(input, { target: { value: '如何操作？' } });
    fireEvent.compositionStart(input);
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true });
    expect(posts()).toHaveLength(0);
    fireEvent.compositionEnd(input);
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
    expect(posts()).toHaveLength(0);
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(posts()).toHaveLength(2));
  });

  it('keeps a failed question as a draft and reuses its request id on retry', async () => {
    fail = true;
    const user = userEvent.setup(); mount('/chat/demo');
    await screen.findByText('资料已就绪，开始你的第一个问题。');
    await user.type(screen.getByRole('textbox', { name: '问题' }), '如何操作？');
    await user.click(screen.getByRole('button', { name: '发送问题' }));
    await screen.findByText('模型暂时不可用，请重试。');
    expect((screen.getByRole('textbox', { name: '问题' }) as HTMLTextAreaElement).value).toBe('如何操作？');
    expect(screen.queryByText('知识助手', { selector: '.assistant-label' })).toBeNull();
    const first = JSON.parse(posts()[0][1].body as string).request_id;
    fail = false;
    await user.click(screen.getByRole('button', { name: '重试' }));
    await screen.findByRole('button', { name: '查看参考资料 1' });
    expect(JSON.parse(posts()[1][1].body as string).request_id).toBe(first);
  });

  it('loads a direct conversation URL and saves explicit feedback and favorite values', async () => {
    messages = [userMessage, assistant];
    const user = userEvent.setup(); mount('/chat/demo');
    await user.click(await screen.findByRole('button', { name: '有帮助' }));
    await waitFor(() => expect(screen.getByRole('button', { name: '有帮助' }).getAttribute('aria-pressed')).toBe('true'));
    await user.click(screen.getByRole('button', { name: '收藏' }));
    await screen.findByRole('button', { name: '已收藏' });
    expect(fetchMock.mock.calls.some(call => call[0].endsWith('/feedback') && call[1].body === '{"value":"like"}')).toBe(true);
    expect(fetchMock.mock.calls.some(call => call[0].endsWith('/favorite') && call[1].body === '{"is_favorite":true}')).toBe(true);
  });
});

describe('answer rendering', () => {
  it('never makes code citations interactive and flags missing references', () => {
    render(<Answer content={'代码 `[1]`，正文 [9]。'} sources={[source]} prefix="test" />);
    expect(screen.queryByRole('button', { name: '查看参考资料 1' })).toBeNull();
    expect(screen.getByText('部分引用未能匹配参考资料。')).toBeTruthy();
  });
  it('disables raw HTML, dangerous links and remote images', () => {
    const { container } = render(<Answer content={'<script>alert(1)</script>\n\n[危险链接](javascript:alert(1))\n\n![远程图](https://remote.example/tracker.png)'} sources={[]} prefix="safe" />);
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('a')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
  });
});
