import { useLayoutEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { reportLink } from "./reportDisplay";
import type { Citation } from "./types";
import styles from "./ReportReader.module.css";

type ReaderProps = { content: string; evidence?: Citation[]; title?: string };
type Reference = { label: string; url?: string; evidence: Citation[] };
type Node = { type: string; value?: string; children?: Node[]; data?: object; position?: {start: {offset?: number}; end: {offset?: number}} };
const bibliography = /^## 参考文献[ \t]*\r?$/m;
const unescapeLabel = (text: string) => text.replace(/\\([\\[\]()|])/g, "$1");

function references(content: string, evidence: Citation[]) {
  const refs = new Map<number, Reference>();
  const start = content.search(bibliography);
  if (start < 0) return refs;
  for (const line of content.slice(start).split(/\r?\n/)) {
    const entry = /^- \\\[(\d+)\\\] (.+)$/.exec(line);
    if (!entry) continue;
    const number = Number(entry[1]);
    const link = /^\[((?:\\.|[^\]])*)\]\(([^\s)]+)\)/.exec(entry[2]);
    const label = unescapeLabel(link?.[1] || entry[2]);
    const url = reportLink(link?.[2]);
    let matches = evidence.filter(item => item.citation_number === number);
    if (!matches.length) {
      const ids = [...entry[2].matchAll(/(?: · |；)证据 (.*?)(?= · |；|$)/g)].map(match => match[1]);
      matches = evidence.filter(item => item.id && ids.includes(item.id));
      if (!ids.length) {
        const candidates = evidence.filter(item => item.title === label && (!url || reportLink(item.original_url) === url));
        if (candidates.length === 1) matches = candidates;
      }
    }
    refs.set(number, { label, url, evidence: matches });
  }
  return refs;
}

// Transform only text in the report body. Links, code and the reference list retain their Markdown semantics.
function citationPlugin(refs: Map<number, Reference>, markdown: string) {
  const end = markdown.search(bibliography);
  return () => (root: Node) => {
    function visit(node: Node) {
      if (!node.children || ["link", "linkReference", "code", "inlineCode", "image", "definition"].includes(node.type)) return;
      node.children = node.children.flatMap(child => {
        if ((child.position?.start.offset ?? 0) >= end) return [child];
        if (child.type !== "text" || !child.value) { visit(child); return [child]; }
        const text = child.value;
        const parts: Node[] = [];
        let at = 0;
        const raw = markdown.slice(child.position?.start.offset, child.position?.end.offset);
        const markers = [...raw.matchAll(/(\\?)\[(\d+)(\\?)\]/g)];
        const visible = [...text.matchAll(/\[(\d+)\]/g)];
        if (markers.length !== visible.length) return [child];
        for (const [ordinal, match] of visible.entries()) {
          // Published citations use escaped brackets. Preserve literal [1] in ordinary prose.
          const marker = markers[ordinal];
          if (!marker[1] || !marker[3] || marker[2] !== match[1] || !refs.has(Number(match[1]))) continue;
          const index = match.index!;
          if (index > at) parts.push({type: "text", value: text.slice(at, index)});
          parts.push({type: "citation", data: {hName: "button", hProperties: {value: match[1], type: "button"}},
            children: [{type: "text", value: match[0]}]});
          at = index + match[0].length;
        }
        if (!parts.length) return [child];
        if (at < text.length) parts.push({type: "text", value: text.slice(at)});
        return parts;
      });
    }
    visit(root);
  };
}

function MarkdownBody({ content, evidence }: ReaderProps) {
  const refs = useMemo(() => references(content, evidence || []), [content, evidence]);
  const plugins = useMemo(() => [remarkGfm, citationPlugin(refs, content)], [content, refs]);
  const [selection, select] = useState<{ number: number; anchor: HTMLButtonElement }>();
  const popover = useRef<HTMLDivElement>(null);
  const ref = selection && refs.get(selection.number);
  useLayoutEffect(() => {
    const card = popover.current;
    if (!selection || !card) return;
    const {anchor} = selection;
    function place() {
      if (!card) return;
      const a = anchor.getBoundingClientRect();
      if (!a.width || a.bottom < 0 || a.top > innerHeight) { card.hidePopover(); return; }
      const width = card.offsetWidth;
      const x = a.right + 12 + width < innerWidth ? a.right + 12 : Math.max(8, a.left - width - 12);
      card.style.left = x + "px";
      card.style.top = Math.max(8, Math.min(a.top - 12, innerHeight - card.offsetHeight - 8)) + "px";
    }
    anchor.dataset.selected = "true";
    card.showPopover();
    place();
    card.querySelector("button")?.focus({preventScroll:true});
    const closed = () => { if (!card.matches(":popover-open")) select(undefined); };
    card.addEventListener("toggle", closed);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      delete anchor.dataset.selected;
      card.removeEventListener("toggle", closed);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
      card.hidePopover();
    };
  }, [selection]);

  const components = useMemo<Components>(() => ({

      img: () => null,
      h2: ({children}) => <h2 data-references={children === "参考文献" || undefined}>{children}</h2>,
      a: ({href, children}) => { const url = reportLink(href); return url ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>; },
      button: ({value, children}) => <button type="button" className={styles.cite} aria-label={`核对引用 ${value}`}
        onClick={e => select({number:Number(value), anchor:e.currentTarget})}>{children}</button>,
  }), []);
  return <div className={styles.body}>
    <ReactMarkdown remarkPlugins={plugins} skipHtml components={components}>{content}</ReactMarkdown>
    {selection && ref && <div ref={popover} popover="auto" className={styles.card} role="region" aria-label="引用证据">
      <button type="button" className={styles.dismiss} aria-label="关闭引用证据" onClick={() => { selection.anchor.focus({preventScroll:true}); select(undefined); }}>×</button>
      <small>引用 [{selection.number}]</small><strong>{ref.label}</strong>
      {ref.evidence.map((item,i) => {
        const url = item.version_id
          ? reportLink(`/paper-versions/${item.version_id}/file${item.page ? "#page="+item.page : ""}`)
          : ref.url;
        return <div className={styles.extract} key={item.id || i}>{item.text && <blockquote>{item.text}</blockquote>}
          {item.page && <span>第 {item.page} 页　</span>}{item.char_start != null && item.char_end != null && <span>字符 {item.char_start}–{item.char_end}　</span>}
          {url && <a href={url} target="_blank" rel="noopener noreferrer">打开原文 ↗</a>}</div>;
      })}
      {!ref.evidence.length && <p>{ref.url ? <a href={ref.url} target="_blank" rel="noopener noreferrer">打开来源 ↗</a> : "该参考条目没有可定位的证据片段。"}</p>}
    </div>}
  </div>;
}

function FocusReader({ title, ...props }: ReaderProps & {onExit: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<HTMLElement>(null);
  const [headings, setHeadings] = useState<HTMLElement[]>([]);
  const [current, setCurrent] = useState(0);
  useLayoutEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    const list = Array.from(viewport.current!.querySelectorAll<HTMLElement>("h1,h2,h3"));
    setHeadings(list);
    return () => modal.close();
  }, [props.content]);
  return <dialog ref={dialog} className={styles.focus} aria-label="专注阅读" onCancel={e => { e.preventDefault(); props.onExit(); }}>
    <header><strong>{title || "研究报告"}</strong><button type="button" autoFocus onClick={props.onExit}>退出专注　Esc</button></header>
    <div className={styles.spread}>{headings.length > 0 && <nav aria-label="报告目录"><strong>报告目录</strong>{headings.map((h,i) =>
      <button type="button" key={i} aria-current={current===i ? "location" : undefined} onClick={() => { setCurrent(i); h.scrollIntoView({block:"start"}); }}>{h.textContent}</button>)}</nav>}
      <article ref={viewport} onScroll={e => {
        const box=e.currentTarget; const top=box.getBoundingClientRect().top+64;
        let at=0; headings.forEach((h,i) => {if(h.getBoundingClientRect().top<=top) at=i;});
        if(box.scrollTop>0 && box.scrollHeight-box.clientHeight-box.scrollTop<2) at=headings.length-1;
        setCurrent(at);
      }}><MarkdownBody {...props}/></article></div>
  </dialog>;
}

export default function ReportReader(props: ReaderProps) {
  const [focus,setFocus] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  return <><button ref={opener} className={styles.open} type="button" onClick={() => setFocus(true)}>⛶　专注阅读</button>
    <MarkdownBody content={props.content} evidence={props.evidence}/>
    {focus && <FocusReader {...props} onExit={() => {setFocus(false);requestAnimationFrame(() => opener.current?.focus({preventScroll:true}));}}/>}</>;
}
