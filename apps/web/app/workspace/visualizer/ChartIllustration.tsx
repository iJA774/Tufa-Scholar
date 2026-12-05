'use client';

import { useEffect, useMemo, useRef } from 'react';
import type { EChartsCoreOption, EChartsType } from 'echarts/core';
import type { Figure } from './types';
import type { VisualizerRendererProps } from './rendererTypes';
import { getIllustrationStyle } from './illustrationStyle';

type ChartFigure = Extract<Figure, { kind: 'chart' | 'timeline' }>;
type Palette = ReturnType<typeof getIllustrationStyle>;
type CoordinateApi = {
  coord: (value: (number | string)[]) => number[];
  value: (dimension: number) => number;
  barLayout: (options: { count: number; barGap: string; barCategoryGap: string; barMaxWidth: number }) =>
    { offsetCenter: number }[] | null | undefined;
};
type ChartEvent = { data?: unknown };
const pointSymbols = ["circle", "rect", "diamond", "triangle"] as const;
const linePatterns = ["solid", "dashed", "dotted"] as const;

let chartModules: Promise<typeof import('echarts/core')> | undefined;
function loadCharts() {
  if (!chartModules) {
    chartModules = Promise.all([
      import('echarts/core'),
      import('echarts/charts'),
      import('echarts/components'),
      import('echarts/renderers'),
    ]).then(([core, charts, components, renderers]) => {
      core.use([
        charts.BarChart, charts.LineChart, charts.ScatterChart, charts.CustomChart,
        components.GridComponent, components.LegendComponent, components.TooltipComponent,
        renderers.SVGRenderer,
      ]);
      return core;
    }).catch(error => {
      chartModules = undefined;
      throw error;
    });
  }
  return chartModules;
}

function timestamp(value: string) {
  const [year, month = 1, day = 1] = value.split('-').map(Number);
  const date = new Date(0);
  date.setUTCFullYear(year, month - 1, day);
  date.setUTCHours(0, 0, 0, 0);
  return date.getTime();
}

function axisDate(value: number, precision: number) {
  const date = new Date(value);
  const year = String(date.getUTCFullYear()).padStart(4, '0');
  if (precision === 1) return year;
  const month = String(date.getUTCMonth() + 1).padStart(2, '0');
  if (precision === 2) return `${year}-${month}`;
  return `${year}-${month}-${String(date.getUTCDate()).padStart(2, '0')}`;
}

function axes(style: Palette) {
  return {
    axisLine: { lineStyle: { color: style.line } },
    axisTick: { show: false },
    axisLabel: { color: style.muted, fontFamily: style.sans, fontSize: 11, hideOverlap: true },
    splitLine: { lineStyle: { color: style.grid, type: 'solid' } },
    nameTextStyle: { color: style.ink, fontFamily: style.sans, fontSize: 12 },
  };
}

function chartOption(figure: Extract<Figure, { kind: 'chart' }>, style: Palette, active: string | null) {
  const { mode, series, x_label, y_label, unit } = figure.data;
  const labels = Array.from(new Set(series.flatMap(s => s.points.map(p => p.label))));
  const allSeries: unknown[] = [];
  series.forEach((s, seriesIndex) => {
    const color = style.colors[seriesIndex % style.colors.length];
    const byLabel = new Map(s.points.map(point => [point.label, point]));
    const data = mode === 'scatter'
      ? s.points.map(point => ({ id: point.id, name: point.label, value: [point.x, point.y], itemStyle: { color, borderColor: point.id === active ? style.ink : color, borderWidth: point.id === active ? 3 : 0 } }))
      : labels.map(label => {
        const point = byLabel.get(label);
        return point ? { id: point.id, name: label, value: point.y, itemStyle: { color, borderColor: point.id === active ? style.ink : color, borderWidth: point.id === active ? 3 : 0 } } : { value: null };
      });
    allSeries.push({
      id: s.id, name: s.label, type: mode, data,
      barCategoryGap: '40%', barGap: '0%', barMaxWidth: 34,
      symbol: pointSymbols[seriesIndex % pointSymbols.length],
      symbolSize: 8, showSymbol: true, connectNulls: false,
      lineStyle: { color, width: 2, type: linePatterns[seriesIndex % linePatterns.length] }, itemStyle: { color },
      emphasis: { focus: 'none', scale: false, itemStyle: { borderColor: style.ink, borderWidth: 3 } },
    });
    const intervals = s.points.flatMap(point => point.low != null && point.high != null && point.y != null
      ? [{ id: point.id, value: [mode === 'scatter' ? point.x : labels.indexOf(point.label), point.low, point.high] }]
      : []);
    if (intervals.length) {
      allSeries.push({
        type: 'custom', silent: true, tooltip: { show: false }, data: intervals, encode: { x: 0, y: [1, 2] },
        renderItem: (_params: unknown, api: CoordinateApi) => {
          const x = api.value(0);
          const low = api.coord([x, api.value(1)]);
          const high = api.coord([x, api.value(2)]);
          const columns = mode === 'bar'
            ? api.barLayout({ count: series.length, barGap: '0%', barCategoryGap: '40%', barMaxWidth: 34 })
            : null;
          const offset = columns?.[seriesIndex]?.offsetCenter ?? 0;
          const line = (x1: number, y1: number, x2: number, y2: number) => ({ type: 'line', shape: { x1, y1, x2, y2 }, style: { stroke: style.ink, lineWidth: 1.3 } });
          return { type: 'group', children: [
            line(low[0] + offset, low[1], high[0] + offset, high[1]),
            line(low[0] + offset - 4, low[1], low[0] + offset + 4, low[1]),
            line(high[0] + offset - 4, high[1], high[0] + offset + 4, high[1]),
          ] };
        },
      });
    }
  });
  return {
    animation: false,
    backgroundColor: 'transparent',
    textStyle: { fontFamily: style.sans },
    grid: { left: 59, right: 33, top: 45, bottom: 77, containLabel: true },
    legend: { bottom: 12, itemGap: 18, itemWidth: 18, itemHeight: 9, selectedMode: false,
      textStyle: { color: style.muted, fontFamily: style.sans, fontSize: 12 },
      data: series.map(item => item.label) },
    tooltip: {
      trigger: 'item', renderMode: 'richText', confine: true, borderColor: style.line, backgroundColor: style.paper,
      textStyle: { color: style.ink, fontFamily: style.sans, fontSize: 12 },
      formatter: (event: ChartEvent) => {
        const id = eventId(event);
        for (const row of series) {
          const point = row.points.find(entry => entry.id === id);
          if (!point || point.y === null) continue;
          const name = [row.label, point.label].join(' · ');
          return `${name}\n${point.y}${unit ? ` ${unit}` : ''}`;
        }
        return '';
      },
    },
    xAxis: { ...axes(style), type: mode === 'scatter' ? 'value' : 'category', data: mode === 'scatter' ? undefined : labels, name: x_label, nameLocation: 'middle', nameGap: 37, boundaryGap: mode === 'bar', splitLine: { show: false } },
    yAxis: { ...axes(style), type: 'value', name: unit ? `${y_label} (${unit})` : y_label, nameLocation: 'end', nameGap: 17, scale: mode !== 'bar' },
    series: allSeries,
  } as unknown as EChartsCoreOption;
}

function timelineOption(figure: Extract<Figure, { kind: 'timeline' }>, style: Palette, active: string | null) {
  const events = figure.data.events.filter(event => event.start);
  const dates = events.flatMap(event => [event.start!, ...(event.end ? [event.end] : [])]);
  const precision = dates.length ? Math.min(...dates.map(date => date.split('-').length)) : 1;
  const data = events.map((event, index) => ({
    id: event.id,
    value: [timestamp(event.start!), timestamp(event.end ?? event.start!), index],
    itemStyle: { color: style.colors[(event.tone ?? index) % style.colors.length] },
  }));
  return {
    animation: false,
    useUTC: true,
    backgroundColor: 'transparent',
    grid: { left: 32, right: 38, top: 18, bottom: 42, containLabel: true },
    xAxis: { ...axes(style), type: 'time', axisLabel: { ...axes(style).axisLabel, formatter: (value: number) => axisDate(value, precision) } },
    yAxis: { ...axes(style), type: 'category', inverse: true, data: events.map(event => `${event.label} · ${event.start}${event.end ? ` – ${event.end}` : ''}${event.group ? ` · ${event.group}` : ''}`), axisLine: { show: false }, axisLabel: { ...axes(style).axisLabel, width: 190, overflow: 'truncate' }, splitLine: { show: false } },
    series: [{
      type: 'custom', data, encode: { x: [0, 1], y: 2 },
      renderItem: (params: { dataIndex: number }, api: CoordinateApi) => {
        const start = api.coord([api.value(0), api.value(2)]);
        const end = api.coord([api.value(1), api.value(2)]);
        const event = events[params.dataIndex];
        const color = style.colors[(event.tone ?? params.dataIndex) % style.colors.length];
        return { type: 'group', children: [
          { type: 'line', shape: { x1: start[0], y1: start[1], x2: end[0], y2: end[1] }, style: { stroke: color, lineWidth: 5, lineCap: 'round' } },
          { type: 'circle', shape: { cx: start[0], cy: start[1], r: event.id === active ? 7 : 5 }, style: { fill: color, stroke: event.id === active ? style.ink : style.paper, lineWidth: event.id === active ? 2 : 1 } },
          ...(event.end ? [{ type: 'circle', shape: { cx: end[0], cy: end[1], r: 4 }, style: { fill: style.paper, stroke: color, lineWidth: 2 } }] : []),
        ] };
      },
    }],
  } as unknown as EChartsCoreOption;
}

function eventId(event: ChartEvent) {
  const data = event.data;
  if (!data || typeof data !== 'object' || !('id' in data)) return null;
  const id = data.id;
  return typeof id === 'string' ? id : null;
}

export default function ChartIllustration(props: VisualizerRendererProps<ChartFigure>) {
  const { figure, selected } = props;
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<EChartsType | null>(null);
  const latest = useRef(props);
  latest.current = props;
  const style = useMemo(() => getIllustrationStyle(figure.theme), [figure.theme]);
  const option = useMemo(() => figure.kind === 'chart'
    ? chartOption(figure, style, selected)
    : timelineOption(figure, style, selected), [figure, style, selected]);
  const currentOption = useRef(option);
  currentOption.current = option;
  const knownEvents = figure.kind === 'timeline' ? figure.data.events.filter(event => event.start).length : 0;
  const hasChart = figure.kind !== 'timeline' || knownEvents > 0;
  const height = figure.kind === 'timeline' ? Math.max(220, knownEvents * 40 + 75) : 380;

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    let disposed = false;
    let observer: ResizeObserver | undefined;
    loadCharts().then(core => {
      if (disposed) return;
      const chart = core.init(element, undefined, { renderer: 'svg' });
      instance.current = chart;
      chart.on('mouseover', (event: ChartEvent) => latest.current.onPreview(eventId(event)));
      chart.on('mouseout', (event: ChartEvent) => { if (eventId(event)) latest.current.onPreview(null); });
      chart.on('globalout', () => latest.current.onPreview(null));
      chart.on('click', (event: ChartEvent) => {
        const id = eventId(event);
        if (id) latest.current.onActivate(id, element);
      });
      chart.setOption(currentOption.current, { notMerge: true });
      observer = new ResizeObserver(() => { if (!chart.isDisposed()) chart.resize(); });
      observer.observe(element);
    }).catch(() => { if (!disposed) latest.current.onFailure(); });
    return () => {
      disposed = true;
      observer?.disconnect();
      instance.current?.dispose();
      instance.current = null;
    };
  }, [figure.id, figure.kind, hasChart]);

  useEffect(() => {
    try { instance.current?.setOption(option, { notMerge: true }); }
    catch { latest.current.onFailure(); }
  }, [option]);

  if (!hasChart) return null;
  return <div ref={container} data-visualizer-chart={figure.kind} tabIndex={-1} role="img" aria-label={figure.title} style={{ width: '100%', height }} />;
}
