import type { SpaceStructureFigure } from './types';

type Scene = SpaceStructureFigure['data'];
type Feature = Scene['features'][number];
export type Coordinate = { x: number; y: number };
type Pigment = 'gold' | 'blue' | 'rose' | 'cyan' | 'violet' | 'shadow';
export type SpaceMark = {
    feature: Feature;
    points: Coordinate[];
    anchor: Coordinate;
    pigment: Pigment;
    width: number;
    kind: 'cloud' | 'ribbon' | 'rim';
};

const turn = 2 * Math.PI;
const origin = { x: 480, y: 242 };
const directions = {
    right: 0, bottom_right: turn / 8, bottom: turn / 4, bottom_left: 3 * turn / 8,
    left: turn / 2, top_left: 5 * turn / 8, top: 3 * turn / 4, top_right: 7 * turn / 8,
};

export function textureSeed(value: string) {
    let state = 1;
    for (const character of value) state = (Math.imul(state, 31) + character.codePointAt(0)!) >>> 0;
    return () => {
        state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
        return state / 4294967296;
    };
}

function point(origin: Coordinate, angle: number, radius: number, flatten = 1): Coordinate {
    return { x: origin.x + radius * Math.cos(angle), y: origin.y + radius * Math.sin(angle) * flatten };
}

function sample(steps: number, calculate: (t: number) => Coordinate) {
    return Array.from({ length: steps + 1 }, (_, index) => calculate(index / steps));
}

function cloud(center: Coordinate, radius: number, flatten: number, phase: number, texture: number) {
    return sample(40, t => {
        const a = t * turn;
        const roughness = 1 + texture * (.58 * Math.sin(3 * a + phase) + .31 * Math.cos(5 * a - phase) + .11 * Math.sin(9 * a));
        return point(center, a, radius * roughness, flatten);
    });
}

function lobe(bearing: number, phase: number, span: number) {
    const x = Math.cos(bearing);
    const y = Math.sin(bearing);
    return sample(48, t => {
        const a = t * turn;
        const reach = (1 + Math.cos(a)) * .5;
        const ruffles = 1 + .13 * Math.sin(a * 7 + phase) + .08 * Math.cos(a * 11 - phase);
        const forward = 9 + reach * span;
        const across = Math.sin(a) * (19 + 58 * reach) * ruffles;
        return { x: origin.x + x * forward - y * across, y: origin.y + y * forward + x * across };
    });
}

export function trace(points: Coordinate[], close = false) {
    const coords = (p: Coordinate) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
    let path = `M${coords(points[0])}`;
    for (let i = 1; i < points.length - 1; i++) {
        const a = points[i], b = points[i + 1];
        path += `Q${coords(a)} ${coords({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 })}`;
    }
    return path + `L${coords(points[points.length - 1])}` + (close ? 'Z' : '');
}

export function dustStrands({ points, width, kind, pigment, feature }: SpaceMark) {
    if (width < 12 || pigment === 'shadow') return [];
    const next = textureSeed(feature.id);
    return [-.64, -.21, .23, .62].map((position, index) => {
        const start = Math.floor(points.length * next() * .23);
        const stop = points.length - Math.floor(points.length * next() * .22);
        const phase = next() * turn;
        return trace(points.slice(start, stop).map((p, offset) => {
            const i = offset + start;
            const prev = points[Math.max(0, i - 1)];
            const following = points[Math.min(points.length - 1, i + 1)];
            const dx = following.x - prev.x;
            const dy = following.y - prev.y;
            const length = Math.hypot(dx, dy) || 1;
            const shift = width * (position + .3 * Math.sin(i * .53 + phase) + .12 * Math.sin(i * 1.41 - phase));
            const feather = kind === 'cloud' ? .5 : 1 + index * .04;
            return { x: p.x - dy / length * shift * feather, y: p.y + dx / length * shift * feather };
        }));
    });
}

function mark(feature: Feature, points: Coordinate[], pigment: Pigment, width: number, kind: SpaceMark['kind'], anchor = points[Math.floor(points.length * .64)]): SpaceMark {
    return { feature, points, anchor, pigment, width, kind };
}

export function drawSpace(scene: Scene) {
    const seed = textureSeed(scene.target);
    const phase = seed() * turn;
    const roleCounts = new Map<Feature['role'], number>();
    for (const { role } of scene.features) roleCounts.set(role, (roleCounts.get(role) ?? 0) + 1);
    const seen = new Map<Feature['role'], number>();
    return scene.features.map(feature => {
        const index = seen.get(feature.role) ?? 0;
        const peers = roleCounts.get(feature.role) ?? 1;
        seen.set(feature.role, index + 1);
        const angle = phase + index * turn / peers;
        const placement = feature.placement;
        const bearing = placement && placement !== 'center' ? directions[placement] : angle;
        const offset = (radius: number, flatten = 1) => placement === 'center' ? origin : point(origin, bearing, radius, flatten);
        if (scene.layout === 'galaxy') {
            const elliptical = scene.morphology === 'elliptical';
            const irregular = scene.morphology === 'irregular';
            const barred = scene.morphology === 'barred_spiral';
            const flatten = elliptical ? .58 : .73;
            const roughness = irregular ? .24 : .055;
            const diskRadii = 214 - index * 14;
            const spiral = (start: number, size: number, sweep: number) => sample(32, t =>
                point(origin, start + sweep * (t + .045 * Math.sin(t * turn)), (barred ? 44 : 23) + size * t ** 1.17, flatten));
            switch (feature.role) {
                case 'core': {
                    const center = placement || peers > 1 ? offset(36, flatten) : origin;
                    return mark(feature, cloud(center, 43, .67, phase, .09), 'gold', 19, 'cloud', center);
                }
                case 'disk':
                    return mark(feature, cloud(origin, diskRadii, flatten, phase, roughness), elliptical ? 'gold' : 'blue', 49, 'cloud', point(origin, bearing, 158, flatten));
                case 'halo':
                    return mark(feature, cloud(origin, 249 - index * 10, flatten, phase, roughness / 2), 'violet', 52, 'cloud', point(origin, bearing, 221, flatten));
                case 'bar': {
                    const ends = sample(16, t => point(origin, bearing + (t < .5 ? Math.PI : 0), 116 * Math.abs(t - .5) * 2, .7));
                    return mark(feature, ends, 'gold', 20, 'ribbon', ends[12]);
                }
                case 'spiral_arm':
                    return mark(feature, spiral(bearing - 2.4, 209, 4.35), 'blue', 25, 'ribbon');
                case 'dust_lane':
                    return mark(feature, spiral(bearing - 2.58, 175, 3.9), 'shadow', 6, 'ribbon');
                case 'star_forming_region': {
                    const center = offset(136, flatten);
                    return mark(feature, cloud(center, 16, .75, bearing, .25), 'rose', 8, 'cloud', center);
                }
                case 'companion': {
                    const center = offset(228, .77);
                    return mark(feature, cloud(center, 43, .72, bearing, .21), 'gold', 22, 'cloud', center);
                }
            }
        }
        const outline = scene.morphology === 'shell' ? .2 : .46;
        const cloudFlatten = scene.morphology === 'filamentary' ? .43 : .69;
        const rim = (radius: number, spread: number, start = bearing) => sample(40, t => {
            const a = start + spread * t;
            const unevenness = 1 + .12 * Math.sin(3 * a + phase) + .068 * Math.cos(9 * a + phase) + .025 * Math.sin(19 * a);
            return point(origin, a, radius * unevenness, .86);
        });
        switch (feature.role) {
            case 'cloud':
                return mark(feature, cloud(offset(76, .56), Math.max(58, 196 - index * 19), cloudFlatten, bearing, outline), 'cyan', 42, 'cloud');
            case 'cavity':
                return mark(feature, cloud(offset(34), 65, .82, bearing, .27), 'shadow', 7, 'cloud', offset(26));
            case 'shell':
                return mark(feature, rim(Math.max(38, 181 - index * 20), placement && placement !== 'center' ? 2.45 : turn,
                    placement && placement !== 'center' ? bearing - 1.4 : phase), 'gold', 24, 'rim');
            case 'lobe': {
                const bipolar = scene.morphology === 'bipolar';
                return mark(feature, lobe(bearing, phase, bipolar ? 195 : 154), index % 2 ? 'rose' : 'violet', 29,
                    'cloud', offset(bipolar ? 148 : 116));
            }
            case 'ionization_front':
                return mark(feature, rim(Math.max(32, 162 - index * 15), 1.68, bearing - 1.07), 'cyan', 9, 'rim');
            case 'star': {
                const center = offset(index === 0 && !placement ? 0 : 51 + index * 21, .9);
                return mark(feature, cloud(center, 13, 1, phase, .03), 'gold', 9, 'cloud', center);
            }
            case 'filament':
                return mark(feature, rim(121 + 10 * (index % 3), 2.75, bearing - 1.48), 'rose', 12, 'ribbon');
            default:
                throw new Error('Unsupported space feature');
        }
    });
}
