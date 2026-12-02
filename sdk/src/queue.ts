// Batching queue with exponential backoff and a best-effort flush when the page is hidden.

import type { Statement } from "./xapi.js";

export type Transport = (url: string, body: string, headers: Record<string, string>, keepalive: boolean) => Promise<boolean>;

export const fetchTransport: Transport = async (url, body, headers, keepalive) => {
  try {
    const r = await fetch(url, { method: "POST", body, headers: { "Content-Type": "application/json", ...headers }, keepalive });
    // 2xx: delivered. Other 4xx (except 429): the batch will never succeed, so drop it.
    return r.ok || (r.status >= 400 && r.status < 500 && r.status !== 429);
  } catch {
    return false;
  }
};

export interface QueueOptions {
  url: string;
  headers?: Record<string, string>;
  batchSize?: number;
  maxQueue?: number;
  transport?: Transport;
  now?: () => number;
  baseBackoffMs?: number;
  maxBackoffMs?: number;
}

export class StatementQueue {
  private items: Statement[] = [];
  private inflight = false;
  private failures = 0;
  private nextAttemptAt = 0;
  readonly opts: Required<QueueOptions>;
  dropped = 0;

  constructor(opts: QueueOptions) {
    this.opts = {
      headers: {}, batchSize: 25, maxQueue: 2000, transport: fetchTransport, now: () => Date.now(),
      baseBackoffMs: 2000, maxBackoffMs: 120_000, ...opts,
    };
  }

  get size(): number { return this.items.length; }

  push(s: Statement): void {
    this.items.push(s);
    const over = this.items.length - this.opts.maxQueue;
    if (over > 0) {
      this.items.splice(0, over);   // bounded memory: drop the oldest
      this.dropped += over;
    }
  }

  /** Send one batch. Returns true if the batch was delivered. */
  async flush(keepalive = false): Promise<boolean> {
    if (this.inflight || this.items.length === 0) return false;
    if (!keepalive && this.opts.now() < this.nextAttemptAt) return false;
    this.inflight = true;
    const batch = this.items.slice(0, this.opts.batchSize);
    let ok = false;
    try {
      ok = await this.opts.transport(this.opts.url, JSON.stringify(batch), this.opts.headers, keepalive);
    } finally {
      this.inflight = false;
    }
    if (ok) {
      this.items.splice(0, batch.length);
      this.failures = 0;
      this.nextAttemptAt = 0;
      return true;
    }
    this.failures += 1;
    const backoff = Math.min(this.opts.baseBackoffMs * 2 ** (this.failures - 1), this.opts.maxBackoffMs);
    this.nextAttemptAt = this.opts.now() + backoff;
    return false;
  }

  /** Best-effort send on page hide. sendBeacon cannot carry an Authorization header, so with a
   * token we use a keepalive fetch instead. */
  beacon(): void {
    if (!this.items.length) return;
    const canBeacon = typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function";
    if (canBeacon && !this.opts.headers.Authorization) {
      const batch = this.items.slice(0, this.opts.batchSize);
      if (navigator.sendBeacon(this.opts.url, new Blob([JSON.stringify(batch)], { type: "application/json" }))) {
        this.items.splice(0, batch.length);
        return;
      }
    }
    void this.flush(true);
  }
}
