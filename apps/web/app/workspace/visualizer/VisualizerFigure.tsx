'use client';
import { Component, useCallback, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import type { Edge, Figure, Item, Point } from './types';
import styles from './Visualizer.module.css';
import InfographicIllustration from './InfographicIllustration';
import ChartIllustration from './ChartIllustration';
import GraphIllustration from './GraphIllustration';
import OrbitIllustration from './OrbitIllustration';
import HotspotIllustration from './HotspotIllustration';
import { getIllustrationVariables } from './illustrationStyle';
type Selectable = Item & {
    description?: string;
};
type XY = {
    x: number;
    y: number;
};
const tone = (i: number, value?: number) => styles[`tone${value ?? i % 6}`];
const cx = (...values: (string | undefined | false)[]) => values.filter(Boolean).join(' ');
const shortLabel = (label: string) => label.length > 14 ? `${label.slice(0, 14)}…` : label;
const nodesLabel = (nodes: Item[], id: string) => nodes.find(n => n.id === id)?.label ?? id;
const dateValue = (s: string) => { const [y, m = 1, d = 1] = s.split('-').map(Number); const t = new Date(0); t.setUTCFullYear(y, m - 1, d); t.setUTCHours(0, 0, 0, 0); return t.getTime(); };
function FigureContent({ figure }: {
    figure: Figure;
}) {
    const [selected, setSelected] = useState<string | null>(null);
    const [preview, setPreview] = useState<string | null>(null);
    const [engineFailed, setEngineFailed] = useState(false);
    const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
    const trigger = useRef<HTMLElement | SVGElement | null>(null);
    const marker = useId().replace(/:/g, '');
    const items: Selectable[] = figure.kind === 'orbit' ? [figure.data.center, ...figure.data.objects] : figure.kind === 'timeline' ? figure.data.events.map(event => ({ ...event, description: `${event.start ?? '日期未知'}${event.end ? ` – ${event.end}` : ''}${event.group ? ` · ${event.group}` : ''}` })) : figure.kind === 'network' || figure.kind === 'flow' ? [...figure.data.nodes, ...figure.data.edges.map(e => ({ ...e, description: `${nodesLabel(figure.data.nodes, e.source)} ${figure.kind === 'flow' || e.directed ? '→' : '—'} ${nodesLabel(figure.data.nodes, e.target)}${e.back ? '（返回）' : ''}` }))] : figure.kind === 'hierarchy' ? figure.data.nodes : figure.kind === 'chart' ? figure.data.series.flatMap(s => s.points.map(p => ({ ...p, description: `${s.label}：${p.y === null ? '缺失' : `${p.y}${figure.data.unit ? ` ${figure.data.unit}` : ''}`}${p.low != null && p.high != null ? `（${p.low}–${p.high}）` : ''}` }))) : figure.data.spots;
    const current = items.find(i => i.id === (preview ?? selected));
    const activate = useCallback((id: string, target: HTMLElement | SVGElement) => { trigger.current = target; setSelected(s => s === id ? null : id); }, []);
    const failEngine = useCallback(() => setEngineFailed(true), []);
    const key = (e: KeyboardEvent<SVGElement>, id: string) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            activate(id, e.currentTarget);
        }
        else if (e.key === ' ')
            e.preventDefault();
    };
    const props = (item: Item, i: number, extra?: string) => ({
        role: 'button' as const, tabIndex: 0, 'aria-label': item.label, 'aria-pressed': selected === item.id, className: cx(styles.item, tone(i, item.tone), selected === item.id && styles.active, extra), onMouseEnter: () => setPreview(item.id), onMouseLeave: () => setPreview(null), onFocus: () => setPreview(item.id), onBlur: () => setPreview(null), onClick: (e: React.MouseEvent<SVGElement>) => activate(item.id, e.currentTarget), onKeyDown: (e: KeyboardEvent<SVGElement>) => key(e, item.id), onKeyUp: (e: KeyboardEvent<SVGElement>) => {
            if (e.key === ' ') {
                e.preventDefault();
                activate(item.id, e.currentTarget);
            }
        }
    });
    const close = () => { setSelected(null); setPreview(null); trigger.current?.focus(); };
    let graphic: ReactNode = null;
    let height = 400;
    if (figure.kind === 'orbit') {
        const { center, rings, objects } = figure.data;
        const sizes = rings.map((_, i) => 55 + i * (135 / Math.max(1, rings.length - 1)));
        graphic = <>{rings.map((r, i) => <ellipse key={r.id} className={styles.orbitRing} cx="400" cy="200" rx={sizes[i] * 1.65} ry={sizes[i]}/>)}<g {...props(center, 0)}>
      <circle className={styles.orbitCenter} cx="400" cy="200" r="25"/>
      <text className={styles.nodeLabel} x="400" y="205" textAnchor="middle">{shortLabel(center.label)}</text>
    </g>{objects.map((o, i) => {
                const ri = rings.findIndex(r => r.id === o.ring);
                const peers = objects.filter(p => p.ring === o.ring);
                const angle = (o.angle ?? (360 * peers.indexOf(o) / peers.length - 90)) * Math.PI / 180;
                const x = 400 + Math.cos(angle) * sizes[ri] * 1.65, y = 200 + Math.sin(angle) * sizes[ri];
                return <g key={o.id} {...props(o, i)}>{o.appearance === 'ringed' && <ellipse className={styles.planetRing} cx={x} cy={y} rx="20" ry="6"/>}<circle className={styles.planet} cx={x} cy={y} r="11"/>
        <circle className={styles.planetHighlight} cx={x - 3} cy={y - 3} r="3"/>
        <text className={styles.nodeLabel} x={x} y={y - 17} textAnchor="middle">{shortLabel(o.label)}</text>
      </g>;
            })}</>;
    }
    else if (figure.kind === 'timeline') {
        const { events, scale } = figure.data;
        height = Math.max(220, events.length * 48 + 80);
        const known = events.filter(e => e.start);
        const times = known.flatMap(e => [dateValue(e.start!), ...(e.end ? [dateValue(e.end)] : [])]);
        const min = Math.min(...times), max = Math.max(...times);
        const px = (s: string) => 180 + (dateValue(s) - min) / Math.max(1, max - min) * 550;
        const dates = known.flatMap(event => [event.start!, ...(event.end ? [event.end] : [])]);
        const firstDate = dates.reduce((first, value) => dateValue(value) < dateValue(first) ? value : first, dates[0]);
        const lastDate = dates.reduce((last, value) => dateValue(value) > dateValue(last) ? value : last, dates[0]);
        graphic = <>{scale === 'calendar' && dates.length > 0 && <g>
          <line className={styles.axis} x1="180" x2="730" y1={height - 25} y2={height - 25}/>
          <text className={styles.nodeLabel} x="180" y={height - 8} textAnchor="middle">{firstDate}</text>
          {min !== max && <text className={styles.nodeLabel} x="730" y={height - 8} textAnchor="middle">{lastDate}</text>}
        </g>}{events.map((e, i) => {
                const x = scale === 'calendar' && e.start ? px(e.start) : scale === 'sequence' ? 180 + (i / Math.max(1, events.length - 1)) * 550 : 110;
                const y = 45 + i * 48;
                return <g key={e.id} {...props(e, i)}>{e.end && e.start && scale === 'calendar' && <line className={styles.edge} x1={x} x2={px(e.end)} y1={y} y2={y} strokeWidth="7"/>}<circle cx={x} cy={y} r="8"/>
        <text className={styles.nodeLabel} x={x > 550 ? x - 15 : x + 15} y={y + 4} textAnchor={x > 550 ? "end" : "start"}>{e.label.length > 18 ? `${e.label.slice(0, 18)}…` : e.label} · {e.start ? `${e.start}${e.end ? ` – ${e.end}` : ''}` : '日期未知'}
          {e.group ? ` · ${e.group.slice(0, 10)}` : ''}</text>
      </g>;
            })}</>;
    }
    else if (figure.kind === 'network' || figure.kind === 'flow') {
        const { nodes, edges } = figure.data;
        const positions = new Map<string, XY>();
        if (figure.kind === 'network')
            nodes.forEach((n, i) => { const a = 2 * Math.PI * i / nodes.length - Math.PI / 2; positions.set(n.id, { x: 400 + 270 * Math.cos(a), y: 200 + 150 * Math.sin(a) }); });
        else {
            const levels = new Map<string, number>();
            for (let j = 0; j < nodes.length; j++)
                nodes.forEach(n => {
                    const incoming = edges.filter(e => !e.back && e.target === n.id);
                    if (incoming.every(e => levels.has(e.source)))
                        levels.set(n.id, incoming.length ? 1 + Math.max(...incoming.map(e => levels.get(e.source)!)) : 0);
                });
            const max = Math.max(0, ...levels.values());
            const counts = new Map<number, number>();
            nodes.forEach(n => counts.set(levels.get(n.id)!, (counts.get(levels.get(n.id)!) ?? 0) + 1));
            height = Math.max(300, Math.max(...counts.values()) * 85 + 70);
            const indices = new Map<number, number>();
            nodes.forEach(n => { const l = levels.get(n.id) ?? 0, idx = indices.get(l) ?? 0; indices.set(l, idx + 1); positions.set(n.id, { x: 90 + l * 620 / Math.max(1, max), y: (idx + 1) * height / ((counts.get(l) ?? 1) + 1) }); });
        }
        const adjacent = selected ? edges.filter(e => e.source === selected || e.target === selected).map(e => e.id) : [];
        graphic = <>
      <defs>
        <marker id={marker} markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
          <path d="M0 0 L8 4 L0 8 Z" fill="currentColor"/>
        </marker>
      </defs>{edges.map((e, i) => {
                const a = positions.get(e.source)!, b = positions.get(e.target)!;
                const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
                const x1 = a.x + dx / len * 25, y1 = a.y + dy / len * 25, x2 = b.x - dx / len * 25, y2 = b.y - dy / len * 25;
                const path = e.source === e.target ? `M${a.x - 12},${a.y - 20} C${a.x - 70},${a.y - 100} ${a.x + 70},${a.y - 100} ${a.x + 12},${a.y - 20}` : e.back ? `M${x1},${y1} Q${(x1 + x2) / 2},${Math.max(12, Math.min(y1, y2) - 65)} ${x2},${y2}` : `M${x1},${y1} L${x2},${y2}`;
                return <g key={e.id} {...props(e, i, cx(styles.edge, adjacent.includes(e.id) && styles.related))}>
          <path className={styles.edgeHit} d={path} fill="none" stroke="transparent" strokeWidth="20" pointerEvents="stroke"/>
          <path d={path} fill="none" markerEnd={(figure.kind === 'flow' || e.directed) ? `url(#${marker})` : undefined}/>
          <text className={styles.edgeLabel} x={(x1 + x2) / 2} y={(y1 + y2) / 2 - (e.back ? 35 : 5)} textAnchor="middle">{e.label}
            {e.back ? '（返回）' : ''}</text>
        </g>;
            })}
      {nodes.map((n, i) => {
                const p = positions.get(n.id)!;
                return <g key={n.id} {...props(n, i)}>
          <circle cx={p.x} cy={p.y} r="23"/>
          <text className={styles.nodeLabel} x={p.x} y={p.y + 38} textAnchor="middle">{shortLabel(n.label)}</text>
        </g>;
            })}</>;
    }
    else if (figure.kind === 'hierarchy') {
        const { nodes } = figure.data;
        const root = nodes.find(n => !n.parent)!;
        const branch = (node: Item, path: string[]): ReactNode => {
            const children = nodes.filter(n => n.parent === node.id), open = !collapsed.has(node.id);
            return <li key={node.id}>
        <div className={styles.treeRow}>{children.length > 0 && <button className={styles.expand} aria-expanded={open} aria-label={`${open ? '收起' : '展开'}${node.label}`} onClick={() => setCollapsed(old => {
                        const next = new Set(old);
                        if (next.has(node.id))
                            next.delete(node.id);
                        else
                            next.add(node.id);
                        return next;
                    })}>{open ? '−' : '+'}</button>}<button className={cx(styles.listButton, selected === node.id && styles.active)} aria-pressed={selected === node.id} onMouseEnter={() => setPreview(node.id)} onMouseLeave={() => setPreview(null)} onFocus={() => setPreview(node.id)} onBlur={() => setPreview(null)} onClick={e => activate(node.id, e.currentTarget)}>{node.label}</button>
        {path.length > 0 && <span>{path.join(' / ')}</span>}
        </div>{open && children.length > 0 && <ul>{children.map(c => branch(c, [...path, node.label]))}</ul>}</li>;
        };
        graphic = <ul className={styles.tree}>{branch(root, [])}</ul>;
    }
    else if (figure.kind === 'hotspots') {
        const { shapes, spots } = figure.data;
        graphic = <>{shapes.map((s, i) => s.kind === 'rect' ? <rect key={i} className={tone(i, s.tone)} x={s.x * 800} y={s.y * 400} width={s.width * 800} height={s.height * 400}/> : s.kind === 'ellipse' ? <ellipse key={i} className={tone(i, s.tone)} cx={(s.x + s.width / 2) * 800} cy={(s.y + s.height / 2) * 400} rx={s.width * 400} ry={s.height * 200}/> : <line key={i} className={cx(styles.edge, tone(i, s.tone))} x1={s.x * 800} y1={s.y * 400} x2={(s.x + s.width) * 800} y2={(s.y + s.height) * 400}/>)}
      {spots.map((s, i) => <g key={s.id} {...props(s, i)}>
        <circle cx={s.x * 800} cy={s.y * 400} r="13"/>
        <text className={styles.nodeLabel} x={s.x * 800 + (s.x > .7 ? -17 : 17)} y={s.y * 400 + 5} textAnchor={s.x > .7 ? "end" : "start"}>{shortLabel(s.label)}</text>
      </g>)}</>;
    }
    else {
        const { series, mode, x_label, y_label, unit } = figure.data;
        const points = series.flatMap(s => s.points);
        const values = points.flatMap(p => p.y === null ? [] : [p.y, ...(p.low != null ? [p.low] : []), ...(p.high != null ? [p.high] : [])]);
        const ymin = Math.min(0, ...values), ymax = Math.max(0, ...values), yr = ymax === ymin ? 1 : ymax - ymin;
        const labels = Array.from(new Set(points.map(p => p.label)));
        const xs = points.flatMap(p => p.x == null ? [] : [p.x]);
        const xmin = Math.min(...xs), xmax = Math.max(...xs);
        const x = (p: Point) => mode === 'scatter' ? 90 + ((p.x ?? xmin) - xmin) / Math.max(1e-9, xmax - xmin) * 630 : 90 + (labels.indexOf(p.label) + .5) * 630 / Math.max(1, labels.length);
        const y = (n: number) => 340 - (n - ymin) / yr * 290;
        graphic = <>
      <line className={styles.axis} x1="80" x2="730" y1="340" y2="340"/>
      <line className={styles.axis} x1="80" x2="80" y1="40" y2="340"/>{[0, 1, 2, 3, 4].map(i => {
                const v = ymin + yr * i / 4;
                return <g key={i}>
          <line className={styles.grid} x1="80" x2="730" y1={y(v)} y2={y(v)}/>
          <text className={styles.nodeLabel} x="72" y={y(v) + 4} textAnchor="end">{Number(v.toPrecision(4))}</text>
        </g>;
            })}<text className={styles.nodeLabel} x="400" y="390" textAnchor="middle">{x_label}</text>
      <text className={styles.nodeLabel} x="80" y="20">{y_label}
        {unit ? ` (${unit})` : ''}</text>{mode === 'scatter' && [0, 1, 2, 3, 4].map(i => <text key={i} className={styles.nodeLabel} x={90 + i * 630 / 4} y="360" textAnchor="middle">{Number((xmin + (xmax - xmin) * i / 4).toPrecision(4))}</text>)}
      {mode !== 'scatter' && labels.map((l, i) => <text key={l} className={styles.nodeLabel} x={90 + (i + .5) * 630 / Math.max(1, labels.length)} y="360" textAnchor="middle">{shortLabel(l)}</text>)}
      {series.map((s, si) => <g key={s.id} className={tone(si)}>{mode === 'line' && s.points.slice(1).map((p, i) => { const prev = s.points[i]; return p.y !== null && prev.y !== null ? <line key={p.id} className={styles.edge} x1={x(prev)} y1={y(prev.y)} x2={x(p)} y2={y(p.y)}/> : null; })}
        {s.points.map((p, i) => {
                    if (p.y === null)
                        return null;
                    const xx = x(p) + (mode === 'bar' ? (si - (series.length - 1) / 2) * Math.min(25, 400 / Math.max(1, labels.length * series.length)) : 0), yy = y(p.y), barWidth = Math.min(22, 400 / Math.max(1, labels.length * series.length));
                    return <g key={p.id} {...props(p, si)}>{mode === 'bar' ? <rect x={xx - barWidth / 2} y={Math.min(yy, y(0))} width={barWidth} height={Math.max(1, Math.abs(y(0) - yy))}/> : <circle cx={xx} cy={yy} r="7"/>}
              {p.low != null && p.high != null && <g className={styles.edge}>
                <line x1={xx} x2={xx} y1={y(p.low)} y2={y(p.high)}/>
                <line x1={xx - 5} x2={xx + 5} y1={y(p.low)} y2={y(p.low)}/>
                <line x1={xx - 5} x2={xx + 5} y1={y(p.high)} y2={y(p.high)}/>
              </g>}</g>;
                })}</g>)}</>;
    }
    const nativeGraphic = figure.kind === 'hierarchy' ? graphic : <svg className={styles.svg} viewBox={`0 0 800 ${height}`} aria-label={figure.title}>{graphic}</svg>;
    const rendererProps = { figure, selected, preview, onPreview: setPreview, onActivate: activate, onFailure: failEngine };
    const linearFlow = figure.kind === 'flow' && (() => {
        const { nodes, edges } = figure.data;
        if (nodes.length > 7 || edges.some(edge => edge.back) || edges.length !== nodes.length - 1) return false;
        const starts = nodes.filter(node => !edges.some(edge => edge.target === node.id));
        if (starts.length !== 1 || nodes.some(node => edges.filter(edge => edge.source === node.id).length > 1 || edges.filter(edge => edge.target === node.id).length > 1)) return false;
        const seen = new Set<string>();
        let id: string | undefined = starts[0].id;
        while (id && !seen.has(id)) { seen.add(id); id = edges.find(edge => edge.source === id)?.target; }
        return seen.size === nodes.length && !id;
    })();
    const shallowHierarchy = figure.kind === 'hierarchy' && figure.data.nodes.every(node => !node.parent || !figure.data.nodes.find(parent => parent.id === node.parent)?.parent);
    let engine: ReactNode = null;
    if (!engineFailed) {
        if (figure.kind === 'orbit') engine = <OrbitIllustration {...rendererProps} figure={figure}/>;
        else if (figure.kind === 'hotspots') engine = <HotspotIllustration {...rendererProps} figure={figure}/>;
        else if (figure.kind === 'chart' || (figure.kind === 'timeline' && figure.data.scale === 'calendar' && figure.data.events.some(event => event.start))) engine = <ChartIllustration {...rendererProps} figure={figure}/>;
        else if (figure.kind === 'network' || (figure.kind === 'flow' && !linearFlow)) engine = <GraphIllustration {...rendererProps} figure={figure}/>;
        else if ((figure.kind === 'timeline' && figure.data.scale === 'sequence') || figure.kind === 'flow' || (figure.kind === 'hierarchy' && shallowHierarchy)) engine = <InfographicIllustration {...rendererProps} figure={figure}/>;
    }
    return <figure className={styles.figure} style={getIllustrationVariables(figure.theme)} data-theme={figure.theme || 'atlas'} data-kind={figure.kind} onKeyDown={e => {
            if (e.key === 'Escape' && selected) {
                e.preventDefault();
                e.stopPropagation();
                close();
            }
        }}>
    <header className={styles.header}>
      <h3 className={styles.title}>{figure.title}</h3>
      <p className={styles.summary}>{figure.summary}</p>
    </header>
    <div className={styles.canvas}>
      <EngineBoundary key={figure.id} fallback={nativeGraphic} onFailure={failEngine}>{engine || nativeGraphic}</EngineBoundary>
    </div>
    {(figure.note || figure.kind === 'orbit' || figure.kind === 'timeline') && (
      <p className={styles.note}>
        {figure.kind === 'orbit' && '示意，非按比例。'}
        {figure.kind === 'timeline' && (figure.data.scale === 'calendar' ? '按实际时间间隔排列。' : '按事件顺序排列，间隔不表示时间。')}
        {figure.note && ` ${figure.note}`}
      </p>
    )}
    {figure.kind === 'chart' && !engine && <ul className={styles.legend} aria-label="数据系列">
        {figure.data.series.map((series, index) => <li key={series.id} className={tone(index)}>{series.label}</li>)}
    </ul>}
    {figure.kind === 'hierarchy' && engine && <details open={items.length <= 8 || undefined}><summary>查看层级结构</summary>{nativeGraphic}</details>}
    {figure.kind === 'chart' ? <details><summary>查看数据表</summary><div className={styles.tableWrap}>
        <table className={styles.table}>
          <caption>数据表</caption>
          <thead>
            <tr>
              <th>系列</th>
              <th>{figure.data.x_label}</th>
              <th>{figure.data.y_label}
                {figure.data.unit ? ` (${figure.data.unit})` : ''}</th>
              <th>区间</th>
            </tr>
          </thead>
          <tbody>{figure.data.series.flatMap(s => s.points.map(p => <tr key={p.id}>
            <th scope="row">{s.label}</th>
            <td>
              <button className={cx(styles.listButton, selected === p.id && styles.active)} aria-pressed={selected === p.id} onMouseEnter={() => setPreview(p.id)} onMouseLeave={() => setPreview(null)} onFocus={() => setPreview(p.id)} onBlur={() => setPreview(null)} onClick={e => activate(p.id, e.currentTarget)}>{p.label}
                {p.x != null ? ` (${p.x})` : ''}</button>
            </td>
            <td>{p.y === null ? '缺失' : p.y}</td>
            <td>{p.low != null && p.high != null ? `${p.low} – ${p.high}` : '—'}</td>
          </tr>))}</tbody>
        </table>
      </div></details> : figure.kind === 'hierarchy' ? null : <details open={items.length <= 8 || undefined}><summary>查看图中对象</summary><ul className={styles.list} aria-label="图中对象">{items.map((it, i) => <li key={it.id} className={styles.listItem}>
        <button className={cx(styles.listButton, tone(i, it.tone), selected === it.id && styles.active)} aria-pressed={selected === it.id} onMouseEnter={() => setPreview(it.id)} onMouseLeave={() => setPreview(null)} onFocus={() => setPreview(it.id)} onBlur={() => setPreview(null)} onClick={e => activate(it.id, e.currentTarget)}>{it.label}</button>
      </li>)}</ul></details>}
    {current && <div className={styles.detail} aria-live="polite">
      <strong className={styles.detailTitle}>{current.label}</strong>
      {current.description && <p>{current.description}</p>}
      {current.detail && <p>{current.detail}</p>}
      {selected && <button type="button" className={styles.close} onClick={close}>关闭详情</button>}
    </div>}
  </figure>;
}

class EngineBoundary extends Component<{ fallback: ReactNode; onFailure: () => void; children: ReactNode }, { failed: boolean }> {
    state = { failed: false };
    static getDerivedStateFromError() { return { failed: true }; }
    componentDidCatch() { this.props.onFailure(); }
    render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

class FigureBoundary extends Component<{ figure: Figure; children: ReactNode }, { failed: boolean }> {
    state = { failed: false };
    static getDerivedStateFromError() { return { failed: true }; }
    render() {
        if (this.state.failed) {
            return <figure className={styles.figure} style={getIllustrationVariables(this.props.figure.theme)}><header className={styles.header}><h3 className={styles.title}>{this.props.figure.title}</h3><p className={styles.summary}>{this.props.figure.summary}</p></header></figure>;
        }
        return this.props.children;
    }
}

export default function VisualizerFigure({ figure }: { figure: Figure }) {
    return <FigureBoundary key={figure.id} figure={figure}><FigureContent figure={figure} /></FigureBoundary>;
}
