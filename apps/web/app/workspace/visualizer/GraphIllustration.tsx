'use client';

import { useEffect, useRef } from 'react';
import type { Graph, IEvent } from '@antv/g6';
import type { Figure } from './types';
import type { VisualizerRendererProps } from './rendererTypes';
import { getIllustrationStyle } from './illustrationStyle';
import styles from './Visualizer.module.css';

type GraphFigure = Extract<Figure, { kind: 'network' | 'flow' }>;
type Props = VisualizerRendererProps<GraphFigure>;

const shorten = (label: string) => label.length > 16 ? `${label.slice(0, 16)}…` : label;

/** G6 owns its canvas; the surrounding figure supplies the equivalent keyboard list. */
export default function GraphIllustration({ figure, selected, preview, onPreview, onActivate, onFailure }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const graphRef = useRef<Graph | null>(null);
  const callbacks = useRef({ onPreview, onActivate, onFailure });
  const selection = useRef({ selected, preview });
  callbacks.current = { onPreview, onActivate, onFailure };
  selection.current = { selected, preview };

  useEffect(() => {
    const graph = graphRef.current;
    if (!graph) return;
    const active = preview ?? selected;
    const adjacent = new Set(figure.data.edges.filter(edge => edge.source === active || edge.target === active).map(edge => edge.id));
    const states: Record<string, string[]> = {};
    for (const node of figure.data.nodes) states[node.id] = node.id === active ? ['selected'] : [];
    for (const edge of figure.data.edges) states[edge.id] = edge.id === active ? ['selected'] : adjacent.has(edge.id) ? ['related'] : [];
    void graph.setElementState(states, false).catch(() => {});
  }, [figure, selected, preview]);

  useEffect(() => {
    const host = container.current;
    if (!host) return;
    let disposed = false;
    let graph: Graph | null = null;
    let observer: ResizeObserver | null = null;
    const build = async () => {
      try {
        const { Graph: G6Graph, NodeEvent, EdgeEvent } = await import('@antv/g6');
        if (disposed) return;
        const palette = getIllustrationStyle(figure.theme);
        const width = Math.max(320, host.clientWidth);
        const height = Math.max(360, Math.min(720, 280 + figure.data.nodes.length * 14));
        const nodes = figure.data.nodes.map((node, index) => {
          const angle = (2 * Math.PI * index / figure.data.nodes.length) - Math.PI / 2;
          return {
            id: node.id,
            style: {
              x: width / 2 + Math.cos(angle) * width * 0.3,
              y: height / 2 + Math.sin(angle) * height * 0.3,
              fill: palette.colors[node.tone ?? index % palette.colors.length],
              labelText: shorten(node.label),
            },
          };
        });
        const edges = figure.data.edges.map(edge => ({
          id: edge.id,
          source: edge.source,
          target: edge.target,
          type: figure.kind === 'flow' ? (edge.back ? 'quadratic' : 'polyline') : 'line',
          style: {
            curveOffset: edge.back ? -55 : undefined,
            labelText: `${shorten(edge.label)}${edge.back ? '（返回）' : ''}`,
            endArrow: figure.kind === 'flow' || !!edge.directed,
            lineDash: edge.back ? [5, 4] : undefined,
          },
        }));
        const forward = figure.kind === 'flow' ? edges.filter((_, index) => !figure.data.edges[index].back) : edges;
        const back = figure.kind === 'flow' ? edges.filter((_, index) => figure.data.edges[index].back) : [];
        graph = new G6Graph({
          container: host,
          width,
          height,
          animation: false,
          autoFit: 'view',
          padding: 48,
          data: { nodes, edges: forward },
          layout: figure.kind === 'flow'
            ? { type: 'dagre', rankdir: 'LR', nodesep: 65, ranksep: 110, nodeSize: [48, 48] }
            : { type: 'force', width, height, maxIteration: 200, animation: false, preventOverlap: true, nodeSize: 46, nodeSpacing: 24, linkDistance: 145 },
          node: {
            style: {
              size: 42, stroke: palette.ink, lineWidth: 1.2,
              labelFill: palette.ink, labelFontFamily: palette.sans, labelFontSize: 13,
              labelPlacement: 'bottom', labelOffsetY: 8,
            },
            state: { selected: { stroke: palette.accent, lineWidth: 3 } },
          },
          edge: {
            style: {
              stroke: palette.line, lineWidth: 1.4,
              labelFill: palette.ink, labelFontFamily: palette.sans, labelFontSize: 11,
              labelAutoRotate: false, labelBackground: true, labelBackgroundFill: palette.paper,
              labelBackgroundPadding: [3, 5],
            },
            state: {
              selected: { stroke: palette.accent, lineWidth: 3 },
              related: { stroke: palette.accent, lineWidth: 2.5 },
            },
          },
          transforms: [{ type: 'process-parallel-edges', mode: 'bundle', distance: 26 }],
          behaviors: [],
        });
        const activeGraph = graph;
        const selectableIds = new Set([...figure.data.nodes, ...figure.data.edges].map(item => item.id));
        const eventId = (event: IEvent) => {
          if (!("target" in event) || !event.target || !("id" in event.target)) return null;
          const id = event.target.id;
          return typeof id === 'string' && selectableIds.has(id) ? id : null;
        };
        const activate = (event: IEvent) => {
          const id = eventId(event);
          if (id) callbacks.current.onActivate(id, host);
        };
        const enter = (event: IEvent) => {
          const id = eventId(event);
          if (id) callbacks.current.onPreview(id);
        };
        const leave = () => callbacks.current.onPreview(null);
        activeGraph.on(NodeEvent.CLICK, activate);
        activeGraph.on(EdgeEvent.CLICK, activate);
        activeGraph.on(NodeEvent.POINTER_ENTER, enter);
        activeGraph.on(EdgeEvent.POINTER_ENTER, enter);
        activeGraph.on(NodeEvent.POINTER_LEAVE, leave);
        activeGraph.on(EdgeEvent.POINTER_LEAVE, leave);
        await activeGraph.render();
        if (disposed) return;
        if (back.length) {
          activeGraph.addEdgeData(back);
          await activeGraph.draw();
          if (disposed) return;
          await activeGraph.fitView();
        }
        if (disposed) return;
        graphRef.current = activeGraph;
        const initial = selection.current.preview ?? selection.current.selected;
        if (initial) {
          const related = figure.data.edges.filter(edge => edge.source === initial || edge.target === initial);
          const states: Record<string, string[]> = { [initial]: ['selected'] };
          related.forEach(edge => { states[edge.id] = ['related']; });
          await activeGraph.setElementState(states, false);
        }
        observer = new ResizeObserver(() => {
          if (disposed || !graph || !host.clientWidth) return;
          graph.resize(host.clientWidth, height);
          void graph.fitView().catch(() => {});
        });
        observer.observe(host);
      } catch {
        if (!disposed) callbacks.current.onFailure();
      }
    };
    void build();
    return () => {
      disposed = true;
      observer?.disconnect();
      if (graphRef.current === graph) graphRef.current = null;
      graph?.destroy();
    };
  }, [figure]);

  return <div ref={container} className={styles.engineCanvas} data-engine="g6" role="img" aria-label={figure.title} tabIndex={-1} />;
}
