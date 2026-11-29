import { useState } from 'react';
import type { Source } from './api';

export default function QueryEvidence({ source }: { source: Source }) {
  const columns = source.columns || [];
  const rows = source.rows || [];
  const numeric = columns.map((_, index) => index).filter(index => index > 0 && rows.length > 1 && rows.every(row =>
    row[index] !== null && /^-?\d+(\.\d+)?$/.test(String(row[index])) && Number.isFinite(Number(row[index]))));
  const [selected, setSelected] = useState(-1);
  const metric = numeric.includes(selected) ? selected : numeric.find(index => /net|净/.test(columns[index])) ?? numeric[0];
  const canChart = metric !== undefined && rows.length <= 30 && !source.truncated && rows.every(row => Number(row[metric]) >= 0);
  const largest = canChart ? Math.max(...rows.map(row => Number(row[metric])), 1) : 1;
  return <div className="query-evidence">
    <p className="query-meta">{source.queried_at ? new Date(source.queried_at).toLocaleString() + ' · ' : ''}
      返回 {source.row_count ?? rows.length} 行 · {source.elapsed_ms ?? 0} ms</p>
    {source.truncated && <p className="notice">结果已截断，不能作为完整分析依据。</p>}
    {!rows.length ? <p>查询成功，没有符合条件的记录。</p> : <>
      {canChart && <figure className="query-chart"><figcaption>
        <label>图表指标 <select value={metric} onChange={e => setSelected(Number(e.target.value))}>
          {numeric.map(index => <option key={index} value={index}>{columns[index]}</option>)}</select></label></figcaption>
        {rows.map((row, index) => <div className="query-bar-row" key={index}>
          <span title={String(row[0] ?? '')}>{String(row[0] ?? '空值')}</span>
          <div className="query-bar-track"><div className="query-bar" style={{ width: `${Number(row[metric]) / largest * 100}%` }} /></div>
          <strong>{String(row[metric])}</strong></div>)}</figure>}
      <div className="table-scroll"><table><thead><tr>{columns.map((column, index) => <th key={index}>{column}</th>)}</tr></thead>
        <tbody>{rows.map((row, index) => <tr key={index}>{row.map((cell, column) => <td key={column}>{cell === null ? 'NULL' : String(cell)}</td>)}</tr>)}</tbody></table></div>
    </>}
    <details className="query-sql"><summary>查看实际执行的 SQL</summary><pre><code>{source.sql}</code></pre></details>
  </div>;
}
