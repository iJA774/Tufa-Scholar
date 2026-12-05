import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { reportLink } from "./reportDisplay";
import { figurePlugin } from "./figurePlacement";
import type { Citation } from "./types";
import styles from "./ReportReader.module.css";
import { api } from "./api";
import VisualizerFigure from "./visualizer/VisualizerFigure";
import { parseVisualization, type Figure, type Visualization } from "./visualizer/types";

type ReaderProps = { content: string; sourceContent?: string; evidence?: Citation[]; title?: string; reportId?: number; figures?: Figure[] };
const noFigures: Figure[] = [];
type Reference = { label: string; url?: string; evidence: Citation[] };
type Node = { type: string; value?: string; children?: Node[]; data?: object; position?: {start: {offset?: number; line?: number}; end: {offset?: number}} };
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

function MarkdownBody({ content, sourceContent, evidence, figures = noFigures }: ReaderProps) {
  const refs = useMemo(() => references(content, evidence || []), [content, evidence]);
  const plugins = useMemo(() => [remarkGfm, citationPlugin(refs, content), figurePlugin(figures, content, sourceContent || content)], [content, sourceContent, refs, figures]);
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
      div: ({node, children}) => {
        const index = node?.properties?.dataFigureIndex;
        const figure = typeof index === "string" ? figures[Number(index)] : undefined;
        return figure ? <div data-visualization="true" data-figure-title={figure.title} tabIndex={-1}>
          <VisualizerFigure figure={figure} renderCitations={numbers => {
            const published = numbers.filter(n => refs.has(n));
            return published.length > 0 && <div className={styles.figureCitations}>核对证据 {published.map(n =>
              <button key={n} type="button" className={styles.cite} aria-label={`核对引用 ${n}`}
                onClick={event => select({number:n, anchor:event.currentTarget})}>[{n}]</button>)}</div>;
          }}/>
        </div> : <div>{children}</div>;
      },
      h2: ({children}) => <h2 data-references={children === "参考文献" || undefined}>{children}</h2>,
      a: ({href, children}) => { const url = reportLink(href); return url ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>; },
      button: ({value, children}) => <button type="button" className={styles.cite} aria-label={`核对引用 ${value}`}
        onClick={e => select({number:Number(value), anchor:e.currentTarget})}>{children}</button>,
  }), [figures, refs]);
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
  const [sections, setSections] = useState<{heading?: HTMLElement; figures: HTMLElement[]}[]>([]);
  const [current, setCurrent] = useState(0);
  useLayoutEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);
  useLayoutEffect(() => {
    const entries: typeof sections = [];
    for (const element of viewport.current!.querySelectorAll<HTMLElement>("h1,h2,h3,[data-visualization]")) {
      if (element.hasAttribute("data-visualization")) {
        if (!entries.length) entries.push({figures: []});
        entries[entries.length - 1].figures.push(element);
      } else if (!element.closest("[data-visualization]")) {
        entries.push({heading: element, figures: []});
      }
    }
    setSections(entries);
  }, [props.content, props.figures]);
  return <dialog ref={dialog} className={styles.focus} aria-label="专注阅读" onCancel={e => { e.preventDefault(); props.onExit(); }}>
    <header><strong>{title || "研究报告"}</strong><button type="button" autoFocus onClick={props.onExit}>退出专注　Esc</button></header>
    <div className={styles.spread}>{sections.length > 0 && <nav aria-label="报告目录"><strong>报告目录</strong>{sections.map(({heading, figures},i) =>
      <div key={i} className={styles.navRow}>{heading && <button type="button" aria-current={current===i ? "location" : undefined} onClick={() => { setCurrent(i); heading.scrollIntoView({block:"start"}); }}>{heading.textContent}</button>}
        {figures.map((element, index) => <button type="button" key={index} className={styles.figureJump}
          title={element.dataset.figureTitle} aria-label={`跳到图解：${element.dataset.figureTitle}`} onClick={() => {
            element.scrollIntoView({block:"start"}); element.focus({preventScroll:true});
          }}>{figures.length > 1 ? `图 ${index+1}` : "图"}</button>)}</div>)}</nav>}
      <article ref={viewport} onScroll={e => {
        const box=e.currentTarget; const top=box.getBoundingClientRect().top+64;
        let at=0; sections.forEach(({heading},i) => {if(heading && heading.getBoundingClientRect().top<=top) at=i;});
        if(box.scrollTop>0 && box.scrollHeight-box.clientHeight-box.scrollTop<2) at=sections.length-1;
        setCurrent(at);
      }}><MarkdownBody {...props}/></article></div>
  </dialog>;
}

function useVisualization(reportId?: number) {
  const [record, setRecord] = useState<{ id: number; data: Visualization | null; error?: boolean }>();
  const [retrying, setRetrying] = useState(false);
  const [revision, setRevision] = useState(0);
  const current = useRef(0);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => {
    setRetrying(false);
    if (!reportId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const token = ++current.current;
    const abort = new AbortController();
    controller.current = abort;
    async function poll() {
      try {
        const raw = await api<unknown>(`/reports/${reportId}/visualization`, {signal: abort.signal});
        if (cancelled || token !== current.current) return;
        const data = parseVisualization(raw);
        setRecord({id: reportId!, data, error: !data});
        if (data && (data.status === "pending" || data.status === "running")) timer = setTimeout(poll, 2000);
      } catch {
        if (!cancelled && token === current.current) setRecord({id: reportId!, data: null, error: true});
      }
    }
    void poll();
    return () => { cancelled = true; ++current.current; controller.current?.abort(); if (timer) clearTimeout(timer); };
  }, [reportId, revision]);
  useEffect(() => {
    const changed = (event: Event) => {
      if ((event as CustomEvent<number>).detail === reportId) setRevision(value => value + 1);
    };
    window.addEventListener("tufa-visualization-change", changed);
    return () => window.removeEventListener("tufa-visualization-change", changed);
  }, [reportId]);
  async function retry() {
    if (!reportId || retrying) return;
    const token = ++current.current;
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    setRetrying(true);
    try {
      const raw = await api<unknown>(`/reports/${reportId}/visualization/retry`, {method: "POST", signal: abort.signal});
      if (token !== current.current) return;
      const data = parseVisualization(raw);
      setRecord({id: reportId, data, error: !data});
    } catch {
      if (token === current.current) setRecord({id: reportId, data: null, error: true});
    } finally {
      if (token === current.current) { setRetrying(false); window.dispatchEvent(new CustomEvent("tufa-visualization-change", {detail: reportId})); }
    }
  }
  const state = record?.id === reportId ? record : undefined;
  return { state, retrying, retry, reload: () => setRevision(value => value + 1) };
}

export default function ReportReader(props: ReaderProps) {
  const [focus,setFocus] = useState(false);
  const {state, retrying, retry, reload} = useVisualization(props.reportId);
  const visualization = state?.data;
  const figures = visualization?.status === "ready" ? visualization.figures : noFigures;
  const canRetry = visualization?.status === "failed" || visualization?.status === "interrupted";
  const generating = retrying || visualization?.status === "pending" || visualization?.status === "running";
  const opener = useRef<HTMLButtonElement>(null);
  return <>{(canRetry || generating || state?.error) && <div className={styles.visualizationStatus} data-generating={generating}>
      <span role="status">{generating ? "正文已完成，正在生成图解" : state?.error ? "图解状态暂不可用。" : "图解未能生成。"}</span>
      {canRetry && <button type="button" disabled={retrying} onClick={() => { opener.current?.focus({preventScroll:true}); void retry(); }}>重试图解</button>}
      {state?.error && <button type="button" onClick={reload}>重新读取</button>}
    </div>}<button ref={opener} className={styles.open} type="button" onClick={() => setFocus(true)}>⛶　专注阅读{figures.length > 0 && ` · ${figures.length} 张图解`}</button>
    <MarkdownBody content={props.content} evidence={props.evidence}/>
    {focus && <FocusReader {...props} figures={figures} onExit={() => {setFocus(false);requestAnimationFrame(() => opener.current?.focus({preventScroll:true}));}}/>}</>;
}
