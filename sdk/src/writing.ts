// Writing-process analysis for a single answer box.
//
// Only aggregate numbers leave the browser: paste share, how "linear" the composition was
// (text typed start-to-finish, as when transcribing), revision rate and pause structure.
// The text itself is never stored or sent. These signals can be forged, so the server only
// ever uses them to schedule a learning check, never as evidence of misconduct.

export interface WritingSummary {
  paste_ratio: number;        // share of final characters that arrived by paste
  linearity: number;          // share of insertions made at the end of the text
  revision_rate: number;      // deleted characters / inserted characters
  long_pauses: number;        // gaps > 2 s between edits
  mean_interval_ms: number;   // mean gap between edits
  edits: number;
  final_length: number;
  active_ms: number;
}

export class WritingAnalyzer {
  private inserted = 0;
  private pasted = 0;
  private deleted = 0;
  private atEnd = 0;
  private insertions = 0;
  private lastT: number | null = null;
  private firstT: number | null = null;
  private intervals: number[] = [];
  private length = 0;

  /** Record an edit. `position` is the caret offset where it happened (before the edit). */
  record(kind: "insert" | "paste" | "delete", chars: number, position: number, t: number): void {
    if (this.firstT === null) this.firstT = t;
    if (this.lastT !== null) this.intervals.push(t - this.lastT);
    this.lastT = t;
    if (kind === "delete") {
      this.deleted += chars;
      this.length = Math.max(0, this.length - chars);
      return;
    }
    if (position >= this.length) this.atEnd += 1;
    this.insertions += 1;
    this.inserted += chars;
    if (kind === "paste") this.pasted += chars;
    this.length += chars;
  }

  summary(): WritingSummary {
    const n = this.intervals.length;
    const mean = n ? this.intervals.reduce((a, b) => a + b, 0) / n : 0;
    return {
      paste_ratio: this.length ? Math.min(1, this.pasted / Math.max(this.length, 1)) : 0,
      linearity: this.insertions ? this.atEnd / this.insertions : 0,
      revision_rate: this.inserted ? this.deleted / this.inserted : 0,
      long_pauses: this.intervals.filter((d) => d > 2000).length,
      mean_interval_ms: Math.round(mean),
      edits: this.insertions + (this.deleted > 0 ? 1 : 0),
      final_length: this.length,
      active_ms: this.firstT !== null && this.lastT !== null ? this.lastT - this.firstT : 0,
    };
  }

  reset(): void {
    Object.assign(this, new WritingAnalyzer());
  }
}

/** Attach to a <textarea>/<input>. Returns a function that yields the summary and detaches. */
export function observeTextInput(el: HTMLTextAreaElement | HTMLInputElement, now: () => number = () => performance.now()) {
  const a = new WritingAnalyzer();
  const selection = () => {
    const pos = el.selectionStart ?? el.value.length;
    return { pos, selLen: (el.selectionEnd ?? pos) - pos };
  };
  // Pastes are measured from the clipboard event (the only place every browser reports the
  // length); `beforeinput` handles typing and deletion and ignores paste/drop insertions.
  const onPaste = (e: ClipboardEvent) => {
    const len = e.clipboardData?.getData("text")?.length ?? 0;
    const { pos, selLen } = selection();
    if (selLen > 0) a.record("delete", selLen, pos, now());
    if (len > 0) a.record("paste", len, pos, now());
  };
  const onBeforeInput = (e: Event) => {
    const ie = e as InputEvent;
    if (ie.inputType === "insertFromPaste" || ie.inputType === "insertFromDrop") return;
    const { pos, selLen } = selection();
    if (ie.inputType.startsWith("delete")) {
      a.record("delete", Math.max(1, selLen), pos, now());
      return;
    }
    if (selLen > 0) a.record("delete", selLen, pos, now());
    a.record("insert", ie.data?.length ?? 1, pos, now());
  };
  el.addEventListener("paste", onPaste as EventListener);
  el.addEventListener("beforeinput", onBeforeInput);
  return () => {
    el.removeEventListener("paste", onPaste as EventListener);
    el.removeEventListener("beforeinput", onBeforeInput);
    return a.summary();
  };
}
