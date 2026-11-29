import { useState } from 'react';
import { Download, LoaderCircle } from 'lucide-react';
import { ApiError, errorMessage } from './api';

export async function downloadWord(messageId: number) {
  let response: Response;
  try {
    response = await fetch(`/api/v1/messages/${messageId}/export.docx`);
  } catch {
    throw new ApiError('暂时无法连接服务，请稍后再试。', 'CONNECTION_FAILED');
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(data?.message || 'Word 导出失败，请稍后重试。', data?.code || 'EXPORT_FAILED');
  }
  const blob = await response.blob();
  if (!blob.size || !response.headers.get('Content-Type')?.includes('application/vnd.openxmlformats-officedocument.wordprocessingml.document')) {
    throw new ApiError('没有收到有效的 Word 文件，请稍后重试。', 'EXPORT_INVALID');
  }
  const disposition = response.headers.get('Content-Disposition') || '';
  let filename = `知识问答报告-${messageId}.docx`;
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  if (encoded) {
    try { filename = decodeURIComponent(encoded); } catch { /* Keep the safe fallback. */ }
  }
  filename = filename.replace(/[\x00-\x1f<>:"/\\|?*]/g, '_').slice(0, 160);
  if (!filename.toLowerCase().endsWith('.docx')) filename += '.docx';
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url; anchor.download = filename;
  try {
    document.body.appendChild(anchor);
    anchor.click();
  } finally {
    anchor.remove();
    // Let the browser start its download before releasing the Blob URL.
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export default function WordDownload({ messageId, notify }: { messageId: number; notify: (message: string) => void }) {
  const [busy, setBusy] = useState(false);
  async function download() {
    if (busy) return;
    setBusy(true);
    try {
      await downloadWord(messageId);
      notify('Word 文件已开始下载');
    } catch (e) { notify(errorMessage(e)); } finally { setBusy(false); }
  }
  return <button type="button" className="word-download" disabled={busy} onClick={() => void download()}>
    {busy ? <LoaderCircle size={15} className="spin" /> : <Download size={15} />}{busy ? '正在导出…' : '下载 Word'}
  </button>;
}
