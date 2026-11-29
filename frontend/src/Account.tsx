import { createContext, useContext, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { BookOpen, LoaderCircle } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { api, errorMessage, json } from './api';

type User = { id: string; username: string };
type Session = { enabled: boolean; user: User | null; invite_required?: boolean };
const AccountContext = createContext<{ enabled: boolean; user: User | null; logout: () => void }>({ enabled: false, user: null, logout: () => {} });
export const useAccount = () => useContext(AccountContext);

export default function AccountGate({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState('');
  const [register, setRegister] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [invitation, setInvitation] = useState('');
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const navigate = useNavigate();
  useEffect(() => {
    let disposed = false;
    setError('');
    api<Session>('/auth/me').then(value => { if (!disposed) setSession(value); })
      .catch(e => { if (!disposed) setError(errorMessage(e)); });
    return () => { disposed = true; };
  }, [tick]);
  useEffect(() => {
    const expired = () => setSession(previous => previous?.enabled ? { ...previous, user: null } : previous);
    window.addEventListener('account-expired', expired);
    return () => window.removeEventListener('account-expired', expired);
  }, []);
  async function enter() {
    if (busy) return;
    setBusy(true); setError('');
    try {
      const result = await api<Session>(register ? '/auth/register' : '/auth/login', json('POST', { username, password, invite_code: invitation }));
      sessionStorage.removeItem('knowledge-drafts');
      setSession(result); setPassword(''); navigate('/');
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }
  async function logout() {
    try {
      await api('/auth/logout', json('POST', {}));
      sessionStorage.removeItem('knowledge-drafts');
      setSession(previous => previous && { ...previous, user: null });
      setPassword(''); navigate('/');
    } catch (e) { setError(errorMessage(e)); }
  }
  if (!session) return <main className="account-screen"><div className="account-card">
    {error ? <><p className="notice" role="alert">{error}</p><button className="secondary" onClick={() => setTick(n => n + 1)}>重新连接</button></> : <p className="loading"><LoaderCircle className="spin" size={18} />正在连接个人空间…</p>}
  </div></main>;
  if (!session.enabled || session.user) return <AccountContext.Provider value={{ enabled: session.enabled, user: session.user, logout }}>
    {error && <div className="account-error notice" role="alert">{error}<button onClick={() => setError('')}>关闭</button></div>}
    <div key={session.user?.id || 'local'} className="account-workspace">{children}</div>
  </AccountContext.Provider>;
  return <main className="account-screen"><section className="account-card">
    <div className="account-brand"><span className="brandmark"><BookOpen size={23} /></span><div><h1>知问</h1><p>你的个人知识空间</p></div></div>
    <h2>{register ? '创建账号' : '欢迎回来'}</h2>
    <p className="sub">上传自己的资料，使用自己的模型 API，保存独立的对话与报告。</p>
    <form onSubmit={e => { e.preventDefault(); void enter(); }}>
      <label className="formfield"><span>用户名</span><input aria-label="用户名" autoComplete="username" required minLength={3} maxLength={40} pattern="[a-zA-Z0-9_-]+" value={username} onChange={e => setUsername(e.target.value)} disabled={busy} placeholder="3–40 位字母、数字、下划线或短横线" /></label>
      <label className="formfield"><span>密码</span><input aria-label="密码" type="password" autoComplete={register ? 'new-password' : 'current-password'} required minLength={10} maxLength={128} value={password} onChange={e => setPassword(e.target.value)} disabled={busy} placeholder="至少 10 位" /></label>
      {register && session.invite_required && <label className="formfield"><span>邀请码</span><input aria-label="邀请码" required value={invitation} onChange={e => setInvitation(e.target.value)} disabled={busy} /></label>}
      {error && <p className="notice" role="alert">{error}</p>}
      <button className="newchat account-submit" disabled={busy}>{busy && <LoaderCircle className="spin" size={17} />}{register ? '注册并进入' : '登录'}</button>
    </form>
    <button className="account-switch" onClick={() => { setRegister(v => !v); setError(''); setPassword(''); }} disabled={busy}>
      {register ? '已有账号？登录' : '首次使用？创建账号'}</button>
    <p className="account-note">平台不提供共用 API Key。登录后请先配置回答模型和向量模型，再导入资料。</p>
  </section></main>;
}
