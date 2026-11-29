import { useMemo, useRef } from 'react';
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { BookOpen, ChevronDown, FileText } from 'lucide-react';
import type { Source } from './api';
import QueryEvidence from './QueryEvidence';

type Node = { type: string; value?: string; url?: string; children?: Node[] };

// Annotate only ordinary prose, never code or existing Markdown links.
function citationPlugin(indices: Set<number>) {
  return () => (tree: Node) => {
    let unmatched = false;
    function walk(node: Node) {
      if (!node.children || ['link', 'linkReference', 'code', 'inlineCode', 'html'].includes(node.type)) return;
      node.children = node.children.flatMap(child => {
        if (child.type !== 'text' || !child.value) { walk(child); return [child]; }
        const result: Node[] = [];
        let offset = 0;
        for (const match of child.value.matchAll(/\[(\d+)\]/g)) {
          const position = match.index!;
          if (position > offset) result.push({ type: 'text', value: child.value.slice(offset, position) });
          const index = Number(match[1]);
          if (indices.has(index)) {
            result.push({ type: 'link', url: `#citation-${index}`, children: [{ type: 'text', value: match[0] }] });
          } else {
            unmatched = true;
            result.push({ type: 'text', value: match[0] });
          }
          offset = position + match[0].length;
        }
        result.push({ type: 'text', value: child.value.slice(offset) });
        return result;
      });
    }
    walk(tree);
    if (unmatched) tree.children?.push({ type: 'paragraph', children: [
      { type: 'text', value: '部分引用未能匹配参考资料。' },
    ] });
  };
}

export default function Answer({ content, sources, prefix }: { content: string; sources: Source[]; prefix: string }) {
  const details = useRef<HTMLDetailsElement>(null);
  const citation = useMemo(() => citationPlugin(new Set(sources.map(s => s.index))), [sources]);
  function reveal(index: number) {
    if (details.current) details.current.open = true;
    requestAnimationFrame(() => document.getElementById(`${prefix}-source-${index}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }));
  }
  return <>
    <div className="markdown">
      <ReactMarkdown skipHtml remarkPlugins={[remarkGfm, citation]} urlTransform={url => {
        if (/^#citation-\d+$/.test(url)) return url;
        if (!/^(https?:\/\/|mailto:)/i.test(url)) return '';
        return defaultUrlTransform(url);
      }} components={{
        a({ href, children }) {
          const match = href?.match(/^#citation-(\d+)$/);
          if (match) return sources.some(source => source.index === Number(match[1]))
            ? <button className="citation" aria-label={`查看参考资料 ${match[1]}`} onClick={() => reveal(Number(match[1]))}>{children}</button>
            : <span>{children}</span>;
          return href ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>;
        },
        img() { return null; },
        table({ children }) { return <div className="table-scroll"><table>{children}</table></div>; },
      }}>{content}</ReactMarkdown>
    </div>
    {sources.length > 0 && <details className="sources" ref={details}>
      <summary><BookOpen size={15} />参考资料（{sources.length}）<ChevronDown size={15} /></summary>
      <div className="sourcecards">{sources.map(source => <div className="source" key={source.index} id={`${prefix}-source-${source.index}`} tabIndex={-1}>
        <div className="source-title"><FileText size={16} /><strong>[{source.index}] {source.file_name}</strong>
          {source.page !== null && <span>第 {source.page} 页</span>}</div>
        {source.kind === 'sql' ? <QueryEvidence source={source} /> : <p>{source.text_snippet}</p>}
      </div>)}</div>
    </details>}
  </>;
}
