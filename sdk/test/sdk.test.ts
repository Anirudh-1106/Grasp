import assert from "node:assert/strict";
import { test } from "node:test";

import { buildStatement, GraspTracker, StatementQueue, WritingAnalyzer } from "../src/index.js";
import type { Statement } from "../src/xapi.js";

test("attempt statement matches the server's xAPI mapping", () => {
  const s = buildStatement({
    type: "attempt", learnerId: "p_abc", courseId: "C1", homePage: "https://lms", objectId: "q1",
    skillId: "fractions", correct: false, attempt: 3, durationS: 41.5, hints: 2, hintBeforeAttempt: true,
    difficulty: 0.4, sessionId: "s1",
  });
  assert.equal(s.verb.id, "http://adlnet.gov/expapi/verbs/answered");
  assert.equal(s.result?.duration, "PT41.50S");
  const ext = s.context.extensions;
  assert.equal(ext["https://grasp.dev/xapi/ext/course"], "C1");
  assert.equal(ext["https://grasp.dev/xapi/ext/skill"], "fractions");
  assert.deepEqual((s.result as any).extensions, {
    "https://grasp.dev/xapi/ext/attempt": 3,
    "https://grasp.dev/xapi/ext/hints": 2,
    "https://grasp.dev/xapi/ext/hint-before-attempt": true,
  });
  assert.equal(s.actor.account.name, "p_abc");
});

test("writing analyzer: typed answer vs pasted answer", () => {
  const typed = new WritingAnalyzer();
  let t = 0;
  for (let i = 0; i < 20; i++) typed.record("insert", 1, i, (t += 300));
  typed.record("delete", 3, 10, (t += 4000));
  for (let i = 0; i < 5; i++) typed.record("insert", 1, 8 + i, (t += 250));
  const a = typed.summary();
  assert.equal(a.paste_ratio, 0);
  assert.ok(a.linearity < 1);
  assert.ok(a.revision_rate > 0);
  assert.equal(a.long_pauses, 1);

  const pasted = new WritingAnalyzer();
  pasted.record("paste", 200, 0, 1000);
  const b = pasted.summary();
  assert.equal(b.paste_ratio, 1);
  assert.equal(b.linearity, 1);
  assert.equal(b.final_length, 200);
});

test("queue batches, retries and bounds memory", async () => {
  const sent: Statement[][] = [];
  let fail = true;
  let clock = 0;
  const q = new StatementQueue({
    url: "http://x", batchSize: 2, maxQueue: 5, now: () => clock, baseBackoffMs: 1000,
    transport: async (_u, body) => { if (fail) return false; sent.push(JSON.parse(body)); return true; },
  });
  for (let i = 0; i < 7; i++) q.push(buildStatement({ type: "hint", learnerId: "p", courseId: "C", homePage: "h", objectId: `q${i}` }));
  assert.equal(q.size, 5);
  assert.equal(q.dropped, 2);
  assert.equal(await q.flush(), false);      // transport fails -> backoff 1 s
  fail = false;
  assert.equal(await q.flush(), false);      // still backing off
  clock = 1500;
  assert.equal(await q.flush(), true);
  assert.equal(sent[0].length, 2);
  assert.equal(sent[0][0].object.id, "q2");   // oldest two were dropped by the bound
  assert.equal(q.size, 3);
});

test("tracker numbers attempts per skill and carries writing summary", async () => {
  const sent: Statement[] = [];
  const tr = new GraspTracker({
    endpoint: "http://x", courseId: "C", learnerId: "p", homePage: "h", autoSession: false, batchSize: 50,
    transport: async (_u, body) => { sent.push(...JSON.parse(body)); return true; },
  });
  tr.trackAttempt({ itemId: "q1", skillId: "s", correct: false });
  tr.trackAttempt({ itemId: "q2", skillId: "s", correct: true, writing: { paste_ratio: 0.9, linearity: 0.97, revision_rate: 0, long_pauses: 0, mean_interval_ms: 10, edits: 1, final_length: 120, active_ms: 30 } });
  await tr.queue.flush();
  const ext = (s: Statement) => (s.result as any).extensions["https://grasp.dev/xapi/ext/attempt"];
  assert.deepEqual(sent.map(ext), [1, 2]);
  assert.equal(sent[1].context.extensions["https://grasp.dev/xapi/ext/paste_ratio"], 0.9);
  tr.stop();
});
