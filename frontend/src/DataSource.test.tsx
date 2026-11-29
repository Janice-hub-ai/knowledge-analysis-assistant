import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DataSourcePage from './DataSource';
import QueryEvidence from './QueryEvidence';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('saves the local password, binds a collection, and clears password after save', async () => {
  const config = { enabled: false, host: '127.0.0.1', port: 3306, database: 'rag_demo_shop', username: 'rag_demo_reader',
    collection: '', allowed_tables: ['orders'], password_configured: false };
  const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => ({ ok: true, json: async () => {
    if (url.endsWith('/collections')) return { items: ['shop_analysis_demo'] };
    if (init.method === 'PUT') return { ...config, collection: 'shop_analysis_demo', enabled: true, password_configured: true };
    return config;
  } }));
  vi.stubGlobal('fetch', fetchMock);
  const user = userEvent.setup();
  render(<DataSourcePage />);
  await user.selectOptions(await screen.findByLabelText('绑定知识库'), 'shop_analysis_demo');
  const input = screen.getByLabelText(/连接密码/);
  await user.type(input, 'unit-password');
  await user.click(screen.getByRole('button', { name: '保存并启用' }));
  expect(await screen.findByText(/数据源已启用/)).toBeTruthy();
  expect((input as HTMLInputElement).value).toBe('');
  const saved = fetchMock.mock.calls.find(([, init]) => init?.method === 'PUT');
  expect(JSON.parse(saved![1]!.body as string)).toMatchObject({ password: 'unit-password', enabled: true, collection: 'shop_analysis_demo' });
});

it('shows actual query results, exact decimals and SQL with a chart', () => {
  render(<QueryEvidence source={{ index: 1, chunk_id: 'sql:1', kind: 'sql', file_name: 'SQL', page: null,
    text_snippet: '', sql: 'SELECT category, net_sales FROM demo', columns: ['category', 'net_sales'],
    rows: [['家居', '123.40'], ['食品', '200.10']], row_count: 2, truncated: false }} />);
  expect(screen.getByLabelText('图表指标')).toBeTruthy();
  expect(screen.getAllByText('123.40').length).toBe(2);
  expect(screen.getByText('SELECT category, net_sales FROM demo')).toBeTruthy();
});

it('does not chart truncated results and distinguishes empty success', () => {
  const { rerender } = render(<QueryEvidence source={{ index: 1, chunk_id: 'sql:1', file_name: 'SQL', page: null,
    text_snippet: '', rows: [['a', 1], ['b', 2]], columns: ['name', 'n'], truncated: true }} />);
  expect(screen.queryByLabelText('图表指标')).toBeNull();
  expect(screen.getByText('结果已截断，不能作为完整分析依据。')).toBeTruthy();
  rerender(<QueryEvidence source={{ index: 1, chunk_id: 'sql:1', file_name: 'SQL', page: null, text_snippet: '', rows: [] }} />);
  expect(screen.getByText('查询成功，没有符合条件的记录。')).toBeTruthy();
});
