import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent, ReactNode } from 'react';
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom';
import { BookOpen, Bookmark, ChevronDown, Clock3, Copy, GitCompareArrows,
  ListChecks, LoaderCircle, Menu, MessageSquare, Pencil, Plus, Search, Send,
  Settings2, Sparkles, Star, ThumbsDown, ThumbsUp, Trash2, X, Database } from 'lucide-react';
import Answer from './Answer';
import { api, ApiError, errorMessage, json } from './api';
import type { Conversation, Detail, Favorite, Message, Page, Turn } from './api';
import { SUGGESTIONS } from './config';
import { DocumentsPage, SettingsPage } from './Management';
import type { SettingsData } from './Management';
import DataSourcePage from './DataSource';
import WordDownload from './WordDownload';
import { useAccount } from './Account';

type Pending = { question: string; requestId: string; started: number; collection: string; error?: string };
const readDrafts = (): Record<string, string> => {
  try { return JSON.parse(sessionStorage.getItem('knowledge-drafts') || '{}'); } catch { return {}; }
};

function Waiting({ started }: { started: number }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const tick = () => setSeconds(Math.floor((Date.now() - started) / 1000));
    tick(); const timer = setInterval(tick, 1000); return () => clearInterval(timer);
  }, [started]);
  return <div className="loading" role="status"><LoaderCircle className="spin" size={18} />
    <div>正在理解问题、查找资料并整理回答……<span>已等待 {seconds} 秒</span></div></div>;
}

function Notice({ children }: { children: ReactNode }) {
  return <div className="notice" role="alert">{children}</div>;
}

function Composer({ question, setQuestion, send, busy, disabled, children, inputRef }: {
  question: string; setQuestion: (value: string) => void; send: () => void;
  busy: boolean; disabled: boolean; children?: ReactNode; inputRef: React.RefObject<HTMLTextAreaElement | null>;
}) {
  const composing = useRef(false);
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && !composing.current && event.keyCode !== 229) {
      event.preventDefault(); if (!disabled && !busy) send();
    }
  }
  return <div className="composer">
    <textarea ref={inputRef} aria-label="问题" placeholder="向知识库提问…" maxLength={4000}
      value={question} onChange={e => setQuestion(e.target.value)} onKeyDown={onKeyDown}
      onCompositionStart={() => { composing.current = true; }} onCompositionEnd={() => { composing.current = false; }} />
    <div className="composefoot">{children}<span className="counter">{question.length}/4000</span>
      <button className="send" aria-label="发送问题" title="发送问题" disabled={disabled || busy || !question.trim()}
        onClick={send}>{busy ? <LoaderCircle size={18} className="spin" /> : <Send size={18} />}</button></div>
  </div>;
}

function MessageCard({ message, change, notify, follow }: {
  message: Message; change: (id: number, patch: Partial<Message>) => void;
  notify: (value: string) => void; follow: () => void;
}) {
  const [saving, setSaving] = useState(false);
  async function action(task: () => Promise<void>) {
    if (saving) return;
    setSaving(true);
    try { await task(); } catch (e) { notify(errorMessage(e)); } finally { setSaving(false); }
  }
  async function feedback(value: 'like' | 'dislike') {
    const next = message.feedback === value ? null : value;
    await api(`/messages/${message.id}/feedback`, json('PUT', { value: next }));
    change(message.id, { feedback: next });
  }
  async function favorite() {
    const next = !message.is_favorite;
    await api(`/messages/${message.id}/favorite`, json('PUT', { is_favorite: next }));
    change(message.id, { is_favorite: next });
  }
  if (message.role === 'user') return <article className="message user" id={`message-${message.id}`}><div className="userbubble">{message.content}</div></article>;
  return <article className="message assistant" id={`message-${message.id}`}>
    <div className="assistant-label"><span className="mini-brand"><Sparkles size={13} /></span>知识助手</div>
    <div className="answerbody"><Answer content={message.content} sources={message.sources} prefix={`message-${message.id}`} /></div>
    <div className="actions">
      <button onClick={() => action(async () => { await navigator.clipboard.writeText(message.content); notify('已复制回答'); })} disabled={saving}><Copy />复制</button>
      <WordDownload messageId={message.id} notify={notify} />
      <button onClick={() => action(() => feedback('like'))} disabled={saving} aria-pressed={message.feedback === 'like'}><ThumbsUp />有帮助</button>
      <button onClick={() => action(() => feedback('dislike'))} disabled={saving} aria-pressed={message.feedback === 'dislike'}><ThumbsDown />需改进</button>
      <button onClick={() => action(favorite)} disabled={saving} aria-pressed={message.is_favorite}><Star />{message.is_favorite ? '已收藏' : '收藏'}</button>
      <button onClick={follow}><MessageSquare />追问</button>
    </div>
  </article>;
}

export default function Workspace() {
  const account = useAccount();
  const location = useLocation();
  const navigate = useNavigate();
  const chatId = location.pathname.match(/^\/chat\/([\w-]+)$/)?.[1] || '';
  const managementRoute = ['/admin', '/admin/data', '/admin/ingestions', '/admin/queries', '/admin/evaluations'].includes(location.pathname);
  const view = location.pathname === '/history' ? 'history' : location.pathname === '/favorites' ? 'favorites' : location.pathname === '/documents' ? 'documents' : location.pathname === '/settings' ? 'settings' : location.pathname === '/datasource' ? 'datasource' : 'chat';
  const validRoute = ['/', '/history', '/favorites', '/documents', '/settings', '/datasource'].includes(location.pathname) || !!chatId || managementRoute;
  const [recent, setRecent] = useState<Conversation[]>([]);
  const [recentMore, setRecentMore] = useState(false);
  const [recentLoading, setRecentLoading] = useState(false);
  const recentPage = useRef(1);
  const recentVersion = useRef(0);
  const recentBusy = useRef(false);
  const [collections, setCollections] = useState<string[]>([]);
  const [collection, setCollection] = useState('');
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [connectionLost, setConnectionLost] = useState(false);
  const [adminUrl, setAdminUrl] = useState('http://localhost:8501/');
  const [currentModel, setCurrentModel] = useState('');
  const [detail, setDetail] = useState<Detail | null>(null);
  const [loadError, setLoadError] = useState('');
  const [loading, setLoading] = useState(false);
  const [reload, setReload] = useState(0);
  const [drawer, setDrawer] = useState(false);
  const [toast, setToast] = useState('');
  const toastTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [drafts, setDrafts] = useState<Record<string, string>>(readDrafts);
  const [pending, setPending] = useState<Record<string, Pending>>({});
  const inflight = useRef(new Set<string>());
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [away, setAway] = useState(false);
  const autoScroll = useRef(true);
  const previousChatId = useRef(chatId);
  const currentId = useRef(chatId);
  currentId.current = chatId;
  const draftKey = chatId || 'new';
  const question = drafts[draftKey] || '';
  const turn = pending[draftKey];
  const busy = !!turn && !turn.error;
  const active = detail?.id === chatId ? detail : null;

  const notify = useCallback((text: string) => {
    setToast(text); clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(''), 3000);
  }, []);
  useEffect(() => () => clearTimeout(toastTimer.current), []);

  const refreshRecent = useCallback(async () => {
    const version = ++recentVersion.current;
    recentBusy.current = true; setRecentLoading(true);
    try {
      const result = await api<Page<Conversation>>('/conversations?page=1&limit=20');
      if (version !== recentVersion.current) return;
      setRecent(result.items); setRecentMore(result.total > 20); recentPage.current = 1;
    }
    catch (e) {
      if (version !== recentVersion.current) return;
      if (e instanceof ApiError && e.code === 'CONNECTION_FAILED') setConnectionLost(true);
      notify(errorMessage(e));
    } finally { if (version === recentVersion.current) { recentBusy.current = false; setRecentLoading(false); } }
  }, [notify]);
  async function loadMoreRecent() {
    if (recentBusy.current || !recentMore) return;
    const version = recentVersion.current; const page = recentPage.current + 1;
    recentBusy.current = true; setRecentLoading(true);
    try {
      const result = await api<Page<Conversation>>(`/conversations?page=${page}&limit=20`);
      if (version !== recentVersion.current) return;
      setRecent(old => [...old, ...result.items.filter(item => !old.some(chat => chat.id === item.id))]);
      recentPage.current = page; setRecentMore(page * 20 < result.total);
    } catch (e) {
      if (version === recentVersion.current) {
        if (e instanceof ApiError && e.code === 'CONNECTION_FAILED') setConnectionLost(true);
        notify(errorMessage(e));
      }
    } finally { if (version === recentVersion.current) { recentBusy.current = false; setRecentLoading(false); } }
  }
  const loadCatalog = useCallback(async () => {
    setCatalogLoading(true); setCatalogError('');
    try {
      const result = await api<{ items: string[]; default_collection: string | null }>('/collections');
      setCollections(result.items);
      setCollection(previous => result.items.includes(previous) ? previous : result.default_collection || result.items[0] || '');
    } catch (e) {
      if (e instanceof ApiError && e.code === 'CONNECTION_FAILED') setConnectionLost(true);
      setCatalogError(errorMessage(e));
    }
    finally { setCatalogLoading(false); }
  }, []);
  useEffect(() => {
    void refreshRecent(); void loadCatalog();
    api<SettingsData>('/settings').then(result => setCurrentModel(result.llm?.model || '')).catch(() => {});
    api<{ admin_url: string }>('/health').then(result => {
      try {
        const target = new URL(result.admin_url);
        if (['http:', 'https:'].includes(target.protocol) && !target.username && !target.password) setAdminUrl(target.href);
      } catch { /* Keep the local dashboard fallback. */ }
    }).catch(() => {});
  }, [refreshRecent, loadCatalog]);

  useEffect(() => {
    if (!connectionLost) return;
    let disposed = false;
    let checking = false;
    let retryOnline = false;
    let controller: AbortController | null = null;
    async function reconnect() {
      if (checking || disposed) return;
      checking = true;
      const attempt = new AbortController();
      controller = attempt;
      const timeout = setTimeout(() => attempt.abort(), 3000);
      try {
        const result = await api<{ status: string }>('/health', { signal: attempt.signal });
        if (result.status === 'ok' && !disposed) {
          setConnectionLost(false);
          void loadCatalog(); void refreshRecent(); setReload(value => value + 1);
          setPending(old => Object.fromEntries(Object.entries(old).map(([key, value]) => [key,
            value.error ? { ...value, error: '服务连接已恢复，点击重试可继续发送刚才的问题。' } : value])));
          notify('服务连接已恢复');
        }
      } catch { /* Keep drafts and retry health checks; never resend questions automatically. */ }
      finally {
        clearTimeout(timeout); checking = false;
        if (retryOnline && !disposed) { retryOnline = false; void reconnect(); }
      }
    }
    const onOnline = () => { if (checking) retryOnline = true; else void reconnect(); };
    void reconnect();
    const timer = setInterval(() => void reconnect(), 5000);
    window.addEventListener('online', onOnline);
    return () => { disposed = true; clearInterval(timer); controller?.abort(); window.removeEventListener('online', onOnline); };
  }, [connectionLost, loadCatalog, refreshRecent, notify]);

  useEffect(() => {
    const controller = new AbortController();
    setDrawer(false); setLoadError('');
    if (previousChatId.current !== chatId) {
      setAway(false); autoScroll.current = true; previousChatId.current = chatId;
    }
    if (!chatId) { setDetail(null); setLoading(false); return () => controller.abort(); }
    setLoading(true);
    api<Detail>(`/conversations/${chatId}`, { signal: controller.signal }).then(setDetail).catch(e => {
      if (!controller.signal.aborted) {
        if (e instanceof ApiError && e.code === 'CONNECTION_FAILED') setConnectionLost(true);
        setLoadError(errorMessage(e));
      }
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [chatId, reload]);

  useEffect(() => {
    const target = new URLSearchParams(location.search).get('message');
    if (target && active) {
      requestAnimationFrame(() => document.getElementById(`message-${target}`)?.scrollIntoView({ block: 'center' }));
    } else if (autoScroll.current) {
      requestAnimationFrame(() => { if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight; });
    }
  }, [active, turn, location.search]);

  useEffect(() => {
    if (!drawer) return;
    const close = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape') setDrawer(false); };
    document.addEventListener('keydown', close);
    return () => document.removeEventListener('keydown', close);
  }, [drawer]);

  function setDraft(value: string, key = draftKey) {
    setDrafts(old => {
      const next = { ...old, [key]: value };
      try { sessionStorage.setItem('knowledge-drafts', JSON.stringify(next)); } catch { /* Storage may be disabled. */ }
      return next;
    });
  }
  function fresh() { setDraft('', 'new'); setDrawer(false); navigate('/'); }
  function removePending(key: string) {
    setPending(old => { const next = { ...old }; delete next[key]; return next; });
  }
  async function send() {
    const text = question.trim();
    const boundCollection = chatId ? active?.collection : collection;
    if (!text || !boundCollection || catalogLoading || catalogError || loading || inflight.current.has(draftKey)) return;
    const key = draftKey;
    const requestId = turn?.question === text ? turn.requestId : crypto.randomUUID();
    const state: Pending = { question: text, requestId, started: Date.now(), collection: boundCollection };
    let id = chatId;
    inflight.current.add(key);
    setPending(old => ({ ...old, [key]: state })); setDraft('', key);
    try {
      if (!id) {
        const created = await api<Conversation>('/conversations', json('POST', { collection: boundCollection }));
        id = created.id;
        inflight.current.add(id);
        setPending(old => { const next = { ...old, [id]: state }; delete next.new; return next; });
        navigate(`/chat/${id}`);
      }
      await api<Turn>(`/conversations/${id}/messages`, json('POST', { question: text, request_id: requestId }));
      removePending(id);
      if (currentId.current === id || key === 'new') setReload(value => value + 1);
      void refreshRecent();
    } catch (e) {
      if (e instanceof ApiError && e.code === 'CONNECTION_FAILED') setConnectionLost(true);
      const failedKey = id || key;
      setDraft(text, failedKey);
      setPending(old => ({ ...old, [failedKey]: { ...state, error: errorMessage(e) } }));
    } finally {
      inflight.current.delete(key); if (id) inflight.current.delete(id);
    }
  }
  async function bindLegacyCollection() {
    if (!chatId || !collection) return;
    try {
      await api(`/conversations/${chatId}`, json('PATCH', { collection }));
      setReload(value => value + 1); void refreshRecent();
    } catch (e) { notify(errorMessage(e)); }
  }
  const onChanged = () => { void refreshRecent(); };
  function managementChanged(data?: SettingsData) {
    if (data?.llm) setCurrentModel(data.llm.model);
    void loadCatalog();
  }
  const selection = <label className="selectwrap"><BookOpen size={15} />
    <select aria-label="知识库范围" value={collection} onChange={e => setCollection(e.target.value)} disabled={catalogLoading || busy}>
      {!collections.length && <option value="">{catalogLoading ? '正在读取知识库…' : '暂无知识库'}</option>}
      {collections.map(name => <option key={name} value={name}>{name}</option>)}
    </select><ChevronDown size={14} /></label>;
  const catalogNotice = catalogError ? <Notice>{catalogError}<button onClick={() => void loadCatalog()}>重新连接</button></Notice>
    : !catalogLoading && !collections.length ? <Notice>知识库还没有资料，先导入文档即可提问。<Link to="/documents">文档导入</Link><button onClick={() => void loadCatalog()}>刷新知识库</button></Notice> : null;
  const sidebar = <>
    <div className="sidebar-body">
    <Link to="/" className="brand" onClick={() => setDrawer(false)}><span className="brandmark"><BookOpen size={19} /></span>
      <span><b>知问</b><small>知识问答助手</small></span></Link>
    <button className="newchat" onClick={fresh}><Plus size={18} />新对话</button>
    <nav className="sidebar-group" aria-label="工作区">
      <div className="navlabel">工作区</div>
      <NavLink className="nav" to="/history" onClick={() => setDrawer(false)}><Clock3 size={18} />历史记录</NavLink>
      <NavLink className="nav" to="/favorites" onClick={() => setDrawer(false)}><Bookmark size={18} />问答收藏</NavLink>
    </nav>
    <section className="sidebar-group" aria-label="资源管理">
      <div className="navlabel">资源管理</div>
      <NavLink className="nav" to="/documents" onClick={() => setDrawer(false)}><BookOpen size={18} />知识库管理</NavLink>
      <NavLink className="nav" to="/datasource" onClick={() => setDrawer(false)}><Database size={18} />数据源管理</NavLink>
      <NavLink className="nav" to="/settings" onClick={() => setDrawer(false)}><Settings2 size={18} />模型与服务</NavLink>
    </section>
    <section className="sidebar-recent" aria-label="最近对话">
      <div className="recenthead"><span>最近对话</span><Link to="/history" onClick={() => setDrawer(false)}>全部</Link></div>
      <div className="recent" aria-busy={recentLoading}>{recent.length ? recent.map(chat => <NavLink key={chat.id} to={`/chat/${chat.id}`}
        className="recentitem" onClick={() => setDrawer(false)} title={chat.title}><MessageSquare size={16} /><span>{chat.title}</span></NavLink>) : <p className="recent-empty">{recentLoading ? '正在读取对话…' : '你的探索将从这里开始'}</p>}
        {recentMore && <button className="recent-more" disabled={recentLoading} onClick={() => void loadMoreRecent()}>{recentLoading ? '正在加载…' : '加载更多对话'}</button>}
      </div>
    </section>
    </div>
    <section className="sidebar-group sidebar-system" aria-label={account.enabled ? '个人账号' : '系统管理'}>
      {account.enabled ? <div className="account-footer"><span title={account.user?.username}>{account.user?.username}</span><button onClick={account.logout}>退出登录</button></div>
        : <a className="nav" href={adminUrl} target="_blank" rel="noopener noreferrer" onClick={() => setDrawer(false)}><Settings2 size={18} />管理工作台</a>}
    </section>
  </>;
  return <div className="layout">
    <aside className="side desktop">{sidebar}</aside>
    {drawer && <div className="scrim" onClick={() => setDrawer(false)}><aside className="side drawer" role="dialog" aria-modal="true" aria-label="导航菜单" onClick={e => e.stopPropagation()}>
      <button className="icon drawer-close" aria-label="关闭菜单" onClick={() => setDrawer(false)} autoFocus><X /></button>{sidebar}</aside></div>}
    <main className="main">
      <div className="mobilebar"><button className="icon" aria-label="打开导航菜单" onClick={() => setDrawer(true)}><Menu /></button><b>知识问答助手</b></div>
      {!validRoute ? <Empty title="页面不存在" text="这个地址可能已经失效。" fresh={fresh} />
        : managementRoute ? <section className="listing"><h1>管理功能已移至后台</h1><p className="sub">问答提示词、追踪与评估等管理功能在独立后台设置。</p><a className="newchat" href={adminUrl} target="_blank" rel="noopener noreferrer">打开管理工作台</a><p><Link to="/">返回问答助手</Link></p></section>
        : view === 'history' ? <HistoryPage changed={onChanged} fresh={fresh} notify={notify} />
        : view === 'favorites' ? <FavoritesPage fresh={fresh} notify={notify} />
        : view === 'documents' ? <DocumentsPage importOnly changed={managementChanged} />
        : view === 'settings' ? <SettingsPage changed={managementChanged} />
        : view === 'datasource' ? <DataSourcePage />
        : !chatId ? <div className="welcome-scroll"><section className="welcome">
          <div className="spark"><Sparkles size={27} /></div><p className="eyebrow">你的知识，从容解答</p>
          <h1>今天想了解什么？</h1><p className="sub">基于已导入的知识库回答，并提供参考资料。</p>
          {account.enabled && <p className="byok-guide">首次使用：<Link to="/settings">配置自己的模型 API</Link><span> → </span><Link to="/documents">导入资料</Link><span> → 开始提问</span></p>}
          <Composer question={question} setQuestion={setDraft} send={() => void send()} busy={busy} disabled={!collection || !!catalogError || catalogLoading} inputRef={inputRef}>{selection}</Composer>
          <Link to="/settings" className="current-model"><Settings2 size={13} />{currentModel ? `回答模型：${currentModel}` : '选择回答模型'}</Link>
          {catalogNotice}{turn?.error && <Notice>{turn.error}<button onClick={() => void send()}>重试</button></Notice>}
          {busy && <Waiting started={turn.started} />}
          <section className="suggest"><div className="sectiontitle">试着这样问<span>选一个方向，补充你的具体问题</span></div>
            <div className="cards">{SUGGESTIONS.map((item, index) => {
              const Icon = [Search, BookOpen, ListChecks, GitCompareArrows][index];
              return <button key={item.label} className="suggestion" onClick={() => { setDraft(item.question); inputRef.current?.focus(); }}>
                <Icon size={19} /><span><strong>{item.label}</strong><small>{item.question}</small></span></button>;
            })}</div></section><p className="welcome-note"><BookOpen size={13} />让每一个回答，都有据可查</p>
        </section></div>
        : <>
          <header className="top"><div><strong>{active?.title || '知识问答'}</strong><span className="collectiontag"><BookOpen size={13} />
            {active?.collection || turn?.collection || '等待选择知识库'}</span></div><Link to="/settings" className="modelchip" title="选择回答模型"><Settings2 size={14} />{currentModel || '选择模型'}</Link></header>
          <div className="conversation" ref={scrollRef} onScroll={e => {
            const el = e.currentTarget; const scrolledAway = el.scrollHeight - el.scrollTop - el.clientHeight > 100;
            autoScroll.current = !scrolledAway; setAway(scrolledAway);
          }}>
            <div className="messages">{loading && !active && <p className="loading"><LoaderCircle className="spin" size={18} />正在读取对话…</p>}
              {loadError && <Notice>{loadError}<button onClick={() => setReload(x => x + 1)}>重新加载</button></Notice>}
              {active?.messages.map(message => <MessageCard key={message.id} message={message} notify={notify} follow={() => inputRef.current?.focus()}
                change={(id, patch) => setDetail(old => old ? { ...old, messages: old.messages.map(m => m.id === id ? { ...m, ...patch } : m) } : old)} />)}
              {turn && !turn.error && <><article className="message user"><div className="userbubble">{turn.question}</div></article><Waiting started={turn.started} /></>}
              {active && !active.messages.length && !turn && <div className="chat-empty"><Sparkles size={25} /><p>资料已就绪，开始你的第一个问题。</p></div>}
            </div>
          </div>
          {away && <button className="latest" onClick={() => { autoScroll.current = true; scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' }); }}>回到最新消息</button>}
          <div className="bottomcomposer">{catalogNotice}
            {active?.collection && !catalogLoading && !catalogError && collections.length > 0 && !collections.includes(active.collection)
              && <Notice>这段对话的知识库已不存在或没有资料，请新建对话并选择其他知识库。</Notice>}
            {active && !active.collection && <div className="legacy"><span>请为这段旧对话选择知识库</span>{selection}<button className="secondary" onClick={() => void bindLegacyCollection()} disabled={!collection}>确认选择</button></div>}
            {turn?.error && <Notice>{turn.error}<button onClick={() => void send()} disabled={!question.trim()}>重试</button></Notice>}
            <Composer question={question} setQuestion={setDraft} send={() => void send()} busy={busy}
              disabled={!active?.collection || loading || !!loadError || !!catalogError || catalogLoading || !collections.includes(active.collection)} inputRef={inputRef}>
              <span className="hint">Enter 发送 · Shift + Enter 换行</span></Composer>
          </div>
        </>}
      {toast && <div className="toast" role="status">{toast}</div>}
    </main>
  </div>;
}

function Empty({ title, text, fresh }: { title: string; text: string; fresh: () => void }) {
  return <div className="empty"><BookOpen size={33} /><h3>{title}</h3><p>{text}</p><button className="newchat" onClick={fresh}><Plus size={17} />开始提问</button></div>;
}

function Pagination({ page, total, setPage }: { page: number; total: number; setPage: (page: number) => void }) {
  return total > 20 ? <div className="pagination"><button disabled={page === 1} onClick={() => setPage(page - 1)}>上一页</button>
    <span>第 {page} / {Math.ceil(total / 20)} 页</span><button disabled={page * 20 >= total} onClick={() => setPage(page + 1)}>下一页</button></div> : null;
}

function Modal({ title, children, close }: { title: string; children: ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog className="modal" ref={ref} onCancel={event => { event.preventDefault(); close(); }}>
    <div className="modalhead"><h3>{title}</h3><button className="icon" aria-label="关闭弹窗" onClick={close}><X size={18} /></button></div>{children}</dialog>;
}

function dateGroup(iso: string): string {
  const date = new Date(iso); const today = new Date(); const yesterday = new Date(); yesterday.setDate(today.getDate() - 1);
  return date.toDateString() === today.toDateString() ? '今天' : date.toDateString() === yesterday.toDateString() ? '昨天' : '更早';
}

function HistoryPage({ changed, fresh, notify }: { changed: () => void; fresh: () => void; notify: (s: string) => void }) {
  const [data, setData] = useState<Page<Conversation>>({ items: [], page: 1, total: 0, limit: 20 });
  const [page, setPage] = useState(1); const [query, setQuery] = useState('');
  const [tick, setTick] = useState(0); const [error, setError] = useState(''); const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<Conversation | null>(null); const [title, setTitle] = useState('');
  const [deleting, setDeleting] = useState<Conversation | null>(null); const [saving, setSaving] = useState(false);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    const timer = setTimeout(() => api<Page<Conversation>>(`/conversations?page=${page}&q=${encodeURIComponent(query)}`, { signal: controller.signal })
      .then(setData).catch(e => { if (!controller.signal.aborted) setError(errorMessage(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); }), 180);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [page, query, tick]);
  async function mutate(task: () => Promise<unknown>, text: string) {
    setSaving(true);
    try { await task(); setEditing(null); setDeleting(null); setTick(x => x + 1); changed(); notify(text); }
    catch (e) { notify(errorMessage(e)); } finally { setSaving(false); }
  }
  const groups = ['今天', '昨天', '更早'].map(name => ({ name, items: data.items.filter(item => dateGroup(item.updated_at) === name) }));
  return <section className="listing"><div className="listhead"><div><p className="eyebrow">留住每一次探索</p><h1>历史记录</h1><p className="sub">继续之前的对话，发现新的答案。</p></div><button className="newchat" onClick={fresh}><Plus size={17} />新对话</button></div>
    <label className="search"><Search size={18} /><input aria-label="搜索对话标题" placeholder="搜索对话标题" value={query} onChange={e => { setQuery(e.target.value); setPage(1); }} /></label>
    {error && <Notice>{error}<button onClick={() => setTick(x => x + 1)}>重试</button></Notice>}
    {loading ? <div className="loading" role="status"><LoaderCircle className="spin" size={18} />正在读取历史…</div>
      : data.items.length ? groups.map(group => group.items.length > 0 && <section className="history-group" key={group.name}><h2>{group.name}</h2>
        {group.items.map(item => <div className="listrow" key={item.id}><span className="row-icon"><MessageSquare size={18} /></span>
          <Link className="rowmain" to={`/chat/${item.id}`}><strong>{item.title}</strong><span>{item.collection || '待选择知识库'} · {new Date(item.updated_at).toLocaleString()}</span></Link>
          <button className="icon" aria-label={`重命名 ${item.title}`} onClick={() => { setEditing(item); setTitle(item.title); }}><Pencil size={16} /></button>
          <button className="icon danger" aria-label={`删除 ${item.title}`} onClick={() => setDeleting(item)}><Trash2 size={16} /></button></div>)}</section>)
        : !error && <Empty title={query ? '没有找到匹配的对话' : '还没有历史对话'} text={query ? '试试其他标题关键词。' : '从一个问题开始，积累你的知识。'} fresh={fresh} />}
    {!loading && <Pagination page={page} total={data.total} setPage={setPage} />}
    {editing && <Modal title="修改对话标题" close={() => { if (!saving) setEditing(null); }}><form onSubmit={(event: FormEvent) => {
      event.preventDefault(); if (title.trim()) void mutate(() => api(`/conversations/${editing.id}`, json('PATCH', { title })), '标题已更新');
    }}><label className="field-label" htmlFor="chat-title">对话标题</label><input id="chat-title" autoFocus maxLength={80} value={title} onChange={e => setTitle(e.target.value)} />
      <div className="modalactions"><button type="button" className="secondary" disabled={saving} onClick={() => setEditing(null)}>取消</button><button className="newchat" disabled={saving || !title.trim()}>保存</button></div></form></Modal>}
    {deleting && <Modal title="删除这段对话？" close={() => { if (!saving) setDeleting(null); }}><p>“{deleting.title}”中的消息、收藏和反馈也会一并删除，此操作无法撤销。</p>
      <div className="modalactions"><button className="secondary" disabled={saving} onClick={() => setDeleting(null)}>取消</button><button className="deletebutton" disabled={saving} onClick={() => void mutate(async () => {
        await api(`/conversations/${deleting.id}`, { method: 'DELETE' });
        if (data.items.length === 1 && page > 1) setPage(page - 1);
      }, '对话已删除')}>确认删除</button></div></Modal>}
  </section>;
}

function FavoritesPage({ fresh, notify }: { fresh: () => void; notify: (s: string) => void }) {
  const [data, setData] = useState<Page<Favorite>>({ items: [], page: 1, total: 0, limit: 20 });
  const [page, setPage] = useState(1); const [tick, setTick] = useState(0);
  const [error, setError] = useState(''); const [loading, setLoading] = useState(true);
  const [removing, setRemoving] = useState<number | null>(null);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    api<Page<Favorite>>(`/favorites?page=${page}`, { signal: controller.signal }).then(setData)
      .catch(e => { if (!controller.signal.aborted) setError(errorMessage(e)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [page, tick]);
  async function remove(item: Favorite) {
    setRemoving(item.id);
    try {
      await api(`/messages/${item.id}/favorite`, json('PUT', { is_favorite: false }));
      if (data.items.length === 1 && page > 1) setPage(page - 1);
      setTick(x => x + 1); notify('已取消收藏');
    } catch (e) { notify(errorMessage(e)); } finally { setRemoving(null); }
  }
  return <section className="listing"><div className="listhead"><div><p className="eyebrow">值得再次阅读</p><h1>问答收藏</h1><p className="sub">保存有用的答案，也留住它的依据。</p></div><span className="countpill">{data.total} 条收藏</span></div>
    {error && <Notice>{error}<button onClick={() => setTick(x => x + 1)}>重试</button></Notice>}
    {loading ? <p className="loading" role="status"><LoaderCircle className="spin" size={18} />正在读取收藏…</p>
      : data.items.length ? <div className="favorite-list">{data.items.map(item => <article className="favoritecard" key={item.id}>
        <div className="favoritehead"><span className="favorite-mark"><Bookmark size={17} /></span><h2>{item.question || '已收藏的回答'}</h2>
          <button className="icon" aria-label="取消收藏" disabled={removing !== null} onClick={() => void remove(item)}><Star size={17} fill="currentColor" /></button></div>
        <p className="favorite-meta">{new Date(item.created_at).toLocaleDateString()} · {item.sources.length} 条参考资料</p>
        <p className="favorite-preview">{item.content.slice(0, 150)}{item.content.length > 150 ? '…' : ''}</p>
        <details className="full-answer"><summary>查看完整回答</summary><Answer content={item.content} sources={item.sources} prefix={`favorite-${item.id}`} /></details>
        <WordDownload messageId={item.id} notify={notify} />
        <Link className="textlink" to={`/chat/${item.conversation_id}?message=${item.id}`}>返回原对话</Link>
      </article>)}</div> : !error && <Empty title="还没有收藏" text="在回答下方点击收藏，方便以后随时回看。" fresh={fresh} />}
    {!loading && <Pagination page={page} total={data.total} setPage={setPage} />}
  </section>;
}
