import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { DocumentsPage, SettingsPage } from './Management';

let fetchMock: ReturnType<typeof vi.fn>;
let uploaded = false;
let docExists = false;
const changed = vi.fn();
function settings() {
  return { llm: { provider: 'deepseek', model: 'current-model', base_url: 'https://api.deepseek.com', temperature: 0.2, max_tokens: 1024, key_configured: true,
    providers: [{ id: 'deepseek', label: 'DeepSeek', key_configured: true, requires_key: true, defaults: {} },
      { id: 'ollama', label: 'Ollama', key_configured: false, requires_key: false, defaults: { model: '', base_url: 'http://localhost:11434' } }] },
    embedding: { provider: 'qwen', model: 'text-embedding-v4', base_url: 'https://example.com/v1', dimensions: 1024, key_configured: true,
      providers: [{ id: 'qwen', label: '通义千问', key_configured: true, requires_key: true, defaults: {} }] },
    default_collection: 'manuals', collections: ['manuals'], embedding_locked: false, import_busy: false };
}
const job = (status: string) => ({ id: 'job-1', file_name: '说明.txt', collection: 'manuals', status, stage_label: status === 'succeeded' ? '导入完成' : '等待处理',
  progress: status === 'succeeded' ? 100 : 0, error: null, result: status === 'succeeded' ? { chunk_count: 2, image_count: 0 } : null });
beforeEach(() => {
  changed.mockReset(); uploaded = false; docExists = false;
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.open = true; } });
  fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace('/api/v1', ''); let data: unknown;
    if (path === '/settings') data = settings();
    else if (path === '/settings/llm/test') data = { success: true, message: '连接成功，当前配置可以正常调用。' };
    else if (path === '/settings/llm') { const value = settings(); value.llm.model = JSON.parse(init.body as string).model; data = value; }
    else if (path === '/ingestions' && init.method === 'POST') { uploaded = true; data = job('queued'); }
    else if (path === '/ingestions') { if (uploaded) docExists = true; data = { items: uploaded ? [job('succeeded')] : [] }; }
    else if (path.startsWith('/documents?')) data = { items: docExists ? [{ id: 'doc-1', file_name: '说明.txt', collection: 'manuals', chunk_count: 2, image_count: 0, processed_at: '2026-11-22' }] : [] };
    else if (path.startsWith('/documents/') && init.method === 'DELETE') { docExists = false; data = { deleted: true }; }
    return { ok: true, json: async () => data };
  });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('tests unsaved model settings and clears the key after save', async () => {
  const user = userEvent.setup();
  render(<SettingsPage changed={changed} />);
  const input = await screen.findByRole('textbox', { name: '回答模型名称' });
  await user.clear(input); await user.type(input, 'my-model');
  const key = screen.getByLabelText('回答模型 API Key') as HTMLInputElement;
  await user.type(key, 'temporary-secret');
  const form = within(screen.getByRole('heading', { name: '回答模型' }).closest('section')!);
  await user.click(form.getByRole('button', { name: '测试连接' }));
  await screen.findByText('连接成功，当前配置可以正常调用。');
  expect(changed).not.toHaveBeenCalled();
  await user.click(form.getByRole('button', { name: '保存并使用' }));
  await waitFor(() => expect(changed).toHaveBeenCalled());
  expect(key.value).toBe('');
  const request = fetchMock.mock.calls.find(call => call[0].endsWith('/settings/llm') && call[1]?.method === 'PUT');
  expect(JSON.parse(request![1].body as string).api_key).toBe('temporary-secret');
  expect(screen.queryByText('temporary-secret')).toBeNull();
});

it('switches provider inputs without retaining the previous key', async () => {
  const user = userEvent.setup(); render(<SettingsPage changed={changed} />);
  await screen.findByRole('textbox', { name: '回答模型名称' });
  await user.type(screen.getByLabelText('回答模型 API Key'), 'do-not-share');
  await user.selectOptions(screen.getByRole('combobox', { name: '回答模型服务商' }), 'ollama');
  expect(screen.queryByLabelText('回答模型 API Key')).toBeNull();
  expect((screen.getByRole('textbox', { name: '回答模型服务地址' }) as HTMLInputElement).value).toBe('http://localhost:11434');
});

it('uploads multipart data and shows background completion and indexed documents', async () => {
  const user = userEvent.setup(); render(<MemoryRouter><DocumentsPage importOnly changed={changed} /></MemoryRouter>);
  await screen.findByDisplayValue('manuals');
  const file = new File(['测试资料'], '说明.txt', { type: 'text/plain' });
  await user.upload(screen.getByLabelText('选择导入文件'), file);
  await user.click(screen.getByRole('button', { name: '开始导入' }));
  await screen.findByRole('progressbar');
  const request = fetchMock.mock.calls.find(call => call[0].endsWith('/ingestions') && call[1]?.method === 'POST');
  expect(request![1].body).toBeInstanceOf(FormData);
  expect((request![1].body as FormData).get('collection')).toBe('manuals');
  expect(request![1].headers['Content-Type']).toBeUndefined();
  await screen.findByText('已写入 2 个文本块', {}, { timeout: 4000 });
  await user.click(screen.getByRole('tab', { name: '文档列表' }));
  await screen.findByText('说明.txt', { selector: '.document-row strong' });
  expect(screen.queryByRole('button', { name: '移除 说明.txt' })).toBeNull();
  expect(screen.getByRole('link', { name: '返回问答' }).getAttribute('href')).toBe('/');
  expect(changed).toHaveBeenCalled();
});

it('requires confirmation before removing a document', async () => {
  docExists = true;
  const user = userEvent.setup(); render(<MemoryRouter><DocumentsPage changed={changed} /></MemoryRouter>);
  await user.click(screen.getByRole('tab', { name: '文档列表' }));
  await user.click(await screen.findByRole('button', { name: '移除 说明.txt' }));
  expect(fetchMock.mock.calls.some(call => call[1]?.method === 'DELETE')).toBe(false);
  await user.click(screen.getByRole('button', { name: '确认移除' }));
  await waitFor(() => expect(fetchMock.mock.calls.some(call => call[1]?.method === 'DELETE')).toBe(true));
});

it('keeps selected files across tabs and imports into an explicitly chosen new collection', async () => {
  const user = userEvent.setup(); render(<MemoryRouter><DocumentsPage importOnly changed={changed} /></MemoryRouter>);
  await screen.findByDisplayValue('manuals');
  await user.upload(screen.getByLabelText('选择导入文件'), new File(['知识正文'], '资料.txt', { type: 'text/plain' }));
  await user.click(screen.getByRole('tab', { name: '文档列表' }));
  expect(screen.queryByRole('button', { name: '开始导入' })).toBeNull();
  await user.click(screen.getByRole('tab', { name: '文档导入' }));
  expect(screen.getByText('资料.txt')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: '＋ 新建知识库' }));
  await user.type(screen.getByLabelText('新知识库标识'), 'new_manuals');
  expect((screen.getByRole('button', { name: '开始导入' }) as HTMLButtonElement).disabled).toBe(true);
  await user.click(screen.getByRole('button', { name: '使用此知识库' }));
  expect((screen.getByLabelText('导入知识库标识') as HTMLSelectElement).value).toBe('new_manuals');
  await user.click(screen.getByRole('button', { name: '开始导入' }));
  const request = fetchMock.mock.calls.find(call => call[0].endsWith('/ingestions') && call[1]?.method === 'POST');
  expect((request![1].body as FormData).get('collection')).toBe('new_manuals');
});
