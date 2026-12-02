import type { State } from "./api";

// State labels are identity, not status: they are shown as text with a glyph, never by color alone.
export const STATES: { id: State; label: string; glyph: string; meaning: string }[] = [
  { id: "drifting", label: "Drifting", glyph: "↘", meaning: "Engagement falling; at risk of not completing" },
  { id: "unproductive_struggle", label: "Stuck", glyph: "⟳", meaning: "Many attempts without progress on a skill" },
  { id: "hollow_mastery", label: "Check understanding", glyph: "?", meaning: "Practice finished unusually fast or by paste" },
  { id: "productive_struggle", label: "Working through it", glyph: "↗", meaning: "Struggling, but improving: leave alone" },
  { id: "on_track", label: "On track", glyph: "✓", meaning: "No action needed" },
];

export const stateInfo = (s: State) => STATES.find((x) => x.id === s) ?? STATES[4];

export const pct = (x: number, digits = 0) => `${(x * 100).toFixed(digits)}%`;
export const pp = (x: number, digits = 1) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(digits)} pp`;
