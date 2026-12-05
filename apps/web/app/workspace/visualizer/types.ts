export type Item = {
    id: string;
    label: string;
    detail?: string;
    citations?: number[];
    evidence_label?: string;
    tone?: number;
};
export type Edge = {
    id: string;
    source: string;
    target: string;
    label: string;
    detail?: string;
    citations?: number[];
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
type OrbitData = {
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
type SpaceFeature<R extends string> = Item & {
    role: R;
    placement?: 'center' | 'top' | 'top_right' | 'right' | 'bottom_right' | 'bottom' | 'bottom_left' | 'left' | 'top_left';
};
export type SpaceStructureFigure = Base & {
    kind: 'space_scene';
    data: {
        layout: 'galaxy';
        target: string;
        morphology: 'spiral' | 'barred_spiral' | 'elliptical' | 'irregular';
        features: SpaceFeature<'core' | 'disk' | 'bar' | 'spiral_arm' | 'dust_lane' | 'halo' | 'star_forming_region' | 'companion'>[];
    } | {
        layout: 'nebula';
        target: string;
        morphology: 'diffuse' | 'shell' | 'bipolar' | 'filamentary';
        features: SpaceFeature<'cloud' | 'cavity' | 'shell' | 'lobe' | 'filament' | 'ionization_front' | 'star'>[];
    };
};
export type Figure = SpaceStructureFigure | (Base & ({
    kind: 'orbit';
    data: OrbitData;
} | {
    kind: 'space_scene';
    data: OrbitData & { layout: 'orbit' };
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
}));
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
const opt = (v: unknown, f: (v: any) => boolean) => v == null || f(v);
const array = (v: unknown, max = 200): v is O[] => Array.isArray(v) && v.length <= max;
const citations = (v: unknown): v is number[] => Array.isArray(v) && v.length > 0 && v.length <= 8 && v.every(n => Number.isSafeInteger(n) && n > 0) && new Set(v).size === v.length;
const item = (v: unknown): v is O => obj(v) && id(v.id) && text(v.label) && opt(v.citations, citations) && opt(v.detail, text) && opt(v.tone, t => Number.isInteger(t) && t >= 0 && t <= 5);
const unique = (v: O[]) => new Set(v.map(x => x.id)).size === v.length;
const fields = (v: O, required: string[], optional: string[] = []) => required.every(key => Object.hasOwn(v, key)) && Object.keys(v).every(key => required.includes(key) || optional.includes(key));
const safeText = (v: unknown, limit: number): v is string => typeof v === 'string' && !!v.trim() && Array.from(v).length <= limit && !/<[^>]*>|(?:https?:\/\/|www\.|file:|javascript:|data:|[a-z]:[\\/]|\\\\|(?:^|\s)(?:\.{1,2}[\\/]|~\/|\/[^\s]+))/i.test(v) && !/[\x00-\x08\x0b-\x1f]/.test(v);
const strictItem = (v: unknown, extra: string[] = []): v is O => obj(v) && fields(v, ['id', 'label'], ['detail', 'tone', 'citations', ...extra]) && opt(v.citations, citations) && id(v.id) && safeText(v.label, 100) && (!Object.hasOwn(v, 'detail') || safeText(v.detail, 500)) && (!Object.hasOwn(v, 'tone') || (Number.isInteger(v.tone) && v.tone >= 0 && v.tone <= 5));
const orbit = (d: O) => item(d.center) && array(d.rings, 30) && d.rings.length > 0 && d.rings.every(r => obj(r) && id(r.id) && opt(r.label, text)) && unique(d.rings) && array(d.objects, 100) && d.objects.every(o => item(o) && text(o.ring) && d.rings.some((r: O) => r.id === o.ring) && opt(o.angle, n => num(n) && n >= 0 && n < 360) && opt(o.appearance, a => ['rocky', 'gas', 'ice', 'ringed'].includes(a))) && unique([d.center, ...d.objects]);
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
        return orbit(d);
    if (v.kind === 'space_scene') {
        if (!fields(v, ['id', 'kind', 'title', 'summary', 'data'], ['section_line', 'theme', 'note']) || !safeText(v.title, 100) || !safeText(v.summary, 500) || (Object.hasOwn(v, 'note') && !safeText(v.note, 300)) || (Object.hasOwn(v, 'section_line') && (!Number.isInteger(v.section_line) || v.section_line <= 0)) || (Object.hasOwn(v, 'theme') && !['atlas', 'cosmos', 'field', 'ink'].includes(v.theme)))
            return false;
        if (d.layout === 'orbit')
            return fields(d, ['layout', 'center', 'rings', 'objects']) && strictItem(d.center) && array(d.rings, 12) && d.rings.length > 0 && d.rings.every(r => obj(r) && fields(r, ['id'], ['label']) && id(r.id) && (!Object.hasOwn(r, 'label') || safeText(r.label, 100))) && unique(d.rings) && array(d.objects, 60) && d.objects.length > 0 && d.objects.every(o => strictItem(o, ['ring', 'angle', 'appearance']) && d.rings.some((r: O) => r.id === o.ring) && (!Object.hasOwn(o, 'angle') || (num(o.angle) && o.angle >= 0 && o.angle < 360)) && (!Object.hasOwn(o, 'appearance') || ['rocky', 'gas', 'ice', 'ringed'].includes(o.appearance))) && unique([d.center, ...d.objects]);
        const morphologies = d.layout === 'galaxy' ? ['spiral', 'barred_spiral', 'elliptical', 'irregular'] : d.layout === 'nebula' ? ['diffuse', 'shell', 'bipolar', 'filamentary'] : [];
        const roles = d.layout === 'galaxy' ? ['core', 'disk', 'bar', 'spiral_arm', 'dust_lane', 'halo', 'star_forming_region', 'companion'] : ['cloud', 'cavity', 'shell', 'lobe', 'filament', 'ionization_front', 'star'];
        return fields(d, ['layout', 'target', 'morphology', 'features']) && safeText(d.target, 100) && morphologies.includes(d.morphology) && array(d.features, 12) && d.features.length > 0 && d.features.every(f => strictItem(f, ['role', 'placement']) && roles.includes(f.role) && (!Object.hasOwn(f, 'placement') || ['center', 'top', 'top_right', 'right', 'bottom_right', 'bottom', 'bottom_left', 'left', 'top_left'].includes(f.placement))) && unique(d.features);
    }
    if (v.kind === 'timeline')
        return ['sequence', 'calendar'].includes(d.scale) && array(d.events, 100) && d.events.length > 0 && d.events.every(e => item(e) && opt(e.start, date) && opt(e.end, date) && (!e.end || (e.start && e.end >= e.start)) && opt(e.group, text)) && unique(d.events);
    if (v.kind === 'network' || v.kind === 'flow') {
        if (!array(d.nodes, 100) || !d.nodes.length || !d.nodes.every(item) || !array(d.edges, 200) || !d.edges.every(e => obj(e) && id(e.id) && id(e.source) && id(e.target) && text(e.label) && opt(e.citations, citations) && opt(e.detail, text) && opt(e.directed, b => typeof b === 'boolean') && opt(e.back, b => typeof b === 'boolean') && d.nodes.some((n: O) => n.id === e.source) && d.nodes.some((n: O) => n.id === e.target)) || !unique([...d.nodes, ...d.edges]))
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
        if (!array(d.nodes, 100) || !d.nodes.length || !d.nodes.every(n => item(n) && opt(n.parent, text) && opt(n.evidence_label, label => citations(n.citations) && safeText(label, 18))) || !unique(d.nodes) || d.nodes.filter(n => !n.parent).length !== 1)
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
