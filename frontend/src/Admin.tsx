import { useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { Link, NavLink, useLocation, useSearchParams } from 'react-router-dom';
import { Activity, ArrowLeft, CheckCircle2, ClipboardCopy, Database, Download, FileText,
  FlaskConical, Image, LayoutDashboard, LoaderCircle, RefreshCw, Search, Trash2, Upload, X } from 'lucide-react';
import { api, errorMessage, json } from './api';
import type { Page } from './api';
import './admin.css';

const NAV = [
  ['/admin', '系统概览', LayoutDashboard], ['/admin/data', '数据浏览', Database],
  ['/admin/ingestions', '导入记录', Upload], ['/admin/queries', '检索记录', Activity],
  ['/admin/evaluations', '评估面板', FlaskConical],
] as const;
const STAGES: Record<string, string> = { initialization: '初始化', query_processing: '问题处理',
  dense_retrieval: '语义检索', sparse_retrieval: '关键词检索', fusion: '结果融合', rerank: '检索重排',
  integrity: '完整性检查', load: '读取文档', split: '切分正文', transform: '整理资料', embed: '生成向量', upsert: '写入知识库' };
const METRICS: Record<string, string> = { hit_rate: '命中率', mrr: 'MRR', faithfulness: '回答忠实度',
  answer_relevancy: '答案相关性', context_precision: '上下文准确率' };
const STATUS: Record<string, string> = { queued: '等待中', running: '进行中', succeeded: '已完成', failed: '失败' };
const when = (value?: string) => value ? new Date(value).toLocaleString() : '未记录';
const ms = (value?: number) => `${Math.round(value || 0).toLocaleString()} ms`;
type ObjectValue = Record<string, unknown>;
type Metrics = Record<string, number | null>;
type Doc = { id: string; file_name: string; chunk_count: number; image_count: number; processed_at: string };
type TraceRow = { id: string; name: string; collection: string; created_at: string; elapsed_ms: number; status: string; source: string; stages: number };
type Trace = { trace_id: string; trace_type: string; started_at: string; total_elapsed_ms?: number; elapsed_ms?: number;
  metadata: ObjectValue; stages: { stage: string; elapsed_ms?: number; data: ObjectValue }[] };
type Report = { evaluator_name: string; query_count: number; total_elapsed_ms: number; aggregate_metrics: Metrics;
  query_results: { query: string; elapsed_ms: number; metrics: Metrics; retrieved_chunk_ids: string[]; generated_answer?: string }[] };
type EvalJob = { id: string; name: string; collection: string; backend: string; created_at: string; updated_at: string;
  status: string; completed: number; total: number; error?: string; aggregate_metrics: Metrics; report?: Report | null };

function useRemote<T>(path: string | null, tick = 0, poll = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState(''); const [loading, setLoading] = useState(false);
  useEffect(() => {
    setData(null); setError(''); setLoading(!!path);
    if (!path) return;
    const controller = new AbortController(); let fetching = false;
    const load = async () => {
      if (fetching) return; fetching = true;
      try {
        const result = await api<T>(path, { signal: controller.signal });
        if (!controller.signal.aborted) { setData(result); setError(''); }
      } catch (e) { if (!controller.signal.aborted) setError(errorMessage(e)); }
      finally { fetching = false; if (!controller.signal.aborted) setLoading(false); }
    };
    void load(); const timer = poll ? setInterval(() => void load(), poll) : undefined;
    return () => { controller.abort(); clearInterval(timer); };
  }, [path, tick, poll]);
  return { data, error, loading };
}
function Notice({ value }: { value?: string }) { return value ? <div className="notice" role="alert">{value}</div> : null; }
function Loading() { return <p className="admin-loading" role="status"><LoaderCircle className="spin" size={18} />正在读取…</p>; }
function Empty({ children }: { children: ReactNode }) { return <div className="admin-empty"><FileText size={28} /><p>{children}</p></div>; }
function Badge({ status }: { status: string }) { return <span className={`status-badge ${status}`}>{STATUS[status] || status}</span>; }
function MetricsView({ metrics }: { metrics: Metrics }) {
  return <div className="metric-grid">{Object.entries(metrics).map(([key, value]) => <div className="metric" key={key}>
    <span>{METRICS[key] || key}</span><b>{typeof value === 'number' && Number.isFinite(value) ? value.toFixed(4) : '无有效分数'}</b></div>)}</div>;
}
function Pager({ page, total, change, limit = 20 }: { page: number; total: number; change: (p: number) => void; limit?: number }) {
  return total > limit ? <div className="admin-pager"><span>共 {total} 条</span><button className="secondary" disabled={page <= 1} onClick={() => change(page - 1)}>上一页</button>
    <span>{page} / {Math.ceil(total / limit)}</span><button className="secondary" disabled={page * limit >= total} onClick={() => change(page + 1)}>下一页</button></div> : null;
}
function JsonDetails({ value, title = '查看详细数据' }: { value: unknown; title?: string }) {
  return <details className="json-detail"><summary>{title}</summary><pre>{JSON.stringify(value, null, 2)}</pre></details>;
}
function download(value: unknown, name: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json;charset=utf-8' }));
  const link = document.createElement('a'); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function Administration({ changed }: { changed: () => void }) {
  const { pathname } = useLocation();
  return <div className="listing admin-page"><div className="admin-mast"><span className="eyebrow">知问 · 管理工作台</span>
    <h1>让知识有序，让回答可查</h1><p>管理知识资料，查看处理过程，持续验证问答效果。</p></div>
    <nav className="admin-tabs" aria-label="管理功能">{NAV.map(([path, label, Icon]) => <NavLink end key={path} to={path}><Icon size={16} />{label}</NavLink>)}</nav>
    {pathname === '/admin/data' ? <DataBrowser /> : pathname === '/admin/ingestions' ? <TracePage kind="ingestion" />
      : pathname === '/admin/queries' ? <TracePage kind="query" /> : pathname === '/admin/evaluations' ? <Evaluations /> : <Overview changed={changed} />}
  </div>;
}

function Overview({ changed }: { changed: () => void }) {
  const [tick, setTick] = useState(0);
  const remote = useRemote<{ collections: { name: string; documents: number; chunks: number; images: number }[];
    components: { name: string; provider: string; model: string; extra: ObjectValue }[]; traces: { query: number; ingestion: number };
    import_busy: boolean; evaluation_busy: boolean }>('/admin/overview', tick);
  const prompt = useRemote<{ system_prompt: string; default_prompt: string }>('/admin/prompt');
  const [text, setText] = useState(''); const [message, setMessage] = useState(''); const [error, setError] = useState('');
  const [working, setWorking] = useState(false); const [confirm, setConfirm] = useState(false); const [confirmation, setConfirmation] = useState('');
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (prompt.data) setText(prompt.data.system_prompt); }, [prompt.data]);
  useEffect(() => { if (confirm) dialog.current?.showModal(); }, [confirm]);
  async function save(event: FormEvent) {
    event.preventDefault(); setWorking(true); setError(''); setMessage('');
    try { await api('/admin/prompt', json('PUT', { system_prompt: text })); setMessage('提示词已保存，后续回答将使用新设置。'); }
    catch (e) { setError(errorMessage(e)); } finally { setWorking(false); }
  }
  async function reset() {
    setWorking(true); setError('');
    try {
      await api('/admin/reset', json('POST', { confirmation })); setConfirm(false); setConfirmation('');
      setTick(t => t + 1); changed(); setMessage('全部知识库、索引、图片和追踪记录已清空。');
    } catch (e) { setError(errorMessage(e)); } finally { setWorking(false); }
  }
  const data = remote.data;
  return <><div className="admin-section-head"><div><h2>系统概览</h2><p>当前知识库与服务配置</p></div><button className="secondary" onClick={() => setTick(t => t + 1)}><RefreshCw size={15} />刷新</button></div>
    <Notice value={remote.error} />{remote.loading && <Loading />}
    {data && <><div className="metric-grid overview-metrics">{[
      ['知识库', data.collections.length], ['文档', data.collections.reduce((n, c) => n + c.documents, 0)],
      ['文本分块', data.collections.reduce((n, c) => n + c.chunks, 0)], ['检索记录', data.traces.query],
    ].map(([name, number]) => <div className="metric" key={name}><span>{name}</span><b>{Number(number).toLocaleString()}</b></div>)}</div>
      <div className="admin-quick"><Link to="/documents"><Upload />导入与管理资料</Link><Link to="/settings"><Database />选择模型与服务</Link><Link to="/admin/evaluations"><FlaskConical />验证问答效果</Link></div>
      {(data.import_busy || data.evaluation_busy) && <p className="inline-info">{data.import_busy ? '正在导入资料' : '正在运行评估'}，完成前暂不可清空或修改知识库。</p>}
      <section className="settingscard"><h2>知识库概况</h2>{data.collections.length ? <div className="table-scroll"><table><thead><tr><th>知识库</th><th>文档</th><th>分块</th><th>图片</th></tr></thead><tbody>
        {data.collections.map(c => <tr key={c.name}><td><Link to={`/admin/data?collection=${encodeURIComponent(c.name)}`}>{c.name}</Link></td><td>{c.documents}</td><td>{c.chunks}</td><td>{c.images}</td></tr>)}</tbody></table></div> : <Empty>还没有知识库，<Link to="/documents">先导入资料</Link>。</Empty>}</section>
      <h2 className="standalone-title">已接入的能力</h2><div className="component-grid">{data.components.map(c => <section className="component-card" key={c.name}><span>{c.name}</span><strong>{c.model === '-' ? c.provider : c.model}</strong><small>{c.provider}</small>
        <JsonDetails value={c.extra} title="配置摘要" /></section>)}</div></>}
    <section className="settingscard"><h2>问答提示词</h2><p>约束回答方式和表达风格。设置保存在服务器，下一轮问答生效。</p><Notice value={prompt.error} />
      {prompt.loading ? <Loading /> : prompt.data && <form onSubmit={save}><label className="formfield"><span>系统提示词</span><textarea className="prompt-input" value={text} maxLength={20000} onChange={e => setText(e.target.value)} /></label>
        <div className="admin-toolbar"><button className="newchat" disabled={working || !text.trim()}>保存提示词</button><button className="secondary" type="button" disabled={working} onClick={() => setText(prompt.data!.default_prompt)}>填入默认提示词</button></div></form>}
      <Notice value={error} />{message && <p className="success-note" role="status"><CheckCircle2 size={16} />{message}</p>}</section>
    <section className="settingscard danger-zone"><div><h2>数据清理</h2><p>移除全部知识库、向量与关键词索引、提取图片、导入去重信息和追踪日志。对话、收藏、模型配置和评估历史保留。上传的原文件保留。</p></div>
      <button className="secondary danger" onClick={() => { setConfirm(true); setConfirmation(''); setError(''); }} disabled={working || data?.import_busy || data?.evaluation_busy}><Trash2 size={16} />清空全部知识库</button></section>
    {confirm && <dialog ref={dialog} className="modal" onCancel={e => { if (working) e.preventDefault(); else setConfirm(false); }}><div className="modalhead"><h2>清空全部知识库</h2><button className="icon" aria-label="关闭确认" disabled={working} onClick={() => setConfirm(false)}><X /></button></div>
      <p>此操作无法撤销，将删除全部资料索引、提取图片和追踪记录。对话与收藏保留，但其引用资料将不可检索。</p>
      <label className="formfield"><span>请输入“清空全部知识库”确认</span><input autoFocus value={confirmation} onChange={e => setConfirmation(e.target.value)} /></label><Notice value={error} />
      <div className="modalactions"><button className="secondary" disabled={working} onClick={() => setConfirm(false)}>取消</button><button className="deletebutton" disabled={working || confirmation !== '清空全部知识库'} onClick={() => void reset()}>{working ? '正在清理…' : '确认清空'}</button></div></dialog>}
  </>;
}

function DataBrowser() {
  const [params, setParams] = useSearchParams();
  const catalog = useRemote<{ collections: string[]; default_collection: string }>('/settings');
  const collection = params.get('collection') || (catalog.data?.collections.includes(catalog.data.default_collection) ? catalog.data.default_collection : catalog.data?.collections[0]) || '';
  const docId = params.get('document') || '';
  const [search, setSearch] = useState(''); const [query, setQuery] = useState(''); const [page, setPage] = useState(1);
  const [tick, setTick] = useState(0); const [copied, setCopied] = useState('');
  const docs = useRemote<{ items: Doc[] }>(collection ? `/documents?collection=${encodeURIComponent(collection)}` : null, tick);
  const prefix = collection && docId ? `/admin/documents/${encodeURIComponent(docId)}` : '';
  const chunks = useRemote<Page<{ id: string; text: string; metadata: ObjectValue }>>(prefix ? `${prefix}/chunks?collection=${encodeURIComponent(collection)}&page=${page}&q=${encodeURIComponent(query)}` : null, tick);
  const images = useRemote<{ items: { id: string; page: number | null; url: string }[] }>(prefix ? `${prefix}/images?collection=${encodeURIComponent(collection)}` : null, tick);
  const doc = docs.data?.items.find(d => d.id === docId);
  useEffect(() => { setPage(1); setSearch(''); setQuery(''); }, [docId, collection]);
  function selectCollection(value: string) { setParams({ collection: value }); }
  async function copy(id: string) { try { await navigator.clipboard.writeText(id); setCopied(id); } catch { setCopied('复制失败，请选中编号手动复制。'); } }
  return <><div className="admin-section-head"><div><h2>数据浏览</h2><p>查看原始分块、元数据和提取图片，核对检索依据。</p></div><button className="secondary" onClick={() => setTick(t => t + 1)}><RefreshCw size={15} />刷新</button></div>
    <Notice value={catalog.error || docs.error} />
    <div className="admin-toolbar"><label className="formfield"><span>知识库</span><select aria-label="浏览知识库" value={collection} onChange={e => selectCollection(e.target.value)}><option value="" disabled>请选择知识库</option>{catalog.data?.collections.map(c => <option key={c}>{c}</option>)}</select></label><Link className="secondary" to="/documents"><Upload size={16} />导入 / 删除文档</Link></div>
    {(catalog.loading || docs.loading) && <Loading />}
    {!collection && !catalog.loading && <Empty>还没有知识库，<Link to="/documents">导入第一份资料</Link>。</Empty>}
    {collection && !docId && docs.data && (docs.data.items.length ? <div className="admin-doc-grid">{docs.data.items.map(d => <button className="admin-doc" key={d.id} onClick={() => setParams({ collection, document: d.id })}>
      <FileText size={22} /><strong>{d.file_name}</strong><span>{d.chunk_count} 个分块 · {d.image_count} 张图片</span><small>{when(d.processed_at)}</small></button>)}</div> : <Empty>这个知识库还没有资料。</Empty>)}
    {docId && <><button className="backlink" onClick={() => setParams({ collection })}><ArrowLeft size={15} />返回文档列表</button><section className="settingscard"><h2>{doc?.file_name || '文档内容'}</h2><p className="muted">文档标识：<code className="break-word">{docId}</code></p>
      <form className="admin-toolbar" onSubmit={e => { e.preventDefault(); setPage(1); setQuery(search); }}><label className="admin-search"><Search size={16} /><input aria-label="搜索分块" placeholder="搜索正文或分块编号" value={search} onChange={e => setSearch(e.target.value)} /></label><button className="secondary">搜索分块</button></form>
      <Notice value={chunks.error} />{chunks.loading && <Loading />}{chunks.data && <><p className="muted">共 {chunks.data.total} 个分块。可复制编号作为检索评估的预期结果。</p>
        {chunks.data.items.map((c, i) => <details className="chunk-card" key={c.id} open={i === 0}><summary><span>分块 {(page - 1) * 20 + i + 1}</span><code>{c.id}</code></summary>
          <div className="chunk-body"><button className="backlink" onClick={() => void copy(c.id)}><ClipboardCopy size={14} />{copied === c.id ? '已复制编号' : '复制分块编号'}</button><pre>{c.text}</pre><JsonDetails value={c.metadata} title="元数据" /></div></details>)}
        {!chunks.data.items.length && <Empty>没有匹配的分块。</Empty>}<Pager page={page} total={chunks.data.total} change={setPage} /></>}
      <h3><Image size={17} />提取图片</h3><Notice value={images.error} />{images.loading && <Loading />}{images.data && (images.data.items.length ? <div className="image-grid">{images.data.items.map(image => <figure key={image.id}><img src={image.url} alt={`文档提取图片 ${image.id}`} loading="lazy" /><figcaption>{image.page != null ? `第 ${image.page} 页 · ` : ''}{image.id}</figcaption></figure>)}</div> : <p className="muted">此文档没有提取图片。</p>)}</section></>}
  </>;
}

function TracePage({ kind }: { kind: 'query' | 'ingestion' }) {
  const [params, setParams] = useSearchParams(); const ident = params.get('trace');
  const [search, setSearch] = useState(''); const [query, setQuery] = useState(''); const [collection, setCollection] = useState('');
  const [page, setPage] = useState(1); const [tick, setTick] = useState(0);
  const catalog = useRemote<{ collections: string[] }>('/settings');
  const rows = useRemote<Page<TraceRow>>(`/admin/traces?kind=${kind}&page=${page}&q=${encodeURIComponent(query)}&collection=${encodeURIComponent(collection)}`, tick);
  const detail = useRemote<Trace>(ident ? `/admin/traces/${encodeURIComponent(ident)}` : null, tick);
  const jobs = useRemote<{ items: { id: string; file_name: string; collection: string; status: string; stage_label: string; progress: number; error?: string; created_at: string }[] }>(kind === 'ingestion' ? '/ingestions' : null, tick, kind === 'ingestion' ? 2500 : 0);
  return <><div className="admin-section-head"><div><h2>{kind === 'query' ? '检索记录' : '导入记录'}</h2><p>{kind === 'query' ? '核对语义检索、关键词检索、融合与重排的真实执行过程。' : '查看上传任务状态和各导入阶段的实际处理数据。'}</p></div><button className="secondary" onClick={() => setTick(t => t + 1)}><RefreshCw size={15} />刷新</button></div>
    {ident ? <><button className="backlink" onClick={() => setParams({})}><ArrowLeft size={15} />返回记录列表</button><Notice value={detail.error} />{detail.loading && <Loading />}{detail.data && <TraceDetail trace={detail.data} />}</> : <>
      {kind === 'ingestion' && <section className="settingscard"><h2>最近上传任务</h2><Notice value={jobs.error} />{jobs.loading && <Loading />}{jobs.data && (jobs.data.items.length ? <div className="job-list">{jobs.data.items.map(j => <div className="admin-job" key={j.id}>
        <div><strong>{j.file_name}</strong><small>{j.collection} · {when(j.created_at)}</small></div><span>{j.stage_label}</span><Badge status={j.status} />{['running', 'queued'].includes(j.status) && <progress value={j.progress} max={100} aria-label={`${j.file_name}导入进度`} />}{j.error && <p className="notice">{j.error}</p>}</div>)}</div> : <p className="muted">暂无上传任务。<Link to="/documents">导入资料</Link></p>)}</section>}
      <form className="admin-toolbar" onSubmit={e => { e.preventDefault(); setQuery(search); setPage(1); }}><label className="admin-search"><Search size={16} /><input aria-label="搜索追踪记录" value={search} onChange={e => setSearch(e.target.value)} placeholder={kind === 'query' ? '搜索问题或追踪编号' : '搜索文件名或追踪编号'} /></label>
        <select aria-label="追踪知识库" value={collection} onChange={e => { setCollection(e.target.value); setPage(1); }}><option value="">所有知识库</option>{catalog.data?.collections.map(c => <option key={c}>{c}</option>)}</select><button className="secondary">搜索</button></form>
      <Notice value={rows.error || catalog.error} />{rows.loading && <Loading />}{rows.data && (rows.data.items.length ? <section className="settingscard trace-list">{rows.data.items.map(row => <button key={row.id} className="trace-row" onClick={() => setParams({ trace: row.id })}>
        <div><strong>{row.name || '未记录名称'}</strong><small>{row.collection} · {when(row.created_at)}</small></div><span>{row.stages} 个阶段</span><span>{ms(row.elapsed_ms)}</span><Badge status={row.status} /></button>)}<Pager page={page} total={rows.data.total} change={setPage} /></section> : <Empty>暂无{kind === 'query' ? '检索' : '导入'}追踪记录，完成一次{kind === 'query' ? '问答' : '资料导入'}后会出现在这里。</Empty>)}
    </>}
  </>;
}

function TraceDetail({ trace }: { trace: Trace }) {
  const total = trace.total_elapsed_ms || trace.elapsed_ms || 0;
  const stages = trace.stages || [];
  const scale = Math.max(1, ...stages.map(s => s.elapsed_ms || 0));
  return <><section className="settingscard"><div className="admin-section-head"><div><h2>{trace.trace_type === 'query' ? String(trace.metadata.query || '检索详情') : String(trace.metadata.source_path || trace.metadata.file_path || '导入详情')}</h2><p>{when(trace.started_at)} · {ms(total)}</p></div><Badge status={trace.metadata.error ? 'failed' : 'succeeded'} /></div>
    <p className="muted break-word">追踪编号：{trace.trace_id}</p><Notice value={trace.metadata.error ? String(trace.metadata.error) : ''} />
    {trace.trace_type === 'query' && <Link className="secondary" to={`/admin/evaluations?trace=${encodeURIComponent(trace.trace_id)}`}><FlaskConical size={16} />用此问题创建评估</Link>}
    <div className="timing-chart" aria-label="阶段耗时">{stages.map((s, i) => <div className="timing-row" key={i}><span>{STAGES[s.stage] || s.stage}</span><div><i style={{ width: `${Math.max(1, (s.elapsed_ms || 0) / scale * 100)}%` }} /></div><small>{s.elapsed_ms == null ? '未记录' : ms(s.elapsed_ms)}</small></div>)}</div>
    <JsonDetails value={trace.metadata} title="请求信息与最终检索结果" /></section>
    <h2 className="standalone-title">阶段详情</h2>{stages.map((s, i) => <details className="settingscard stage-card" key={`${trace.trace_id}-${i}`} open={i === 0}><summary><span>{STAGES[s.stage] || s.stage}</span><small>{s.elapsed_ms == null ? '未记录耗时' : ms(s.elapsed_ms)}</small></summary><StageData value={s.data} /></details>)}
  </>;
}

function StageData({ value, depth = 0 }: { value: unknown; depth?: number }) {
  if (value == null) return <span className="muted">未记录</span>;
  if (depth > 4) return <JsonDetails value={value} />;
  if (Array.isArray(value)) {
    if (!value.length) return <p className="muted">没有记录项</p>;
    return <div className="stage-array">{value.map((v, i) => typeof v === 'object' && v !== null ? <details key={i}><summary>结果 {i + 1}{'chunk_id' in v ? ` · ${String(v.chunk_id)}` : ''}</summary><StageData value={v} depth={depth + 1} /></details> : <div key={i}><StageData value={v} depth={depth + 1} /></div>)}</div>;
  }
  if (typeof value === 'object') return <dl className="stage-fields">{Object.entries(value).map(([k, v]) => <div key={k}><dt>{k}</dt><dd><StageData value={v} depth={depth + 1} /></dd></div>)}</dl>;
  return typeof value === 'string' && value.length > 180 ? <pre className="stage-text">{value}</pre> : <span className="break-word">{String(value)}</span>;
}

function Evaluations() {
  const [params] = useSearchParams(); const traceId = params.get('trace');
  const options = useRemote<{ backends: { id: string; label: string; available: boolean }[]; test_cases: ObjectValue[] }>('/admin/evaluation-options');
  const catalog = useRemote<{ collections: string[]; default_collection: string }>('/settings');
  const trace = useRemote<Trace>(traceId ? `/admin/traces/${encodeURIComponent(traceId)}` : null);
  const [collection, setCollection] = useState(''); const [backend, setBackend] = useState('custom');
  const [topK, setTopK] = useState(5); const [name, setName] = useState('问答质量检查');
  const [cases, setCases] = useState(''); const [selected, setSelected] = useState('');
  const [working, setWorking] = useState(false); const [error, setError] = useState(''); const [tick, setTick] = useState(0);
  const [page, setPage] = useState(1); const [compare, setCompare] = useState<string[]>([]);
  const [active, setActive] = useState(false);
  const history = useRemote<Page<EvalJob>>(`/admin/evaluations?page=${page}`, tick, active ? 1500 : 5000);
  const detail = useRemote<EvalJob>(selected ? `/admin/evaluations/${encodeURIComponent(selected)}` : null, tick, active ? 1500 : 0);
  const input = useRef<HTMLInputElement>(null);
  const completedJobs = useRef(new Set<string>());
  useEffect(() => {
    if (catalog.data) setCollection(old => old || (catalog.data!.collections.includes(catalog.data!.default_collection) ? catalog.data!.default_collection : catalog.data!.collections[0] || ''));
  }, [catalog.data]);
  useEffect(() => {
    if (trace.data) {
      setCases(JSON.stringify({ test_cases: [{ query: String(trace.data.metadata.query || ''), expected_chunk_ids: [], answer: '' }] }, null, 2));
      const value = trace.data.metadata.collection; if (typeof value === 'string') setCollection(value);
    }
  }, [trace.data]);
  useEffect(() => {
    if (!history.data && !detail.data) return;
    setActive(!!history.data?.items.some(j => ['queued', 'running'].includes(j.status)) || !!detail.data && ['queued', 'running'].includes(detail.data.status));
  }, [history.data, detail.data]);
  useEffect(() => {
    if (detail.data && ['succeeded', 'failed'].includes(detail.data.status) && !completedJobs.current.has(detail.data.id)) {
      completedJobs.current.add(detail.data.id); setTick(t => t + 1);
    }
  }, [detail.data?.id, detail.data?.status]);
  function parseCases(): ObjectValue[] {
    const payload = JSON.parse(cases);
    const values = Array.isArray(payload) ? payload : payload.test_cases;
    if (!Array.isArray(values) || !values.length || values.length > 50) throw new Error('测试集需包含 1–50 个问题。');
    return values;
  }
  async function run(event: FormEvent) {
    event.preventDefault(); setError('');
    let values: ObjectValue[];
    try { values = parseCases(); } catch (e) { setError(e instanceof SyntaxError ? 'JSON 格式不正确，请检查引号、逗号和括号。' : errorMessage(e)); return; }
    setWorking(true);
    try {
      const job = await api<EvalJob>('/admin/evaluations', json('POST', { collection, backend, top_k: topK, name, test_cases: values }));
      setSelected(job.id); setActive(true); setPage(1); setTick(t => t + 1);
    } catch (e) { setError(errorMessage(e)); } finally { setWorking(false); }
  }
  async function loadFile(file?: File) {
    if (!file) return;
    if (file.size > 1024 * 1024) { setError('测试集文件不能超过 1 MB。'); return; }
    try { const value = JSON.parse(await file.text()); setCases(JSON.stringify(value, null, 2)); setError(''); }
    catch { setError('无法读取 JSON 测试集，请检查文件格式。'); }
    if (input.current) input.current.value = '';
  }
  const example = { test_cases: [{ query: '请输入一个知识库问题', expected_chunk_ids: [], answer: '' }] };
  const comparisons = history.data?.items.filter(j => compare.includes(j.id)) || [];
  const metricNames = [...new Set(comparisons.flatMap(j => Object.keys(j.aggregate_metrics)))];
  return <><div className="admin-section-head"><div><h2>评估面板</h2><p>使用标注问题验证检索效果，或通过模型评估已有回答。结果会持久保存。</p></div></div>
    <Notice value={options.error || catalog.error || trace.error} />
    <section className="settingscard"><h2>配置评估</h2><form onSubmit={run}>
      <div className="formgrid"><label className="formfield"><span>评估名称</span><input value={name} required maxLength={80} onChange={e => setName(e.target.value)} /></label>
        <label className="formfield"><span>知识库</span><select value={collection} required onChange={e => setCollection(e.target.value)}><option value="" disabled>请选择</option>{catalog.data?.collections.map(c => <option key={c}>{c}</option>)}</select></label>
        <label className="formfield"><span>评估方式</span><select value={backend} onChange={e => setBackend(e.target.value)}>{options.data?.backends.map(b => <option key={b.id} value={b.id} disabled={!b.available}>{b.label}{!b.available ? '（尚未安装依赖）' : ''}</option>)}</select></label>
        <label className="formfield"><span>返回分块数 Top K</span><input type="number" value={topK} min={1} max={20} required onChange={e => setTopK(Number(e.target.value))} /></label></div>
      {options.data?.backends.some(b => !b.available) && <p className="inline-info">Ragas 和综合评估需要额外安装 ragas、datasets，并使用当前模型服务。检索评估可直接使用。</p>}
      <p className="muted">每个问题包含 query。检索评估还需 expected_chunk_ids（在<Link to="/admin/data">数据浏览</Link>复制分块编号）；回答评估需 answer（真实待评估回答）。每次最多 50 题。</p>
      {traceId && <p className="inline-info">已从检索记录带入问题，请核对问题全文并补充标注或待评估回答。</p>}
      <div className="admin-toolbar"><button className="secondary" type="button" onClick={() => input.current?.click()}><Upload size={15} />导入 JSON</button>
        <button className="secondary" type="button" onClick={() => setCases(JSON.stringify(example, null, 2))}>填入模板</button>
        <button className="secondary" type="button" disabled={!options.data} onClick={() => setCases(JSON.stringify({ test_cases: options.data!.test_cases }, null, 2))}>载入项目测试集</button>
        <button className="secondary" type="button" onClick={() => { try { download({ test_cases: parseCases() }, 'test-set.json'); } catch (e) { setError(errorMessage(e)); } }}><Download size={15} />导出测试集</button>
        <input type="file" accept=".json,application/json" ref={input} hidden onChange={e => void loadFile(e.target.files?.[0])} /></div>
      <label className="formfield"><span>测试集 JSON</span><textarea className="test-set-input" aria-label="测试集 JSON" value={cases} maxLength={1000000} onChange={e => setCases(e.target.value)} placeholder={JSON.stringify(example, null, 2)} spellCheck={false} /></label>
      <Notice value={error} /><button className="newchat" disabled={working || active || !collection || !cases.trim()}>{working || active ? <LoaderCircle className="spin" size={17} /> : <FlaskConical size={17} />}{active ? '评估正在运行' : '开始评估'}</button>
    </form></section>
    {selected && <section className="settingscard" aria-label="评估详情"><div className="admin-section-head"><h2>评估结果</h2><button className="icon" aria-label="关闭评估详情" onClick={() => setSelected('')}><X /></button></div><Notice value={detail.error} />{detail.loading && <Loading />}{detail.data && <>
      <div className="admin-toolbar"><strong>{detail.data.name}</strong><Badge status={detail.data.status} /><span className="muted">{detail.data.collection} · {when(detail.data.created_at)}</span></div>
      {['running', 'queued'].includes(detail.data.status) && <div className="evaluation-progress" role="status"><progress value={detail.data.completed} max={detail.data.total} /><span>已完成 {detail.data.completed} / {detail.data.total} 个问题。可离开页面，任务会继续运行。</span></div>}
      <Notice value={detail.data.error} />{detail.data.report && <><MetricsView metrics={detail.data.report.aggregate_metrics} /><p className="muted">{detail.data.report.query_count} 个问题 · 总耗时 {ms(detail.data.report.total_elapsed_ms)}</p><button className="secondary" onClick={() => download(detail.data!.report, `evaluation-${selected}.json`)}><Download size={15} />导出结果</button>
        {detail.data.report.query_results?.map((r, i) => <details className="chunk-card" key={i}><summary>Q{i + 1} · {r.query}</summary><div className="chunk-body"><MetricsView metrics={r.metrics || {}} /><p className="muted">耗时 {ms(r.elapsed_ms)}</p><JsonDetails value={r.retrieved_chunk_ids} title="命中的分块编号" />{r.generated_answer && <pre>{r.generated_answer}</pre>}</div></details>)}</>}
    </>}</section>}
    <section className="settingscard"><div className="admin-section-head"><div><h2>评估历史</h2><p>勾选两条本页记录比较汇总指标，原后台评估也会显示在这里。</p></div><button className="secondary" onClick={() => setTick(t => t + 1)}><RefreshCw size={15} />刷新</button></div>
      <Notice value={history.error} />{history.loading && <Loading />}{history.data && (history.data.items.length ? <><div className="evaluation-history">{history.data.items.map(job => <div className="evaluation-history-row" key={job.id}>
        <input type="checkbox" aria-label={`对比 ${job.name} ${job.id}`} checked={compare.includes(job.id)} disabled={job.status !== 'succeeded' || (!compare.includes(job.id) && compare.length >= 2)} onChange={e => setCompare(old => e.target.checked ? [...old, job.id] : old.filter(id => id !== job.id))} />
        <button onClick={() => setSelected(job.id)}><strong>{job.name}</strong><small>{when(job.created_at)} · {job.backend} · {job.collection}</small></button><Badge status={job.status} /></div>)}</div>
        <Pager page={page} total={history.data.total} change={p => { setPage(p); setCompare([]); }} />
        {comparisons.length === 2 && <div className="table-scroll"><table aria-label="评估指标对比"><thead><tr><th>指标</th>{comparisons.map(j => <th key={j.id}>{j.name}<small>{when(j.created_at)}</small></th>)}</tr></thead><tbody>{metricNames.map(metric => <tr key={metric}><td>{METRICS[metric] || metric}</td>{comparisons.map(j => <td key={j.id}>{typeof j.aggregate_metrics[metric] === 'number' ? j.aggregate_metrics[metric]!.toFixed(4) : '—'}</td>)}</tr>)}</tbody></table></div>}
      </> : <Empty>暂无评估历史，完成第一次评估后会保存在这里。</Empty>)}</section>
  </>;
}
