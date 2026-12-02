// Grasp tracker: in-platform telemetry only. No webcam, microphone, OS access or cross-tab data,
// and no text content. Visibility is the platform page's own Page Visibility state.

import { StatementQueue, type Transport } from "./queue.js";
import { observeTextInput, type WritingSummary } from "./writing.js";
import { buildStatement, type EventType, type StatementInput } from "./xapi.js";

export { buildStatement, isoDuration, VERBS, EXT } from "./xapi.js";
export { WritingAnalyzer, observeTextInput } from "./writing.js";
export { StatementQueue } from "./queue.js";
export type { WritingSummary, Transport, EventType, StatementInput };

export interface TrackerOptions {
  endpoint: string;              // e.g. https://grasp.college.edu/xapi/statements
  courseId: string;
  learnerId: string;             // pseudonymous id from the LTI launch, never an email
  token?: string;                // learner session token from the LTI launch
  homePage?: string;
  flushIntervalMs?: number;
  batchSize?: number;
  transport?: Transport;
  autoSession?: boolean;
}

export interface AttemptInput {
  itemId: string;
  skillId: string;
  correct: boolean;
  attempt?: number;
  durationS?: number;
  hints?: number;
  hintBeforeAttempt?: boolean;
  difficulty?: number;
  supervised?: boolean;
  writing?: WritingSummary;
}

function uid(): string {
  const c = (globalThis as { crypto?: Crypto }).crypto;
  return c?.randomUUID ? c.randomUUID() : Math.random().toString(36).slice(2) + Date.now().toString(36);
}

export class GraspTracker {
  readonly queue: StatementQueue;
  readonly sessionId = uid();
  private timer: ReturnType<typeof setInterval> | null = null;
  private hiddenSince: number | null = null;
  private attemptCounts = new Map<string, number>();
  private cleanups: Array<() => void> = [];

  constructor(private o: TrackerOptions) {
    this.queue = new StatementQueue({
      url: o.endpoint,
      headers: o.token ? { Authorization: `Bearer ${o.token}` } : {},
      batchSize: o.batchSize ?? 25,
      transport: o.transport,
    });
  }

  private emit(i: Omit<StatementInput, "learnerId" | "courseId" | "homePage">): void {
    this.queue.push(buildStatement({
      ...i, learnerId: this.o.learnerId, courseId: this.o.courseId,
      homePage: this.o.homePage ?? (typeof location !== "undefined" ? location.origin : "https://lms.local"),
      sessionId: i.sessionId ?? this.sessionId,
    }));
  }

  start(): this {
    if (this.o.autoSession !== false) this.emit({ type: "session_start" });
    this.timer = setInterval(() => void this.queue.flush(), this.o.flushIntervalMs ?? 5000);
    if (typeof document !== "undefined") {
      const onVis = () => {
        if (document.visibilityState === "hidden") {
          this.hiddenSince = Date.now();
          this.queue.beacon();
        } else if (this.hiddenSince !== null) {
          this.emit({ type: "visibility", extra: { hidden_s: Math.round((Date.now() - this.hiddenSince) / 1000) } });
          this.hiddenSince = null;
        }
      };
      const onHide = () => { this.emit({ type: "session_end" }); this.queue.beacon(); };
      document.addEventListener("visibilitychange", onVis);
      addEventListener("pagehide", onHide);
      this.cleanups.push(() => document.removeEventListener("visibilitychange", onVis),
        () => removeEventListener("pagehide", onHide));
    }
    return this;
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer);
    this.cleanups.forEach((f) => f());
    this.cleanups = [];
  }

  trackAttempt(a: AttemptInput): void {
    const key = `${a.skillId}`;
    const n = a.attempt ?? (this.attemptCounts.get(key) ?? 0) + 1;
    this.attemptCounts.set(key, n);
    const extra: Record<string, number | boolean> = {};
    if (a.supervised !== undefined) extra.supervised = a.supervised;
    if (a.writing) {
      extra.paste_ratio = Number(a.writing.paste_ratio.toFixed(3));
      extra.linearity = Number(a.writing.linearity.toFixed(3));
      extra.revision_rate = Number(a.writing.revision_rate.toFixed(3));
      extra.long_pauses = a.writing.long_pauses;
    }
    this.emit({
      type: "attempt", objectId: a.itemId, skillId: a.skillId, correct: a.correct, attempt: n,
      durationS: a.durationS, hints: a.hints ?? 0, hintBeforeAttempt: a.hintBeforeAttempt ?? false,
      difficulty: a.difficulty, extra,
    });
  }

  trackHint(itemId: string, skillId: string): void {
    this.emit({ type: "hint", objectId: itemId, skillId });
  }

  trackAssessment(itemId: string, scoreScaled: number): void {
    this.emit({ type: "assessment", objectId: itemId, scoreScaled });
  }

  /** Observe a video element: play, pause, seek, playback-rate changes. */
  observeVideo(video: HTMLVideoElement, itemId: string): () => void {
    const handlers: Array<[string, () => void]> = [
      ["play", () => this.emit({ type: "video", videoAction: "played", objectId: itemId, extra: { t: Math.round(video.currentTime) } })],
      ["pause", () => this.emit({ type: "video", videoAction: "paused", objectId: itemId, extra: { t: Math.round(video.currentTime) } })],
      ["seeked", () => this.emit({ type: "video", videoAction: "seeked", objectId: itemId, extra: { to: Math.round(video.currentTime) } })],
      ["ratechange", () => this.emit({ type: "video", videoAction: "ratechanged", objectId: itemId, extra: { rate: video.playbackRate } })],
    ];
    handlers.forEach(([e, h]) => video.addEventListener(e, h));
    const off = () => handlers.forEach(([e, h]) => video.removeEventListener(e, h));
    this.cleanups.push(off);
    return off;
  }

  /** Observe a written-answer box; call the returned function on submit to emit the summary. */
  observeWriting(el: HTMLTextAreaElement | HTMLInputElement, itemId: string, skillId?: string): () => WritingSummary {
    const done = observeTextInput(el);
    return () => {
      const s = done();
      this.emit({ type: "writing", objectId: itemId, skillId, extra: { ...s } });
      return s;
    };
  }

  emitRaw(type: EventType, extra: Record<string, number | string | boolean> = {}): void {
    this.emit({ type, extra });
  }
}

export function init(o: TrackerOptions): GraspTracker {
  return new GraspTracker(o).start();
}
