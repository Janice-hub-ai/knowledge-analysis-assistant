import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import WordDownload from './WordDownload';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it('downloads the saved answer as Word with its Unicode filename', async () => {
  const notify = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true,
    headers: new Headers({ 'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      'Content-Disposition': "attachment; filename*=UTF-8''" + encodeURIComponent('净销售额报告.docx') }),
    blob: async () => new Blob(['word-file']) })));
  const create = vi.fn(() => 'blob:word');
  const revoke = vi.fn();
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: create });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revoke });
  let filename = '';
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { filename = this.download; });
  render(<WordDownload messageId={27} notify={notify} />);
  await userEvent.click(screen.getByRole('button', { name: '下载 Word' }));
  await waitFor(() => expect(notify).toHaveBeenCalledWith('Word 文件已开始下载'));
  expect(fetch).toHaveBeenCalledWith('/api/v1/messages/27/export.docx');
  expect(filename).toBe('净销售额报告.docx');
  expect(create).toHaveBeenCalledOnce();
});

it('shows an export error without downloading or changing the answer', async () => {
  const notify = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({ message: '这条回答不存在或已被删除。' }) })));
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click');
  render(<WordDownload messageId={27} notify={notify} />);
  await userEvent.click(screen.getByRole('button', { name: '下载 Word' }));
  await waitFor(() => expect(notify).toHaveBeenCalledWith('这条回答不存在或已被删除。'));
  expect(click).not.toHaveBeenCalled();
  expect((screen.getByRole('button', { name: '下载 Word' }) as HTMLButtonElement).disabled).toBe(false);
});
