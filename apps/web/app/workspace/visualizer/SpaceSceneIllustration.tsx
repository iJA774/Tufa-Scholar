'use client';

import Image from 'next/image';
import { useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { VisualizerRendererProps } from './rendererTypes';
import { drawSpace, dustStrands, textureSeed, trace, type SpaceMark } from './spaceArtwork';
import type { SpaceStructureFigure } from './types';
import styles from './SpaceSceneIllustration.module.css';

const pigments = {
    gold: ['#fff0cc', '#eba56d', '#844959'],
    blue: ['#e0e8fa', '#9da8dc', '#515588'],
    rose: ['#ffdde9', '#ee8da9', '#814b74'],
    cyan: ['#e5feee', '#81c7be', '#385d75'],
    violet: ['#f3dffb', '#be90de', '#5d5289'],
    shadow: ['#31223c', '#221928', '#151229'],
} as const;

const observations = [
    {
        layout: 'galaxy',
        aliases: ['m51', 'm51a', 'messier51', 'ngc5194', 'whirlpoolgalaxy', '涡状星系', '涡旋星系', '漩涡星系', '旋涡星系'],
        src: '/visualizer/observations/m51.jpg',
        height: 888,
        alt: 'M51 的旋臂和尘埃带向外展开，小型伴星系位于画面右上方。',
        band: '哈勃 ACS · 可见光与近红外合成',
        source: 'https://esahubble.org/images/heic0506a/',
        credit: 'NASA, ESA, S. Beckwith (STScI), and The Hubble Heritage Team (STScI/AURA)',
    },
    {
        layout: 'nebula',
        aliases: ['casa', 'cassiopeiaa', '仙后座a', '仙后座a超新星遗迹'],
        src: '/visualizer/observations/cassiopeia-a.jpg',
        height: 1280,
        alt: '仙后座 A 的红橙色外壳围绕丝状结构，空腔中可见绿色环状结构。',
        band: '韦布 MIRI · 中红外滤镜合成',
        source: 'https://esawebb.org/images/weic2311a/',
        credit: 'NASA, ESA, CSA, D. Milisavljevic (Purdue University), T. Temim (Princeton University), I. De Looze (UGent), J. DePasquale (STScI)',
    },
] as const;

function observationFor({ layout, target }: SpaceStructureFigure['data']) {
    const key = target.normalize('NFKC').toLowerCase().replace(/[\s_-]+/g, '');
    return observations.find(asset => asset.layout === layout && asset.aliases.some(alias => alias === key));
}

const isDiffuseField = (mark: SpaceMark) => mark.kind === 'cloud' && mark.width >= 34;

function calloutLayout(marks: SpaceMark[]) {
    return [0, 1].flatMap(side => {
        const group = marks.filter((mark, index) => {
            const x = mark.anchor.x;
            const alignedSide = x >= 493 ? 1 : x <= 467 ? 0 : index % 2;
            return alignedSide === side;
        }).sort((a, b) => a.anchor.y - b.anchor.y);
        const min = 32;
        const max = 452;
        const spacing = 29;
        let last = min - spacing;
        return group.map((mark, index) => {
            const y = Math.min(max - (group.length - 1 - index) * spacing, Math.max(last + spacing, mark.anchor.y));
            last = y;
            return { mark, side, y };
        });
    });
}

function starField(seed: string) {
    const next = textureSeed(seed);
    return Array.from({ length: 145 }, () => ({
        x: next() * 960, y: next() * 484, radius: .28 + next() ** 2 * 1.28, opacity: .09 + .36 * next() ** 2,
    }));
}

function grain({ points, width, feature, kind }: SpaceMark) {
    const next = textureSeed(feature.id);
    return Array.from({ length: 90 }, () => {
        const p = points[Math.floor(next() * points.length)];
        const spread = width * (.16 + .61 * next());
        const angle = next() * Math.PI * 2;
        const x = p.x + Math.cos(angle) * spread;
        const y = p.y + Math.sin(angle) * spread;
        const r = .45 + next() ** 2 * (kind === 'cloud' ? 1.4 : 1.9);
        return `M${(x - r).toFixed(1)},${y.toFixed(1)}a${r.toFixed(1)},${r.toFixed(1)} 0 1 0 ${(2 * r).toFixed(1)},0a${r.toFixed(1)},${r.toFixed(1)} 0 1 0 -${(2 * r).toFixed(1)},0z`;
    }).join('');
}

export default function SpaceSceneIllustration({
    figure, selected, preview, onPreview, onActivate,
}: VisualizerRendererProps<SpaceStructureFigure>) {
    const prefix = useId().replace(/[^a-zA-Z0-9_-]/g, '');
    const labelControls = useRef(new Map<string, SVGGElement>());
    const [view, setView] = useState<'structure' | 'observation'>('structure');
    const [missing, setMissing] = useState(false);
    const active = preview ?? selected;
    const asset = observationFor(figure.data);
    const showingObservation = view === 'observation' && asset;
    const { callouts, layers, stars } = useMemo(() => {
        const marks = drawSpace(figure.data);
        const order = (mark: SpaceMark) => isDiffuseField(mark) ? 0 : mark.pigment === 'shadow' ? 2 : 1;
        return {
            callouts: calloutLayout(marks),
            layers: [...marks].sort((a, b) => order(a) - order(b) || b.width - a.width).map(mark => ({
                mark,
                path: trace(mark.points, mark.kind === 'cloud'),
                strands: isDiffuseField(mark) ? [] : dustStrands(mark),
                grain: mark.pigment === 'shadow' ? undefined : grain(mark),
            })),
            stars: starField(figure.data.target),
        };
    }, [figure.data]);

    function featureControl(mark: SpaceMark) {
        const id = mark.feature.id;
        const activateKey = (event: KeyboardEvent<SVGGElement>) => {
            if (event.key === ' ' || event.key === 'Enter') event.preventDefault();
            if (event.key === 'Enter' && !event.repeat) onActivate(id, event.currentTarget);
        };
        return {
            role: 'button',
            tabIndex: 0,
            'aria-label': mark.feature.label,
            'aria-pressed': selected === id,
            'data-space-feature': id,
            'data-highlighted': active === id,
            onFocus: () => onPreview(id),
            onBlur: () => onPreview(null),
            onPointerEnter: () => onPreview(id),
            onPointerLeave: () => onPreview(null),
            onClick: (event: React.MouseEvent<SVGGElement>) => onActivate(id, event.currentTarget),
            onKeyDown: activateKey,
            onKeyUp: (event: KeyboardEvent<SVGGElement>) => {
                if (event.key === ' ') onActivate(id, event.currentTarget);
            },
        };
    }

    return (
        <div className={styles.plate} data-engine="space-scene" data-space-layout={figure.data.layout}>
            {asset && <div className={styles.switcher} role="group" aria-label="天体场景视图">
                <button type="button" aria-pressed={!showingObservation} onClick={() => setView('structure')}>结构示意</button>
                <button type="button" aria-pressed={!!showingObservation} onClick={event => {
                    onPreview(null);
                    if (selected) onActivate(selected, event.currentTarget);
                    setView('observation');
                }}>观测图像</button>
            </div>}
            {showingObservation ? (
                <div data-space-observation="" className={styles.observation}>
                    {missing ? <p role="status">观测图像暂不可用。</p> : (
                        <Image src={asset.src} width={1280} height={asset.height} alt={asset.alt} unoptimized onError={() => setMissing(true)} />
                    )}
                    <div className={styles.credit}>
                        <span>{asset.band}</span>
                        <span><a href={asset.source} target="_blank" rel="noreferrer">{asset.credit}</a>{' · '}
                            <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a>
                        </span>
                    </div>
                </div>
            ) : (
                <svg className={styles.chart} viewBox="0 0 960 484" role="group" aria-label={figure.title}>
                    <defs>
                        <radialGradient id={`${prefix}-sky`} cx="50%" cy="51%" r="62%">
                            <stop stopColor={figure.data.layout === 'galaxy' ? '#222136' : '#242234'} />
                            <stop offset=".58" stopColor="#171725" />
                            <stop offset="1" stopColor="#13121c" />
                        </radialGradient>
                        {Object.entries(pigments).map(([name, [bright, light, dim]]) => (
                            <radialGradient key={name} id={`${prefix}-${name}`} cx=".46" cy=".54" r=".64">
                                <stop offset="0%" stopColor={bright} stopOpacity={name === 'shadow' ? '.68' : '.94'} />
                                <stop offset="32%" stopColor={light} stopOpacity=".72" />
                                <stop offset="70%" stopColor={dim} stopOpacity=".38" />
                                <stop offset="100%" stopColor={dim} stopOpacity="0" />
                            </radialGradient>
                        ))}
                        <filter id={`${prefix}-haze`} x="-70%" y="-70%" width="240%" height="240%">
                            <feGaussianBlur stdDeviation="10" />
                        </filter>
                    </defs>
                    <rect width="960" height="484" fill={`url(#${prefix}-sky)`} />
                    <g aria-hidden="true" pointerEvents="none" fill="#ddd9ef">
                        {stars.map((star, index) => <circle key={index} cx={star.x} cy={star.y} r={star.radius} opacity={star.opacity} />)}
                    </g>
                    <g aria-hidden="true">
                        {layers.map(({ mark, path, strands, grain: specks }) => {
                            const { feature, kind, pigment, width } = mark;
                            const [bright, light] = pigments[pigment];
                            const isArea = kind === 'cloud';
                            const isField = isDiffuseField(mark);
                            const outlined = active === feature.id;
                            const dimmed = active != null && !outlined;
                            return <g key={feature.id} className={styles.layer} opacity={dimmed ? .62 : 1}
                                onPointerEnter={() => onPreview(feature.id)} onPointerLeave={() => onPreview(null)}
                                onClick={() => {
                                    const control = labelControls.current.get(feature.id);
                                    if (control) {
                                        control.focus({ preventScroll: true });
                                        onActivate(feature.id, control);
                                    }
                                }}>
                                <path d={path} fill={isArea ? `url(#${prefix}-${pigment})` : 'none'} stroke={isField ? 'none' : light}
                                    strokeWidth={width} opacity={isField ? .53 : isArea ? .76 : .49} strokeLinecap="round" filter={`url(#${prefix}-haze)`}
                                    pointerEvents="none" />
                                <path d={path} fill={isArea ? `url(#${prefix}-${pigment})` : 'none'} stroke={light}
                                    strokeWidth={isArea ? 0 : Math.max(width * .34, 3)} opacity={isField ? .36 : isArea ? .74 : .29}
                                    strokeLinecap="round" pointerEvents="none" />
                                {strands.map((strand, index) => <path key={index} d={strand} fill="none"
                                    stroke={index % 2 === 0 ? light : bright} strokeWidth={1 + index * .95}
                                    opacity={isArea ? .11 : .23 - index * .026} strokeLinecap="round" pointerEvents="none" />)}
                                {specks && <path d={specks} fill={bright} opacity={isArea ? .19 : .43} pointerEvents="none" />}
                                {outlined && <path d={path} fill="none" className={styles.highlight} strokeLinecap="round" pointerEvents="none" />}
                                <path d={path} fill={isArea ? 'transparent' : 'none'} stroke="transparent"
                                    strokeWidth={isArea ? 12 : Math.max(width, 22)} pointerEvents={isArea ? 'all' : 'stroke'} />
                            </g>;
                        })}
                    </g>
                    <g aria-hidden="true" pointerEvents="none">
                        {callouts.map(({ mark: { feature, anchor }, y, side }) => {
                            const tip = side === 0 ? 234 : 726;
                            const elbow = side === 0 ? 263 : 697;
                            const shortLink = `M${anchor.x},${anchor.y} Q${elbow},${anchor.y} ${tip},${y}`;
                            return <g key={feature.id} className={styles.guide} data-highlighted={active === feature.id}>
                                <path d={shortLink} fill="none" className={styles.leader} />
                                <circle className={styles.anchor} cx={anchor.x} cy={anchor.y} r="3" />
                            </g>;
                        })}
                    </g>
                    <g>
                        {callouts.map(({ mark, y, side }) => {
                            const { feature } = mark;
                            const label = Array.from(feature.label);
                            const text = label.length > 12 ? `${label.slice(0, 11).join('')}…` : feature.label;
                            const width = Math.max(42, Array.from(text).reduce((sum, character) => sum + (/^[\u0000-\u00ff]$/.test(character) ? 10 : 17), 18));
                            const start = side === 0 ? 234 - width : 726;
                            return <g key={feature.id} {...featureControl(mark)} className={styles.callout} ref={element => {
                                if (element) labelControls.current.set(feature.id, element);
                                else labelControls.current.delete(feature.id);
                            }}>
                                <rect x={start} y={y - 13} width={width} height="26" rx="5" className={styles.target} />
                                <text x={side === 0 ? 224 : 736} y={y} textAnchor={side === 0 ? 'end' : 'start'}
                                    dominantBaseline="central" className={styles.label}>{text}</text>
                            </g>;
                        })}
                    </g>
                </svg>
            )}
        </div>
    );
}
