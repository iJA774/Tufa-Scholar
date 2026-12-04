"use client";

import { useId } from "react";
import { getIllustrationStyle } from "./illustrationStyle";
import type { VisualizerRendererProps } from "./rendererTypes";
import type { Figure } from "./types";
import styles from "./Visualizer.module.css";

const width = 900;
const height = 430;

export default function HotspotIllustration({
  figure, selected, preview, onPreview, onActivate,
}: VisualizerRendererProps<Extract<Figure, { kind: "hotspots" }>>) {
  const { shapes, spots } = figure.data;
  const paper = getIllustrationStyle(figure.theme);
  const grid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const active = preview ?? selected;

  return (
    <svg className={styles.orbitPlate} viewBox={`0 0 ${width} ${height}`} role="group" aria-label={figure.title} data-engine="hotspot-plate">
      <defs>
        <pattern id={grid} width="24" height="24" patternUnits="userSpaceOnUse">
          <path d="M24 0H0V24" fill="none" stroke={paper.grid} strokeWidth=".8" />
        </pattern>
      </defs>
      <rect width={width} height={height} fill={paper.paper} />
      <rect width={width} height={height} fill={`url(#${grid})`} />
      <g aria-hidden="true">
        {shapes.map((shape, index) => {
          const x = shape.x * width;
          const y = shape.y * height;
          const span = shape.width * width;
          const depth = shape.height * height;
          const tone = paper.colors[shape.tone ?? index % paper.colors.length];
          const wash = { fill: tone, fillOpacity: .1, stroke: tone, strokeWidth: 1.45 };
          if (shape.kind === "line") {
            return <line key={index} x1={x} x2={x + span} y1={y} y2={y + depth} stroke={tone} strokeWidth="1.45" />;
          }
          return shape.kind === "ellipse" ? (
            <ellipse key={index} cx={x + span / 2} cy={y + depth / 2} rx={span / 2} ry={depth / 2} {...wash} />
          ) : (
            <rect key={index} x={x} y={y} width={span} height={depth} rx="2" {...wash} />
          );
        })}
      </g>
      {spots.map((spot, index) => {
        const tone = paper.colors[spot.tone ?? index % paper.colors.length];
        const right = spot.x < .71;
        const direction = right ? 1 : -1;
        const lift = spot.y < .12 ? 19 : -19;
        const targetWidth = Math.max(36, (spot.width ?? 0) * width);
        const targetHeight = Math.max(36, (spot.height ?? 0) * height);
        return (
          <g key={spot.id} className={styles.illustrationControl} transform={`translate(${spot.x * width} ${spot.y * height})`}
             role="button" tabIndex={0} aria-label={spot.label} aria-pressed={selected === spot.id}
             onPointerEnter={() => onPreview(spot.id)} onPointerLeave={() => onPreview(null)}
             onFocus={() => onPreview(spot.id)} onBlur={() => onPreview(null)}
             onClick={event => onActivate(spot.id, event.currentTarget)}
             onKeyDown={event => {
               if (event.key === " ") event.preventDefault();
               if (event.key === "Enter" && !event.repeat) onActivate(spot.id, event.currentTarget);
             }}
             onKeyUp={event => { if (event.key === " ") onActivate(spot.id, event.currentTarget); }}>
            <rect x={-targetWidth / 2} y={-targetHeight / 2} width={targetWidth} height={targetHeight}
                  fill={tone} fillOpacity={active === spot.id ? .12 : 0}
                  stroke={active === spot.id ? tone : "none"} strokeWidth="1.4" strokeDasharray="5 4" />
            <circle className={styles.illustrationFocus} r="18" fill="none" stroke={tone} strokeWidth="1.6" opacity={active === spot.id ? 1 : 0} />
            <circle r="10" fill={paper.paper} stroke={tone} strokeWidth="1.2" />
            <circle r="4" fill={tone} />
            {(active === spot.id || spots.length <= 12) && (
              <g className={styles.plateCallout} aria-hidden="true">
                <path d={`M${direction * 9} 0L${direction * 24} ${lift}h${direction * 15}`} stroke={tone} fill="none" />
                <text className={styles.plateLabel} x={direction * 44} y={lift + 4} textAnchor={right ? "start" : "end"}>
                  {spot.label.length > 14 ? `${spot.label.slice(0, 14)}…` : spot.label}
                </text>
              </g>
            )}
          </g>
        );
      })}
    </svg>
  );
}
