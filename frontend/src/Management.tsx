import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, BookOpen, CheckCircle2, ChevronDown, FileText, KeyRound,
  LoaderCircle, RefreshCw, Server, Trash2, Upload, X } from 'lucide-react';
import { api, errorMessage, json } from './api';

type Provider = { id: string; label: string; key_configured: boolean; requires_key: boolean;
  defaults: { model?: string; base_url?: string; dimensions?: number } };
type Model = { provider: string; model: string; base_url: string | null; azure_endpoint: string | null;
  api_version: string | null; deployment_name: string | null; temperature?: number; max_tokens?: number;
  dimensions?: number; key_configured: boolean; providers: Provider[] };
export type SettingsData = { llm: Model; embedding: Model; embedding_locked: boolean;
  default_collection: string; collections: string[]; import_busy: boolean };
type Job = { id: string; file_name: string; collection: string; status: string; stage_label: string;
  progress: number; error: string | null; result: { chunk_count: number; image_count: number; skipped: boolean } | null };
type DocumentItem = { id: string; file_name: string; collection: string; chunk_count: number;
  image_count: number; processed_at: string };
const validCollection = (name: string) => /^[A-Za-z0-9][A-Za-z0-9_-]{1,61}[A-Za-z0-9]$/.test(name);

function ErrorNotice({ error }: { error: string }) {
  return error ? <div className="notice" role="alert">{error}</div> : null;
}

function ModelForm({ component, initial, locked, busy, saved }: {
  component: 'llm' | 'embedding'; initial: Model; locked: boolean; busy: boolean; saved: (data: SettingsData) => void;
}) {
  const [value, setValue] = useState(initial);
  const [key, setKey] = useState('');
  const [error, setError] = useState(''); const [message, setMessage] = useState('');
  const [working, setWorking] = useState<'save' | 'test' | null>(null);
  useEffect(() => { setValue(initial); setKey(''); }, [initial]);
  const provider = initial.providers.find(p => p.id === value.provider);
  const disabled = !!working || busy;
  const edit = (name: keyof Model, entry: string | number) => setValue(old => ({ ...old, [name]: entry }));
  const keyConfigured = value.provider === initial.provider ? initial.key_configured : provider?.key_configured;
  function changeProvider(name: string) {
    const defaults = initial.providers.find(p => p.id === name)?.defaults;
    setValue(old => ({ ...old, provider: name, model: defaults?.model || '', base_url: defaults?.base_url || '',
      azure_endpoint: '', deployment_name: '', api_version: '2024-02-15-preview',
      dimensions: defaults?.dimensions || old.dimensions }));
    setKey(''); setError(''); setMessage('');
  }
  function payload() {
    return { provider: value.provider, model: value.model.trim(), base_url: value.base_url || null,
      azure_endpoint: value.azure_endpoint || null, deployment_name: value.deployment_name || null,
      api_version: value.api_version || null, api_key: key || null,
      ...(component === 'llm' ? { temperature: value.temperature, max_tokens: value.max_tokens } : { dimensions: value.dimensions }) };
  }
  async function act(action: 'save' | 'test') {
    if (!value.model.trim()) { setError('请填写模型名称。'); return; }
    setWorking(action); setError(''); setMessage('');
    try {
      if (action === 'save') {
        const data = await api<SettingsData>(`/settings/${component}`, json('PUT', payload()));
        saved(data); setKey(''); setMessage('已保存，后续问答和导入会使用这份设置。');
      } else {
        const result = await api<{ message: string }>(`/settings/${component}/test`, json('POST', payload()));
        setMessage(result.message);
      }
    } catch (e) { setError(errorMessage(e)); }
    finally { setWorking(null); }
  }
  const label = component === 'llm' ? '回答模型' : '向量模型';
  return <section className="settingscard"><div className="settingscard-head"><span className="settings-icon"><Server size={20} /></span>
    <div><h2>{label}</h2><p>{component === 'llm' ? '选择生成回答的服务商与模型，保存后即可使用。' : '将资料转换为可检索的向量，用于文档导入和知识检索。'}</p></div></div>
    {locked && <p className="inline-info"><BookOpen size={16} />已有资料使用当前向量模型。可更新密钥；更换模型需先移除已有资料。回答模型可以自由切换。</p>}
    <form onSubmit={(event: FormEvent) => { event.preventDefault(); void act('save'); }}>
      <div className="formgrid"><label className="formfield"><span>服务商</span><div className="field-select"><select aria-label={`${label}服务商`} value={value.provider}
        disabled={disabled || locked} onChange={e => changeProvider(e.target.value)}>{initial.providers.map(p => <option key={p.id} value={p.id}>{p.label}</option>)}</select><ChevronDown size={15} /></div></label>
        <label className="formfield"><span>模型名称</span><input aria-label={`${label}名称`} value={value.model} required maxLength={200} disabled={disabled || locked}
          placeholder={value.provider === 'ollama' ? '输入本机已下载的模型名' : '输入服务商提供的模型名'} onChange={e => edit('model', e.target.value)} /></label></div>
      {value.provider === 'azure' ? <div className="formgrid"><label className="formfield full"><span>Azure Endpoint</span><input type="url" value={value.azure_endpoint || ''} disabled={disabled || locked} onChange={e => edit('azure_endpoint', e.target.value)} placeholder="https://资源名.openai.azure.com" /></label>
        <label className="formfield"><span>部署名称</span><input value={value.deployment_name || ''} disabled={disabled || locked} onChange={e => edit('deployment_name', e.target.value)} /></label>
        <label className="formfield"><span>API 版本</span><input value={value.api_version || ''} disabled={disabled || locked} onChange={e => edit('api_version', e.target.value)} /></label></div>
        : <label className="formfield"><span>服务地址 · API Base URL</span><input aria-label={`${label}服务地址`} type="url" value={value.base_url || ''} disabled={disabled || locked}
          onChange={e => edit('base_url', e.target.value)} placeholder="https://你的模型服务地址" /><small>使用兼容接口时，选择 OpenAI / 兼容接口并填写对应地址。</small></label>}
      {provider?.requires_key && <label className="formfield"><span className="key-label"><KeyRound size={14} />API Key <em className={keyConfigured ? 'configured' : ''}>{keyConfigured ? '已配置' : '尚未配置'}</em></span>
        <input aria-label={`${label} API Key`} type="password" autoComplete="new-password" value={key} disabled={disabled} onChange={e => setKey(e.target.value)} placeholder="留空保留已有密钥，填写则更新" />
        <small>保存后会清空输入框，页面不会显示已有密钥。</small></label>}
      {component === 'llm' ? <div className="formgrid"><label className="formfield"><span>Temperature</span><input aria-label="Temperature" type="number" min={0} max={2} step={0.1} value={value.temperature ?? 0} disabled={disabled} onChange={e => edit('temperature', Number(e.target.value))} /></label>
        <label className="formfield"><span>最大输出长度 · Tokens</span><input aria-label="最大输出长度" type="number" min={1} max={200000} value={value.max_tokens ?? 4096} disabled={disabled} onChange={e => edit('max_tokens', Number(e.target.value))} /></label></div>
        : <label className="formfield"><span>向量维度</span><input aria-label="向量维度" type="number" min={1} max={10000} value={value.dimensions ?? 1024} disabled={disabled || locked} onChange={e => edit('dimensions', Number(e.target.value))} /></label>}
      <ErrorNotice error={error} />{message && <p className="success-message" role="status"><CheckCircle2 size={16} />{message}</p>}
      <div className="settings-actions"><span>连接测试会实际调用一次模型服务。</span><button className="secondary" type="button" disabled={disabled} onClick={() => void act('test')}>{working === 'test' && <LoaderCircle size={15} className="spin" />}测试连接</button>
        <button className="newchat" disabled={disabled}>{working === 'save' && <LoaderCircle size={15} className="spin" />}保存并使用</button></div>
    </form>
  </section>;
}

export function SettingsPage({ changed }: { changed: (data?: SettingsData) => void }) {
  const [data, setData] = useState<SettingsData | null>(null);
  const [error, setError] = useState(''); const [tick, setTick] = useState(0);
  const [collection, setCollection] = useState(''); const [saving, setSaving] = useState(false);
  useEffect(() => {
    const controller = new AbortController(); setError('');
    api<SettingsData>('/settings', { signal: controller.signal }).then(value => { setData(value); setCollection(value.default_collection); })
      .catch(e => { if (!controller.signal.aborted) setError(errorMessage(e)); });
    return () => controller.abort();
  }, [tick]);
  function saved(value: SettingsData) { setData(value); changed(value); }
  async function saveKnowledge(event: FormEvent) {
    event.preventDefault(); setSaving(true); setError('');
    try { saved(await api<SettingsData>('/settings/knowledge', json('PUT', { collection_name: collection.trim() }))); }
    catch (e) { setError(errorMessage(e)); } finally { setSaving(false); }
  }
  return <section className="listing management-page"><div className="listhead"><div><p className="eyebrow">让助手适合你的工作</p><h1>模型与服务</h1><p className="sub">配置回答模型、向量模型与默认知识库。</p></div><button className="icon" aria-label="刷新模型设置" onClick={() => setTick(x => x + 1)}><RefreshCw size={19} /></button></div>
    <ErrorNotice error={error} />{!data && !error && <p className="loading"><LoaderCircle className="spin" size={18} />正在读取模型设置…</p>}
    {data && <div className="settings-stack">{data.import_busy && <p className="inline-info">资料正在导入，完成后可修改或测试模型设置。</p>}
      <ModelForm component="llm" initial={data.llm} locked={false} busy={data.import_busy} saved={saved} />
      <ModelForm component="embedding" initial={data.embedding} locked={data.embedding_locked} busy={data.import_busy} saved={saved} />
      <section className="settingscard"><div className="settingscard-head"><span className="settings-icon"><BookOpen size={20} /></span><div><h2>默认知识库</h2><p>新对话和文档导入优先选择此知识库。</p></div></div>
        <form onSubmit={saveKnowledge}><label className="formfield"><span>知识库标识</span><input aria-label="默认知识库标识" value={collection} onChange={e => setCollection(e.target.value)} required pattern="[A-Za-z0-9][A-Za-z0-9_-]{1,61}[A-Za-z0-9]" />
          <small>3–63 位字母、数字、下划线或短横线，以字母数字开头和结尾。</small></label><div className="settings-actions"><button className="newchat" disabled={saving || data.import_busy}>保存默认知识库</button></div></form>
      </section></div>}
  </section>;
}

export function DocumentsPage({ changed, importOnly = false }: { changed: (data?: SettingsData) => void; importOnly?: boolean }) {
  const [collections, setCollections] = useState<string[]>([]); const [collection, setCollection] = useState('');
  const [files, setFiles] = useState<File[]>([]); const [jobs, setJobs] = useState<Job[]>([]);
  const [tab, setTab] = useState<'import' | 'documents'>('import');
  const [creating, setCreating] = useState(false); const [newCollection, setNewCollection] = useState('');
  const [docs, setDocs] = useState<DocumentItem[]>([]); const [docTick, setDocTick] = useState(0);
  const [error, setError] = useState(''); const [uploading, setUploading] = useState(false);
  const [docError, setDocError] = useState(''); const [loadingDocs, setLoadingDocs] = useState(false);
  const [deleting, setDeleting] = useState<DocumentItem | null>(null); const [removing, setRemoving] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null); const fileInput = useRef<HTMLInputElement>(null);
  const completed = useRef(new Set<string>());
  const changedRef = useRef(changed); changedRef.current = changed;
  const reloadCatalog = useCallback(async () => {
    const value = await api<SettingsData>('/settings');
    setCollections(value.collections); setCollection(old => old || value.default_collection);
  }, []);
  useEffect(() => { void reloadCatalog().catch(e => setError(errorMessage(e))); }, [reloadCatalog]);
  useEffect(() => {
    const controller = new AbortController(); let fetching = false;
    async function refresh() {
      if (fetching) return; fetching = true;
      try {
        const value = await api<{ items: Job[] }>('/ingestions', { signal: controller.signal });
        if (controller.signal.aborted) return;
        setJobs(value.items);
        let updated = false;
        for (const job of value.items) if (job.status === 'succeeded' && !completed.current.has(job.id)) {
          completed.current.add(job.id); updated = true;
        }
        if (updated) { setDocTick(x => x + 1); changedRef.current(); void reloadCatalog().catch(() => {}); }
      } catch (e) { if (!controller.signal.aborted) setError(errorMessage(e)); }
      finally { fetching = false; }
    }
    void refresh(); const timer = setInterval(() => void refresh(), 1500);
    return () => { clearInterval(timer); controller.abort(); };
  }, [reloadCatalog]);
  useEffect(() => {
    const controller = new AbortController(); setDocError('');
    if (!validCollection(collection.trim())) { setDocs([]); setLoadingDocs(false); return () => controller.abort(); }
    setLoadingDocs(true);
    const timer = setTimeout(() => api<{ items: DocumentItem[] }>(`/documents?collection=${encodeURIComponent(collection.trim())}`, { signal: controller.signal })
      .then(value => setDocs(value.items)).catch(e => { if (!controller.signal.aborted) setDocError(errorMessage(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoadingDocs(false); }), 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [collection, docTick]);
  useEffect(() => { if (deleting) dialog.current?.showModal(); }, [deleting]);
  function chooseFiles(entries: File[]) {
    const invalid = entries.find(file => !/\.(pdf|txt|md|docx)$/i.test(file.name) || file.size > 30 * 1024 * 1024 || file.size === 0);
    if (invalid) { setError(`${invalid.name}：请选择非空的 PDF、TXT、MD 或 DOCX，每个文件最多 30 MB。`); return; }
    if (entries.length > 10) { setError('每次最多选择 10 个文件。'); return; }
    setFiles(entries); setError('');
  }
  async function upload(event: FormEvent) {
    event.preventDefault(); setUploading(true); setError(''); const failed: File[] = [];
    for (const file of files) {
      try {
        const body = new FormData(); body.append('file', file); body.append('collection', collection.trim());
        const job = await api<Job>('/ingestions', { method: 'POST', body });
        setJobs(old => [job, ...old.filter(item => item.id !== job.id)]);
      } catch (e) { failed.push(file); setError(errorMessage(e)); }
    }
    setFiles(failed); if (fileInput.current) fileInput.current.value = ''; setUploading(false);
  }
  async function remove() {
    if (!deleting) return;
    setRemoving(true);
    try {
      await api(`/documents/${deleting.id}?collection=${encodeURIComponent(deleting.collection)}`, { method: 'DELETE' });
      setDeleting(null); setDocTick(x => x + 1); changed(); void reloadCatalog();
    } catch (e) { setDocError(errorMessage(e)); } finally { setRemoving(false); }
  }
  return <section className="listing management-page"><div className="listhead"><div><p className="eyebrow">把资料变成可用的知识</p><h1>知识库管理</h1><p className="sub">导入并查看知识库资料，让每次提问都有据可查。</p></div>{importOnly && <Link className="secondary" to="/">返回问答</Link>}</div>
    <div className="knowledge-tabs" role="tablist" aria-label="知识库功能" onKeyDown={event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 'import' : event.key === 'End' ? 'documents' : tab === 'import' ? 'documents' : 'import';
      setTab(next); document.getElementById(`knowledge-${next}-tab`)?.focus();
    }}>
      <button role="tab" id="knowledge-import-tab" aria-controls="knowledge-import-panel" aria-selected={tab === 'import'} tabIndex={tab === 'import' ? 0 : -1} onClick={() => setTab('import')}>文档导入</button>
      <button role="tab" id="knowledge-documents-tab" aria-controls="knowledge-documents-panel" aria-selected={tab === 'documents'} tabIndex={tab === 'documents' ? 0 : -1} onClick={() => setTab('documents')}>文档列表</button>
    </div>
    <section className="settingscard collection-picker"><div className="collection-picker-row"><label className="formfield"><span>选择目标知识库</span>
      <select aria-label="导入知识库标识" value={collection} disabled={uploading} onChange={e => setCollection(e.target.value)}>
        {!collection && <option value="">请选择知识库</option>}{[...new Set([...collections, collection].filter(Boolean))].map(name => <option key={name} value={name}>{name}</option>)}
      </select></label><button type="button" className="knowledge-create" disabled={uploading} onClick={() => { setCreating(true); setNewCollection(''); }}>＋ 新建知识库</button></div>
      {collection && !collections.includes(collection) && <p className="collection-hint">此知识库将在首次文档导入成功后创建。</p>}
      {creating && <div className="new-collection"><label className="formfield"><span>新知识库标识</span><input aria-label="新知识库标识" value={newCollection} maxLength={63} autoFocus disabled={uploading} onChange={e => setNewCollection(e.target.value)} placeholder="例如 product_manuals" /><small>3–63 位字母、数字、下划线或短横线，以字母数字开头和结尾。</small></label>
        <div className="collection-create-actions"><button type="button" className="secondary" onClick={() => setCreating(false)}>取消</button><button type="button" className="newchat" disabled={!validCollection(newCollection.trim()) || uploading} onClick={() => { setCollection(newCollection.trim()); setCreating(false); setTab('import'); }}>使用此知识库</button></div></div>}
    </section>
    <section role="tabpanel" id="knowledge-import-panel" aria-labelledby="knowledge-import-tab" hidden={tab !== 'import'}>
    <section className="settingscard"><form onSubmit={upload}>
      <div className={'upload-area ' + (uploading ? 'disabled' : '')} onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); if (!uploading) chooseFiles(Array.from(e.dataTransfer.files)); }}>
        <Upload size={29} /><strong>将文档拖到这里，或选择文件</strong><span>PDF、TXT、Markdown、DOCX · 每个文件最多 30 MB</span>
        <label className="secondary file-picker">选择文件<input ref={fileInput} aria-label="选择导入文件" type="file" accept=".pdf,.txt,.md,.docx" multiple disabled={uploading} onChange={e => chooseFiles(Array.from(e.target.files || []))} /></label></div>
      {files.length > 0 && <div className="selected-files">{files.map((file, i) => <span key={`${file.name}-${i}`}><FileText size={14} />{file.name}<small>{(file.size / 1024).toFixed(1)} KB</small></span>)}</div>}
      <ErrorNotice error={error} /><div className="settings-actions"><span>导入在后台处理，离开此页面仍会继续。</span><button className="newchat" disabled={!files.length || uploading || creating || !validCollection(collection.trim())}>
        {uploading ? <LoaderCircle size={16} className="spin" /> : <Upload size={16} />}{uploading ? '正在上传…' : '开始导入'}</button></div></form></section>
    {jobs.length > 0 && <section className="management-section"><h2>导入进度</h2><div className="job-list">{jobs.map(job => <div className="job" key={job.id}>
      <div className="job-icon">{job.status === 'succeeded' ? <CheckCircle2 size={18} /> : job.status === 'failed' ? <AlertCircle size={18} /> : <LoaderCircle size={18} className="spin" />}</div>
      <div className="job-main"><strong>{job.file_name}</strong><span>{job.collection} · {job.status === 'failed' ? '导入失败' : job.stage_label}</span>
        {(job.status === 'queued' || job.status === 'running') && <progress aria-label={`${job.file_name}导入进度`} max={100} value={job.progress} />}
        {job.error && <p className="job-error">{job.error}</p>}{job.result && <p>{job.result.skipped ? '文档已在此知识库中，无需重复导入。' : `已写入 ${job.result.chunk_count} 个文本块`}</p>}</div>
    </div>)}</div></section>}
    </section>
    <section role="tabpanel" id="knowledge-documents-panel" aria-labelledby="knowledge-documents-tab" hidden={tab !== 'documents'}>
    <section className="settingscard"><div className="section-heading"><h2>已入库文档 <span className="document-count">{docs.length}</span></h2><button className="icon" aria-label="刷新文档列表" onClick={() => setDocTick(x => x + 1)}><RefreshCw size={17} /></button></div>
      <ErrorNotice error={docError} />{loadingDocs ? <p className="loading"><LoaderCircle size={17} className="spin" />正在读取文档…</p> : docs.length ? <div className="document-table-wrap"><table className="document-table"><thead><tr><th>文档名称</th><th>状态</th><th>文本分块</th><th>图片</th><th>导入时间</th>{!importOnly && <th>操作</th>}</tr></thead><tbody>{docs.map(doc => <tr className="document-row" key={doc.id}>
        <td><div className="document-name"><FileText size={17} /><strong>{doc.file_name}</strong></div></td><td><span className="document-status">已入库</span></td><td>{doc.chunk_count}</td><td>{doc.image_count}</td><td>{doc.processed_at ? new Date(doc.processed_at).toLocaleDateString() : '未记录'}</td>
        {!importOnly && <td><button className="icon danger" aria-label={`移除 ${doc.file_name}`} onClick={() => setDeleting(doc)}><Trash2 size={17} /></button></td>}</tr>)}</tbody></table></div> : <div className="documents-empty"><BookOpen size={24} /><p>此知识库还没有文档。</p><button className="secondary" onClick={() => setTab('import')}>导入第一份文档</button></div>}
    </section>
    </section>
    {deleting && <dialog className="modal" ref={dialog} onCancel={event => { event.preventDefault(); if (!removing) setDeleting(null); }}><div className="modalhead"><h3>移除这份文档？</h3><button className="icon" aria-label="取消移除文档" disabled={removing} onClick={() => setDeleting(null)}><X size={17} /></button></div>
      <p>将从“{deleting.collection}”中移除“{deleting.file_name}”及其索引。已有对话仍保留，但后续提问将不再检索这份资料。</p><div className="modalactions"><button className="secondary" disabled={removing} onClick={() => setDeleting(null)}>取消</button><button className="deletebutton" disabled={removing} onClick={() => void remove()}>确认移除</button></div></dialog>}
  </section>;
}
