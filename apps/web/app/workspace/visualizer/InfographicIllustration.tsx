'use client';

import { useEffect, useRef } from 'react';
import type { Figure, Item } from './types';
import type { VisualizerRendererProps } from './rendererTypes';
import { getIllustrationStyle } from './illustrationStyle';
import styles from './Visualizer.module.css';

type TreeDatum = {label: string; children?: TreeDatum[]};
type InfographicFigure = Extract<Figure, {kind: 'timeline' | 'flow' | 'hierarchy'}>;

/** Templates are bundled and selected in code; report content is supplied only as data. */
function createOptions(figure: InfographicFigure) {
  if (figure.kind === 'hierarchy') {
    const nodes = figure.data.nodes;
    const indexItems = new Map<string, Item>();
    const tree = (item: Item, indexes: number[]): TreeDatum => {
      indexItems.set(indexes.join(','), item);
      const children = nodes.filter(node => node.parent === item.id).map((child, index) => tree(child, [...indexes, index]));
      return {label: item.label, ...(children.length ? {children} : {})};
    };
    const root = nodes.find(node => !node.parent)!;
    const rootData = tree(root, [0]);
    return {indexItems, template: 'hierarchy-tree-curved-line-rounded-rect-node', data: {root: rootData}};
  }
  if (figure.kind === 'flow') {
    const {nodes, edges} = figure.data;
    let next = nodes.find(node => !edges.some(edge => edge.target === node.id));
    const ordered: Array<{label: string; desc?: string; item: Item}> = [];
    let condition: string | undefined;
    while (next && ordered.length < nodes.length) {
      ordered.push({label: next.label, desc: condition, item: next});
      const edge = edges.find(candidate => candidate.source === next!.id);
      condition = edge?.label;
      next = nodes.find(node => node.id === edge?.target);
    }
    return {
      template: 'sequence-steps-simple',
      data: { sequences: ordered.map(({label, desc}) => ({label, ...(desc ? {desc} : {})})) },
      indexItems: new Map(ordered.map((row, index) => [String(index), row.item])),
    };
  }
  return {template: 'sequence-timeline-simple', data: {sequences: figure.data.events.map(event => ({
    label: event.label,
    desc: [event.start ? `${event.start}${event.end ? ` – ${event.end}` : ''}` : '日期未知', event.group].filter(Boolean).join(' · '),
  }))}, indexItems: new Map(figure.data.events.map((item, index) => [String(index), item]))};
}

export default function InfographicIllustration({figure, selected, preview, onPreview, onActivate, onFailure}: VisualizerRendererProps<InfographicFigure>) {
  const container = useRef<HTMLDivElement>(null);
  const callbacks = useRef({onPreview, onActivate, onFailure});
  callbacks.current = {onPreview, onActivate, onFailure};
  const selectedRef = useRef({selected, preview});
  selectedRef.current = {selected, preview};

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    let disposed = false;
    let instance: {destroy: () => void} | undefined;
    const cleanup: Array<() => void> = [];
    const config = createOptions(figure);
    const height = figure.kind === 'timeline' ? 100 + figure.data.events.length * 52
      : figure.kind === 'hierarchy' ? 228 : 184;
    void import('@antv/infographic').then(({Infographic, getFonts, registerFont}) => {
      if (disposed) return;
      // The package otherwise loads every bundled remote font on render, even when unused.
      for (const font of getFonts()) registerFont({ ...font, fontFamily: font.fontFamily.replace(/^["']|["']$/g, ''), baseUrl: '', fontWeight: {} });
      const palette = getIllustrationStyle(figure.theme);
      const chart = new Infographic({
        container: element, width: '100%', height, padding: [16, 24, 16, 24], editable: false,
        template: config.template, data: config.data, theme: 'dark',
        themeConfig: {
          colorBg: palette.paper, colorPrimary: palette.accent, palette: [...palette.colors],
          base: { text: { fill: palette.ink, 'font-family': 'Microsoft YaHei' } },
        },
      });
      instance = chart;
      chart.on('error', () => { if (!disposed) callbacks.current.onFailure(); });
      chart.on('rendered', () => {
        if (disposed) return;
        const labels = Array.from(element.querySelectorAll<SVGElement>('[data-element-type="item-label"]'));
        for (const label of labels) {
          const item = config.indexItems.get(label.getAttribute('data-indexes') || '');
          if (!item) continue;
          const parent = label.parentElement;
          const target = parent instanceof SVGElement && parent.tagName.toLowerCase() === 'g' && parent.getAttribute('data-element-type') !== 'items-group' ? parent : label;
          target.setAttribute('role', 'button');
          target.setAttribute('tabindex', '0');
          target.setAttribute('aria-label', item.label);
          target.setAttribute('aria-pressed', String(selectedRef.current.selected === item.id));
          target.setAttribute('data-visualizer-item', item.id);
          const enter = () => callbacks.current.onPreview(item.id);
          const leave = () => callbacks.current.onPreview(null);
          const click = () => callbacks.current.onActivate(item.id, target);
          const keydown = (event: Event) => {
            const key = (event as KeyboardEvent).key;
            if (key === 'Enter') { event.preventDefault(); click(); }
            else if (key === ' ') event.preventDefault();
          };
          const keyup = (event: Event) => { if ((event as KeyboardEvent).key === ' ') { event.preventDefault(); click(); } };
          target.addEventListener('pointerenter', enter); target.addEventListener('pointerleave', leave);
          target.addEventListener('focus', enter); target.addEventListener('blur', leave);
          target.addEventListener('click', click); target.addEventListener('keydown', keydown); target.addEventListener('keyup', keyup);
          cleanup.push(() => { target.removeEventListener('pointerenter', enter); target.removeEventListener('pointerleave', leave); target.removeEventListener('focus', enter); target.removeEventListener('blur', leave); target.removeEventListener('click', click); target.removeEventListener('keydown', keydown); target.removeEventListener('keyup', keyup); });
        }
      });
      chart.render();
    }).catch(() => { if (!disposed) callbacks.current.onFailure(); });
    return () => { disposed = true; cleanup.forEach(remove => remove()); instance?.destroy(); };
  }, [figure]);

  useEffect(() => {
    container.current?.querySelectorAll<SVGElement>('[data-visualizer-item]').forEach(item => {
      const id = item.getAttribute('data-visualizer-item');
      item.setAttribute('aria-pressed', String(id === selected));
      item.setAttribute('data-active', String(id === (preview ?? selected)));
    });
  }, [selected, preview]);

  return <div ref={container} className={styles.engineCanvas} data-engine="infographic" aria-label={figure.title}/>;
}
