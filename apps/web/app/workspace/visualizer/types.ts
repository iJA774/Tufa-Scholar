export type Item = {
    id: string;
    label: string;
    detail?: string;
    tone?: number;
};
export type Edge = {
    id: string;
    source: string;
    target: string;
    label: string;
    detail?: string;
    directed?: boolean;
    back?: boolean;
};
export type Point = Item & {
    x?: number;
    y: number | null;
    low?: number;
    high?: number;
};
type Base = {
    id: string;
    title: string;
    summary: string;
    section_line?: number;
    theme?: 'atlas' | 'cosmos' | 'field' | 'ink';
    note?: string;
};
export type Figure = Base & ({
    kind: 'orbit';
    data: {
        center: Item;
        rings: {
            id: string;
            label?: string;
        }[];
        objects: (Item & {
            ring: string;
            angle?: number;
            appearance?: string;
        })[];
    };
} | {
    kind: 'timeline';
    data: {
        scale: 'sequence' | 'calendar';
        events: (Item & {
            start?: string;
            end?: string;
            group?: string;
        })[];
    };
} | {
    kind: 'network';
    data: {
        nodes: Item[];
        edges: Edge[];
    };
} | {
    kind: 'flow';
    data: {
        nodes: Item[];
        edges: Edge[];
    };
} | {
    kind: 'hierarchy';
    data: {
        nodes: (Item & {
            parent?: string;
        })[];
    };
} | {
    kind: 'chart';
    data: {
        mode: 'bar' | 'line' | 'scatter';
        x_label: string;
        y_label: string;
        unit?: string;
        series: {
            id: string;
            label: string;
            points: Point[];
        }[];
    };
} | {
    kind: 'hotspots';
    data: {
        shapes: {
            kind: 'rect' | 'ellipse' | 'line';
            x: number;
            y: number;
            width: number;
            height: number;
            tone?: number;
        }[];
        spots: (Item & {
            x: number;
            y: number;
            width?: number;
            height?: number;
        })[];
    };
});
export type Visualization = {
    version: 1;
    status: 'unavailable' | 'ready' | 'empty' | 'failed' | 'pending' | 'running' | 'interrupted';
    figures: Figure[];
};
type O = Record<string, any>;
const obj = (v: unknown): v is O => !!v && typeof v === 'object' && !Array.isArray(v);
const text = (v: unknown): v is string => typeof v === 'string' && v.length > 0 && v.length <= 2000;
const id = (v: unknown): v is string => typeof v === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(v);
const num = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && Math.abs(v) <= 1e15;
const unit = (v: unknown): v is number => num(v) && v >= 0 && v <= 1;
const opt = (v: unknown, f: (v: any) => boolean) => v == null || f(v);
const array = (v: unknown, max = 200): v is O[] => Array.isArray(v) && v.length <= max;
const item = (v: unknown): v is O => obj(v) && id(v.id) && text(v.label) && opt(v.detail, text) && opt(v.tone, t => Number.isInteger(t) && t >= 0 && t <= 5);
const unique = (v: O[]) => new Set(v.map(x => x.id)).size === v.length;
const date = (v: unknown) => {
    if (!text(v) || !/^\d{4}(?:-\d{2}(?:-\d{2})?)?$/.test(v))
        return false;
    const [y, m = 1, d = 1] = v.split('-').map(Number);
    const t = new Date(0);
    t.setUTCFullYear(y, m - 1, d);
    return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d;
};
function valid(v: unknown): v is Figure {
    if (!obj(v) || !id(v.id) || !text(v.title) || !text(v.summary) || !obj(v.data) || !opt(v.note, text) || !opt(v.section_line, n => Number.isInteger(n) && n > 0) || !opt(v.theme, t => ['atlas', 'cosmos', 'field', 'ink'].includes(t)))
        return false;
    const d = v.data;
    if (v.kind === 'orbit')
        return item(d.center) && array(d.rings, 30) && d.rings.length > 0 && d.rings.every(r => obj(r) && id(r.id) && opt(r.label, text)) && unique(d.rings) && array(d.objects, 100) && d.objects.every(o => item(o) && text(o.ring) && d.rings.some((r: O) => r.id === o.ring) && opt(o.angle, n => num(n) && n >= 0 && n < 360) && opt(o.appearance, a => ['rocky', 'gas', 'ice', 'ringed'].includes(a))) && unique([d.center, ...d.objects]);
    if (v.kind === 'timeline')
        return ['sequence', 'calendar'].includes(d.scale) && array(d.events, 100) && d.events.length > 0 && d.events.every(e => item(e) && opt(e.start, date) && opt(e.end, date) && (!e.end || (e.start && e.end >= e.start)) && opt(e.group, text)) && unique(d.events);
    if (v.kind === 'network' || v.kind === 'flow') {
        if (!array(d.nodes, 100) || !d.nodes.length || !d.nodes.every(item) || !array(d.edges, 200) || !d.edges.every(e => obj(e) && id(e.id) && id(e.source) && id(e.target) && text(e.label) && opt(e.detail, text) && opt(e.directed, b => typeof b === 'boolean') && opt(e.back, b => typeof b === 'boolean') && d.nodes.some((n: O) => n.id === e.source) && d.nodes.some((n: O) => n.id === e.target)) || !unique([...d.nodes, ...d.edges]))
            return false;
        if (v.kind === 'flow') {
            const done = new Set<string>();
            for (let i = 0; i < d.nodes.length; i++) {
                const next = d.nodes.filter(n => !done.has(n.id) && d.edges.filter((e: O) => !e.back && e.target === n.id).every((e: O) => done.has(e.source)));
                if (!next.length)
                    break;
                next.forEach(n => done.add(n.id));
            }
            if (done.size !== d.nodes.length)
                return false;
        }
        return true;
    }
    if (v.kind === 'hierarchy') {
        if (!array(d.nodes, 100) || !d.nodes.length || !d.nodes.every(n => item(n) && opt(n.parent, text)) || !unique(d.nodes) || d.nodes.filter(n => !n.parent).length !== 1)
            return false;
        return d.nodes.every(n => {
            const seen = new Set<string>();
            let cur: O | undefined = n;
            while (cur) {
                if (seen.has(cur.id) || seen.size > 20)
                    return false;
                seen.add(cur.id);
                if (!cur.parent)
                    return true;
                cur = d.nodes.find((p: O) => p.id === cur!.parent);
            }
            return false;
        });
    }
    if (v.kind === 'chart')
        return ['bar', 'line', 'scatter'].includes(d.mode) && text(d.x_label) && text(d.y_label) && opt(d.unit, text) && array(d.series, 20) && d.series.length > 0 && d.series.every(s => obj(s) && id(s.id) && text(s.label) && array(s.points, 100) && s.points.every(p => item(p) && (p.y === null || num(p.y)) && opt(p.x, num) && (d.mode !== 'scatter' || num(p.x)) && ((p.low == null && p.high == null) || (num(p.low) && num(p.high) && num(p.y) && p.low <= p.y && p.y <= p.high)))) && unique([...d.series, ...d.series.flatMap(s => s.points)]);
    if (v.kind === 'hotspots')
        return array(d.shapes, 100) && d.shapes.every(s => obj(s) && ['rect', 'ellipse', 'line'].includes(s.kind) && unit(s.x) && unit(s.y) && unit(s.width) && unit(s.height) && s.x + s.width <= 1 && s.y + s.height <= 1 && opt(s.tone, t => Number.isInteger(t) && t >= 0 && t <= 5)) && array(d.spots, 100) && d.spots.every(s => item(s) && unit(s.x) && unit(s.y) && opt(s.width, unit) && opt(s.height, unit) && s.x - (s.width ?? 0) / 2 >= 0 && s.x + (s.width ?? 0) / 2 <= 1 && s.y - (s.height ?? 0) / 2 >= 0 && s.y + (s.height ?? 0) / 2 <= 1) && unique(d.spots);
    return false;
}
export function parseVisualization(value: unknown): Visualization | null {
    if (!obj(value) || value.version !== 1 || !['unavailable', 'ready', 'empty', 'failed', 'pending', 'running', 'interrupted'].includes(value.status) || !array(value.figures, 30))
        return null;
    const seen = new Set<string>();
    const figures = value.status === 'ready' ? value.figures.filter(valid).filter(f => {
        if (seen.has(f.id))
            return false;
        seen.add(f.id);
        return true;
    }) : [];
    return { version: 1, status: value.status, figures };
}
