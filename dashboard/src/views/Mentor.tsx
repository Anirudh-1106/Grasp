import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type Draft, type LearnerRow, type State, type Summary } from "../api";
import { pct, STATES, stateInfo } from "../states";

const CHANNEL: Record<string, string> = {
  mentor_call: "Call", mentor_message: "Message", study_plan_message: "Study plan",
};

export function Mentor({ course }: { course: string }) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [rows, setRows] = useState<LearnerRow[]>([]);
  const [filter, setFilter] = useState<State | "all">("all");
  const [open, setOpen] = useState<LearnerRow | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [capacity, setCapacity] = useState(40);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [s, r] = await Promise.all([
        api.get<Summary>("/dashboard/summary", { course_id: course }),
        api.get<LearnerRow[]>("/dashboard/learners", { course_id: course, limit: 5000 }),
      ]);
      setSummary(s);
      setRows(r);
      setLoaded(true);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [course]);
  useEffect(() => { void load(); }, [load]);

  const run = async (label: string, fn: () => Promise<unknown>) => {
    setBusy(label);
    setError(null);
    try { await fn(); await load(); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  const visible = useMemo(() => rows.filter((r) => filter === "all" || r.primary_state === filter), [rows, filter]);
  const proposed = summary?.interventions.proposed ?? 0;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Who needs you this week</h1>
          <p className="muted">
            Ordered by need, then by how much a check-in is expected to help. Holdout learners get the
            institution's usual support and are shown for awareness only.
          </p>
        </div>
        <div className="actions">
          <button onClick={() => run("detect", () => api.post("/detect/run", undefined, { course_id: course }))} disabled={!!busy}>
            {busy === "detect" ? "Updating…" : "Refresh states"}
          </button>
          <label className="inline">
            Calls available
            <input type="number" min={1} max={500} value={capacity} onChange={(e) => setCapacity(Number(e.target.value) || 1)} />
          </label>
          <button className="primary" disabled={!!busy}
            onClick={() => run("plan", () => api.post("/decide/outreach", { course_id: course, capacity }))}>
            {busy === "plan" ? "Planning…" : "Plan outreach"}
          </button>
        </div>
      </div>

      {error && <div className="banner error" role="alert">{error}</div>}

      {summary && (
        <section className="tiles" aria-label="Course summary">
          <Tile label="Learners" value={summary.learners}
            sub={`${summary.arms.treated ?? 0} with Grasp · ${summary.arms.holdout ?? 0} holdout`} />
          {STATES.slice(0, 3).map((s) => (
            <Tile key={s.id} label={`${s.glyph} ${s.label}`} value={summary.states[s.id] ?? 0} sub={s.meaning} />
          ))}
          <Tile label="Check-ins to review" value={proposed}
            sub={`${summary.interventions.approved ?? 0} approved · ${summary.interventions.overridden ?? 0} overridden`} />
          <Tile label="Tutor sessions" value={summary.tutor_sessions}
            sub={`${summary.tutor_drafts_blocked} answer-revealing drafts blocked`} />
        </section>
      )}

      <div className="filters" role="toolbar" aria-label="Filter by state">
        <button aria-pressed={filter === "all"} onClick={() => setFilter("all")}>All <span className="count">{summary?.learners ?? rows.length}</span></button>
        {STATES.map((s) => (
          <button key={s.id} aria-pressed={filter === s.id} onClick={() => setFilter(s.id)}>
            {s.glyph} {s.label} <span className="count">{summary?.states[s.id] ?? 0}</span>
          </button>
        ))}
      </div>

      {!loaded && !error ? <div className="empty">Loading learners…</div> : rows.length === 0 && !error ? (
        <div className="empty">No states computed yet. Use <b>Refresh states</b> once activity has arrived.</div>
      ) : (
        <div className="table-wrap">
          <table className="learners">
            <thead>
              <tr>
                <th>Learner</th><th>State</th><th>Why</th>
                <th className="num">Drift risk</th><th className="num">Expected lift</th><th>Check-in</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((r) => (
                <tr key={r.learner_id} onClick={() => setOpen(r)} className={open?.learner_id === r.learner_id ? "selected" : ""}>
                  <td>
                    <button className="link" onClick={(e) => { e.stopPropagation(); setOpen(r); }}>
                      {r.display_name ?? r.learner_id.slice(0, 10)}
                    </button>
                    {r.arm === "holdout" && <span className="tag">holdout</span>}
                  </td>
                  <td><StateBadge state={r.primary_state} /></td>
                  <td className="why">{whyText(r)}</td>
                  <td className="num">{pct(r.p_drift)}</td>
                  <td className="num">{r.expected_uplift == null ? "–" : pct(r.expected_uplift, 1)}</td>
                  <td>{r.intervention_status ? `${CHANNEL[r.channel ?? ""] ?? "Check-in"} · ${r.intervention_status}`
                    : r.primary_state === "drifting" && r.p_drift >= 0.85
                      ? <span className="muted" title="A short check-in is unlikely to change the outcome; consider a fuller support referral.">Needs more than a check-in</span>
                      : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {open && <LearnerPanel row={open} course={course} onClose={() => setOpen(null)} onChange={load} />}
    </div>
  );
}

function whyText(r: LearnerRow): string {
  if (r.primary_state === "unproductive_struggle") return `Stuck on ${r.struggling_skills.join(", ")}`;
  if (r.primary_state === "hollow_mastery") {
    const [skill, reasons] = Object.entries(r.check_reasons)[0] ?? [r.check_skills[0], []];
    return `${skill}: ${(reasons ?? []).join("; ") || "finished unusually fast"}`;
  }
  if (r.primary_state === "productive_struggle") return `Making progress on ${r.productive_skills.join(", ")}`;
  return r.why.slice(0, 2).join("; ") || "–";
}

function Tile({ label, value, sub }: { label: string; value: number; sub: string }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value.toLocaleString()}</div>
      <div className="tile-sub">{sub}</div>
    </div>
  );
}

export function StateBadge({ state }: { state: State }) {
  const s = stateInfo(state);
  return <span className={`badge state-${state}`} title={s.meaning}><span aria-hidden>{s.glyph}</span> {s.label}</span>;
}

function LearnerPanel({ row, course, onClose, onChange }: { row: LearnerRow; course: string; onClose: () => void; onChange: () => void }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setDraft(null); setMsg(null); setNote("");
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [row.learner_id, onClose]);

  const getDraft = async () => {
    setLoading(true);
    try {
      const d = await api.get<Draft>(`/copilot/${encodeURIComponent(row.learner_id)}/draft`, { course_name: course });
      setDraft(d);
      setText(d.draft_message);
    } catch (e) { setMsg((e as Error).message); } finally { setLoading(false); }
  };

  const review = async (decision: "approve" | "override") => {
    if (!row.intervention_id) return;
    try {
      await api.post(`/interventions/${row.intervention_id}/review`, { decision, mentor: "mentor", note: note || null });
      setMsg(decision === "approve" ? "Approved. Send the message from your usual channel." : "Overridden. Your decision is logged.");
      onChange();
    } catch (e) { setMsg((e as Error).message); }
  };

  const outcome = async (reward: number) => {
    if (!row.intervention_id) return;
    try {
      await api.post(`/interventions/${row.intervention_id}/outcome`, { reward });
      setMsg("Outcome recorded. It improves which kind of check-in is suggested next time.");
      onChange();
    } catch (e) { setMsg((e as Error).message); }
  };

  return (
    <aside className="panel" aria-label="Learner detail">
      <div className="panel-head">
        <h2>{row.display_name ?? row.learner_id.slice(0, 10)}</h2>
        <button className="ghost" onClick={onClose} aria-label="Close">✕</button>
      </div>
      <StateBadge state={row.primary_state} />
      <dl className="facts">
        <dt>Drift risk</dt><dd>{pct(row.p_drift)}</dd>
        <dt>Expected lift from a check-in</dt><dd>{row.expected_uplift == null ? "Not estimated" : pct(row.expected_uplift, 1)}</dd>
        <dt>Arm</dt><dd>{row.arm === "holdout" ? "Holdout (usual support only)" : "Grasp"}</dd>
      </dl>
      {row.why.length > 0 && (<><h3>What the model saw</h3><ul className="reasons">{row.why.map((w) => <li key={w}>{w}</li>)}</ul></>)}
      {row.struggling_skills.length > 0 && <p><b>Stuck on:</b> {row.struggling_skills.join(", ")}</p>}
      {row.check_skills.length > 0 && <p><b>Learning check suggested for:</b> {row.check_skills.join(", ")}</p>}

      {row.arm !== "holdout" && (
        <>
          <h3>Check-in</h3>
          {!draft ? (
            <button onClick={getDraft} disabled={loading}>{loading ? "Drafting…" : "Draft a message"}</button>
          ) : (
            <>
              <ul className="reasons muted small">{draft.summary_for_mentor.map((l) => <li key={l}>{l}</li>)}</ul>
              <label className="block">Message (edit before sending)
                <textarea rows={7} value={text} onChange={(e) => setText(e.target.value)} />
              </label>
              <p className="muted small">Suggested channel: {CHANNEL[draft.suggested_channel] ?? draft.suggested_channel}. {draft.note}</p>
            </>
          )}
          {row.intervention_id && (
            <>
              <label className="block">Note for the log (optional)
                <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. already spoke in class" />
              </label>
              <div className="row">
                <button className="primary" onClick={() => review("approve")}>Approve check-in</button>
                <button onClick={() => review("override")}>Override</button>
              </div>
              {row.intervention_status === "approved" && (
                <div className="row">
                  <span className="muted small">After a week: did they re-engage?</span>
                  <button onClick={() => outcome(1)}>Yes</button>
                  <button onClick={() => outcome(0)}>No</button>
                </div>
              )}
            </>
          )}
        </>
      )}
      {msg && <div className="banner" role="status">{msg}</div>}
    </aside>
  );
}
