import type { Figure } from './types';

export type VisualizerRendererProps<T extends Figure = Figure> = {
  figure: T;
  selected: string | null;
  preview: string | null;
  onPreview: (id: string | null) => void;
  onActivate: (id: string, element: HTMLElement | SVGElement) => void;
  onFailure: () => void;
};
