import type { Figure } from "./types";
import type { CSSProperties } from "react";

const paper = {
  paper: "#1b1924",
  ink: "#f4f0fc",
  muted: "#c7bdd6",
  line: "#706581",
  grid: "#3b3449",
  serif: 'Georgia, "Songti SC", SimSun, serif',
  sans: '"Segoe UI", "Microsoft YaHei", sans-serif',
};

const palettes = {
  atlas: { accent: "#c9b6f0", colors: ["#c9b6f0", "#8acfc4", "#dfb491", "#9cb6e6", "#d7a4b9", "#b9cb99"] },
  cosmos: { accent: "#e5bd96", colors: ["#e5bd96", "#89c7cf", "#d8b89e", "#c3addf", "#91abe1", "#b5d0a2"] },
  field: { accent: "#a7d3ba", colors: ["#a7d3ba", "#e0ab8f", "#95bbdc", "#c8a8d1", "#d8c38e", "#9bbab0"] },
  ink: { accent: "#d8cee8", colors: ["#d8cee8", "#a7bbdf", "#b6d1c3", "#d3aebd", "#d9c1a6", "#b6b6d0"] },
} as const;

export function getIllustrationStyle(theme: Figure["theme"] = "atlas") {
  return { ...paper, ...palettes[theme] };
}

export function getIllustrationVariables(theme?: Figure["theme"]): CSSProperties {
  const { paper, ink, muted, line, grid, accent, colors } = getIllustrationStyle(theme);
  return Object.fromEntries([
    ["--paper", paper], ["--ink", ink], ["--muted", muted], ["--line", line], ["--grid", grid], ["--accent", accent],
    ...colors.map((color, index) => [`--tone-${index}`, color]),
  ]) as CSSProperties;
}
