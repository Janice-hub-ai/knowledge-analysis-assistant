import { useEffect, useState } from 'react';
import { Database, LoaderCircle, CheckCircle2 } from 'lucide-react';
import { api, errorMessage, json } from './api';

export type DataSourceConfig = {
  enabled: boolean; host: string; port: number; database: string; username: string;
  collection: string; allowed_tables: string[]; password_configured: boolean;
};

export default function DataSourcePage() {
  const [value, setValue] = useState<DataSourceConfig | null>(null);
  const [collections, setCollections] = useState<string[]>([]);
  const [password, setPassword] = useState('');
  const [tables, setTables] = useState('');
  const [working, setWorking] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let disposed = false;
    setError('');
    Promise.all([api<DataSourceConfig>('/datasource'), api<{ items: string[] }>('/collections')])
      .then(([config, catalog]) => {
        if (disposed) return;
        setValue(config); setTables(config.allowed_tables.join(', ')); setCollections(catalog.items);
      }).catch(e => { if (!disposed) setError(errorMessage(e)); });
    return () => { disposed = true; };
  }, [tick]);
  function edit(patch: Partial<DataSourceConfig>) {
    setValue(previous => previous && { ...previous, ...patch }); setMessage('');
  }
  async function act(action: 'test' | 'save' | 'disable') {
    if (!value || working) return;
    setWorking(action); setError(''); setMessage('');
    try {
      if (action === 'disable') {
        const result = await api<DataSourceConfig>('/datasource/disable', json('POST', {}));
        setValue(result); setPassword(''); setMessage('已停用，后续问答只使用知识库。');
      } else {
        const { password_configured: _, ...config } = value;
        const body = { ...config, enabled: action === 'save' ? true : value.enabled,
          allowed_tables: tables.split(/[,，\n]/).map(s => s.trim()).filter(Boolean), password: password || null };
        if (action === 'test') {
          const result = await api<{ message: string }>('/datasource/test', json('POST', body));
          setMessage(result.message);
        } else {
          const result = await api<DataSourceConfig>('/datasource', json('PUT', body));
          setValue(result); setPassword(''); setTables(result.allowed_tables.join(', '));
          setMessage('数据源已启用。在问答页选择绑定的知识库，即可提问和生成分析报告。');
        }
      }
    } catch (e) { setError(errorMessage(e)); } finally { setWorking(''); }
  }
  return <section className="listing management-page">
    <div className="listhead"><div><p className="eyebrow">让回答有真实数据依据</p><h1>数据源管理</h1>
      <p className="sub">连接本机 MySQL，为指定知识库启用只读取数与分析。</p></div></div>
    {error && <div className="notice" role="alert">{error}{!value && <button onClick={() => setTick(n => n + 1)}>重新加载</button>}</div>}
    {!value ? !error && <p className="loading"><LoaderCircle className="spin" size={18} />正在读取配置…</p> :
    <section className="settingscard"><div className="settingscard-head"><span className="settings-icon"><Database size={20} /></span>
      <div><h2>MySQL 数据库</h2><p>{value.enabled ? '已启用' : '尚未启用'} · 仅开放指定表，不影响其他知识库对话。</p></div></div>
      <form onSubmit={e => { e.preventDefault(); void act('save'); }}>
        <fieldset disabled={!!working} className="datasource-fields">
          <div className="formgrid"><label className="formfield"><span>主机地址</span><input required value={value.host} onChange={e => edit({ host: e.target.value })} /></label>
            <label className="formfield"><span>端口</span><input type="number" required min={1} max={65535} value={value.port} onChange={e => edit({ port: Number(e.target.value) })} /></label></div>
          <div className="formgrid"><label className="formfield"><span>数据库名称</span><input required value={value.database} onChange={e => edit({ database: e.target.value })} /></label>
            <label className="formfield"><span>只读用户名</span><input required autoComplete="off" value={value.username} onChange={e => edit({ username: e.target.value })} /></label></div>
          <label className="formfield"><span>连接密码 · {value.password_configured ? '已保存，留空保留' : '尚未配置'}</span>
            <input type="password" aria-label="连接密码" autoComplete="new-password" value={password} onChange={e => { setPassword(e.target.value); setMessage(''); }} placeholder="仅在本机填写，只使用独立只读账号" />
            <small>密码在服务端加密保存，保存后清空输入框；更换主机或账号时需要重新填写。</small></label>
          <label className="formfield"><span>绑定知识库</span><select aria-label="绑定知识库" required value={value.collection} onChange={e => edit({ collection: e.target.value })}>
            <option value="">选择指标口径文档所在知识库</option>{collections.map(name => <option key={name} value={name}>{name}</option>)}</select>
            <small>问答页选中这个知识库时，Agent 才能使用此数据库。没有选项时，请先导入指标说明。</small></label>
          <label className="formfield"><span>开放表名</span><textarea value={tables} required rows={3} onChange={e => { setTables(e.target.value); setMessage(''); }} />
            <small>用逗号分隔。首版保留 customers、products、orders、order_items、refunds 五张演示表即可。</small></label>
        </fieldset>
        {message && <p className="success-message" role="status"><CheckCircle2 size={16} />{message}</p>}
        <div className="settings-actions"><span>保存时会验证连接、只读权限和开放表。</span>
          <button className="secondary" type="button" disabled={!!working} onClick={() => void act('test')}>测试连接</button>
          <button className="newchat" disabled={!!working || !collections.length}>{working && <LoaderCircle size={16} className="spin" />}保存并启用</button></div>
        {value.enabled && <button className="secondary" type="button" disabled={!!working} onClick={() => void act('disable')}>停用数据源</button>}
      </form>
    </section>}
    <p className="sub">SQL 取数需要后台“问答模式”为 Agent。连接后可提问：“2026 年 10 月各品类净销售额是多少？采用支付归属口径。”</p>
  </section>;
}
