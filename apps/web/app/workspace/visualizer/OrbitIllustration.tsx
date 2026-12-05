"use client";

import { useId, type KeyboardEvent } from "react";
import { getIllustrationStyle } from "./illustrationStyle";
import type { VisualizerRendererProps } from "./rendererTypes";
import type { Figure, Item } from "./types";
import styles from "./Visualizer.module.css";

const center = { x: 500, y: 244 };
const rotation = -11;
const tilt = rotation * Math.PI / 180;
const appearances: Record<string, { radius: number; bands?: boolean }> = {
  rocky: { radius: 11 },
  gas: { radius: 20, bands: true },
  ice: { radius: 15, bands: true },
  ringed: { radius: 17, bands: true },
};

function markPosition(radius: number, angle: number) {
  const radians = angle * Math.PI / 180;
  const x = radius * Math.cos(radians);
  const y = radius * .49 * Math.sin(radians);
  return {
    x: center.x + x * Math.cos(tilt) - y * Math.sin(tilt),
    y: center.y + x * Math.sin(tilt) + y * Math.cos(tilt),
  };
}

export default function OrbitIllustration({
  figure, selected, preview, onPreview, onActivate,
}: VisualizerRendererProps<Extract<Figure, { kind: "orbit" }>>) {
  const { center: star, rings, objects } = figure.data;
  const paper = getIllustrationStyle(figure.theme);
  const prefix = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const active = preview ?? selected;
  const activeObject = objects.find(object => object.id === active);
  const orbitRadii = new Map(rings.map((ring, index) => [
    ring.id, 81 + index * 330 / Math.max(1, rings.length - 1),
  ]));

  function activateKey(event: KeyboardEvent<SVGGElement>, id: string) {
    if (event.key === " ") event.preventDefault();
    if (event.key === "Enter" && !event.repeat) onActivate(id, event.currentTarget);
  }

  function control(item: Item) {
    return {
      role: "button",
      tabIndex: 0,
      "aria-label": item.label,
      "aria-pressed": selected === item.id,
      className: styles.illustrationControl,
      onPointerEnter: () => onPreview(item.id),
      onPointerLeave: () => onPreview(null),
      onFocus: () => onPreview(item.id),
      onBlur: () => onPreview(null),
      onClick: (event: React.MouseEvent<SVGGElement>) => onActivate(item.id, event.currentTarget),
      onKeyDown: (event: KeyboardEvent<SVGGElement>) => activateKey(event, item.id),
      onKeyUp: (event: KeyboardEvent<SVGGElement>) => {
        if (event.key === " ") onActivate(item.id, event.currentTarget);
      },
    };
  }

  return (
    <svg className={styles.orbitPlate} viewBox="0 0 1000 488" role="group" aria-label={figure.title} data-engine="orbit-plate">
      <defs>
        <pattern id={`${prefix}-grain`} width="6" height="6" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r=".56" fill={paper.muted} fillOpacity=".19" />
        </pattern>
        <radialGradient id={`${prefix}-star`} cx="34%" cy="31%" r="72%">
          <stop offset="0%" stopColor="#f8d57f" />
          <stop offset="48%" stopColor="#e5a855" />
          <stop offset="100%" stopColor="#b86238" />
        </radialGradient>
        <pattern id={`${prefix}-engrave`} width="4" height="4" patternTransform="rotate(-26)" patternUnits="userSpaceOnUse">
          <path d="M0 0V4" stroke="#843f2e" strokeOpacity=".24" strokeWidth="1.4" />
        </pattern>
        <radialGradient id={`${prefix}-sunlight`}>
          <stop offset="0%" stopColor="#e9a845" stopOpacity=".18" />
          <stop offset="100%" stopColor="#e9a845" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="1000" height="488" fill={paper.paper} />
      <rect x="31" y="30" width="938" height="428" fill={`url(#${prefix}-grain)`} opacity=".28" />
      <g fill="none" stroke={paper.line} strokeWidth="1" aria-hidden="true">
        <path d="M31 50V30h21M948 30h21v20M31 438v20h21M948 458h21v-20" />
      </g>
      <g transform={`rotate(${rotation} ${center.x} ${center.y})`} aria-hidden="true">
        {rings.map(ring => {
          const radius = orbitRadii.get(ring.id)!;
          const highlighted = activeObject?.ring === ring.id;
          return (
            <ellipse
              key={ring.id}
              className={styles.engravedOrbit}
              cx={center.x}
              cy={center.y}
              rx={radius}
              ry={radius * .49}
              fill="none"
              stroke={highlighted ? paper.accent : paper.line}
              strokeWidth={highlighted ? 1.65 : .9}
              strokeOpacity={highlighted ? .9 : .69}
            />
          );
        })}
      </g>
      <g {...control(star)} transform={`translate(${center.x} ${center.y})`}>
        <circle r="71" fill={`url(#${prefix}-sunlight)`} pointerEvents="none" />
        <circle r="38" fill={`url(#${prefix}-star)`} stroke="#a15d34" strokeWidth="1" />
        <circle r="38" fill={`url(#${prefix}-engrave)`} pointerEvents="none" />
        <circle className={styles.illustrationFocus} r="44" fill="none" stroke={paper.accent} strokeWidth="2" opacity={active === star.id ? 1 : 0} />
        <text className={styles.plateLabel} x="0" y="62" textAnchor="middle">{star.label}</text>
      </g>
      {objects.map((object, index) => {
        const peers = objects.filter(peer => peer.ring === object.ring);
        const angle = object.angle ?? peers.indexOf(object) * 360 / peers.length + index * 39 - 75;
        const position = markPosition(orbitRadii.get(object.ring) ?? 81, angle);
        const treatment = appearances[object.appearance ?? "rocky"] ?? appearances.rocky;
        const radius = treatment.radius;
        const tone = paper.colors[object.tone ?? index % paper.colors.length];
        const stamp = `${prefix}-object-${index}`;
        const label = object.label.length > 14 ? `${object.label.slice(0, 14)}…` : object.label;
        const highlighted = active === object.id;
        const estimate = label.length * 10;
        const closeToCenter = Math.abs(position.x - center.x) < 125 && Math.abs(position.y - center.y) < 55;
        const rightSide = closeToCenter ? position.x > center.x : position.x + estimate + radius < 953;
        const leader = (radius + 14) * (rightSide ? 1 : -1);
        return (
          <g key={object.id} {...control(object)} transform={`translate(${position.x} ${position.y})`}>
            <defs>
              <radialGradient id={stamp} cx="36%" cy="31%" r="72%">
                <stop offset="0%" stopColor="#f4e9db" />
                <stop offset="47%" stopColor={tone} />
                <stop offset="100%" stopColor={tone} stopOpacity=".51" />
              </radialGradient>
              <clipPath id={`${stamp}-clip`}><circle r={radius} /></clipPath>
            </defs>
            <circle r={Math.max(19, radius + 6)} fill="transparent" />
            {object.appearance === "ringed" && (
              <ellipse rx={radius * 1.77} ry={radius * .45} transform="rotate(-24)" fill="none" stroke={tone} strokeWidth="2.5" strokeOpacity=".7" pointerEvents="none" />
            )}
            <circle r={radius} fill={`url(#${stamp})`} stroke={tone} strokeWidth=".9" />
            {treatment.bands && (
              <g clipPath={`url(#${stamp}-clip)`} opacity=".32" pointerEvents="none">
                <path d={`M-${radius} -4Q0 3 ${radius} -7 M-${radius} 3Q0 11 ${radius} 0 M-${radius} 10Q0 18 ${radius} 7`} stroke={paper.paper} strokeWidth="2.8" fill="none" />
              </g>
            )}
            <circle className={styles.illustrationFocus} r={radius + 5} fill="none" stroke={tone} strokeWidth="1.7" opacity={highlighted ? 1 : 0} />
            {(highlighted || objects.length <= 14) && (
              <g className={styles.plateCallout} aria-hidden="true">
                <path d={`M${leader * .68} -6H${leader}`} stroke={tone} fill="none" />
                <text className={styles.plateLabel} x={leader + (rightSide ? 4 : -4)} y="-1" textAnchor={rightSide ? "start" : "end"}>
                  {label}
                </text>
              </g>
            )}
          </g>
        );
      })}
    </svg>
  );
}
