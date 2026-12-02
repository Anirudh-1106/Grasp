import { useCallback, useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, LabelList, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { api, ApiError, type Effect, type Report, type Summary } from "../api";
import { ForestPlot, type ForestRow } from "../components/ForestPlot";
import { pct, pp, STATES } from "../states";

const OUTCOME_LABEL: Record<string, string> = { completed: "Course completion", unassisted_score: "Unassisted assessment score" };

export function Prove({ course }: { course: string }) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [reportMsg, setReportMsg] = useState<string | null>(null);
  const [prereg, setPrereg] = useState<string | null>(null);

  const load = useCallback(async () => {
    api.get<Summary>("/dashboard/summary", { course_id: course }).then(setSummary).catch(() => setSummary(null));
    try {
      setReport(await api.get<Report>("/prove/report", { course_id: course }));
      setReportMsg(null);
    } catch (e) {
      setReport(null);
      setReportMsg(e instanceof ApiError && e.status === 409
        ? "No end-of-term outcomes uploaded yet. Upload them below to see the treated-vs-holdout comparison."
        : (e as Error).message);
    }
  }, [course]);
  useEffect(() => { void load(); }, [load]);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Is it working?</h1>
          <p className="muted">
            A random {summary ? pct((summary.arms.holdout ?? 0) / Math.max(summary.learners, 1)) : "10%"} of learners
            are held out from Grasp and get the institution's usual support. Comparing the two groups is the
            only fair test of whether Grasp helps.
          </p>
        </div>
        <div className="actions">
          <button onClick={async () => setPrereg(prereg ? null : await api.get<string>("/prove/preregistration"))}>
            {prereg ? "Hide" : "Show"} pre-registration
          </button>
        </div>
      </div>
      {prereg && <pre className="prereg">{prereg}</pre>}

      {summary && <StatesByArm summary={summary} />}

      <section className="card">
        <h2>Outcomes: Grasp vs holdout</h2>
        {report ? <ReportView report={report} /> : <p className="muted">{reportMsg ?? "Loading…"}</p>}
      </section>

      <OutcomeUpload onDone={load} />
    </div>
  );
}

function StatesByArm({ summary }: { summary: Summary }) {
  const [asTable, setAsTable] = useState(false);
  const total = (arm: string) => Math.max(1, Object.values(summary.states_by_arm[arm] ?? {}).reduce((a, b) => a + (b ?? 0), 0));
  const data = STATES.map((s) => ({
    state: s.label,
    Grasp: (summary.states_by_arm.treated?.[s.id] ?? 0) / total("treated"),
    Holdout: (summary.states_by_arm.holdout?.[s.id] ?? 0) / total("holdout"),
  }));
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Learner states in each group</h2>
          <p className="muted small">Share of each group currently in each state. Mid-term, these should look alike until
            interventions have had time to act.</p>
        </div>
        <button className="ghost" onClick={() => setAsTable(!asTable)}>{asTable ? "Show chart" : "Show table"}</button>
      </div>
      {asTable ? (
        <table className="data">
          <thead><tr><th>State</th><th className="num">Grasp</th><th className="num">Holdout</th></tr></thead>
          <tbody>{data.map((d) => <tr key={d.state}><td>{d.state}</td><td className="num">{pct(d.Grasp, 1)}</td><td className="num">{pct(d.Holdout, 1)}</td></tr>)}</tbody>
        </table>
      ) : (
        <div className="chart viz-root" role="img" aria-label="Grouped bar chart of the share of learners in each state, Grasp versus holdout">
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={data} margin={{ top: 24, right: 8, bottom: 4, left: 0 }} barGap={2} barCategoryGap="24%">
              <CartesianGrid vertical={false} stroke="var(--grid)" />
              <XAxis dataKey="state" tickLine={false} axisLine={{ stroke: "var(--axis)" }} tick={{ fill: "var(--text-secondary)", fontSize: 12 }} />
              <YAxis tickFormatter={(v: number) => pct(v)} tickLine={false} axisLine={false} width={44}
                tick={{ fill: "var(--text-secondary)", fontSize: 12 }} />
              <Tooltip cursor={{ fill: "var(--hover)" }} formatter={(v) => pct(Number(v), 1)}
                contentStyle={{ background: "var(--surface-2)", border: "1px solid var(--border)", borderRadius: 8, color: "var(--text-primary)" }} />
              <Legend iconType="square" wrapperStyle={{ fontSize: 12, color: "var(--text-secondary)" }} />
              <Bar dataKey="Grasp" fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={36}>
                <LabelList dataKey="Grasp" position="top" formatter={(v) => pct(Number(v))} style={{ fill: "var(--text-secondary)", fontSize: 11 }} />
              </Bar>
              <Bar dataKey="Holdout" fill="var(--series-2)" radius={[4, 4, 0, 0]} maxBarSize={36}>
                <LabelList dataKey="Holdout" position="top" formatter={(v) => pct(Number(v))} style={{ fill: "var(--text-secondary)", fontSize: 11 }} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  );
}

function effectRow(e: Effect, label: string): ForestRow {
  const scale = e.outcome === "completed";
  return {
    label, estimate: e.estimate, low: e.ci_low, high: e.ci_high,
    detail: `${scale ? pct(e.mean_treated, 1) : e.mean_treated.toFixed(3)} with Grasp vs ${scale ? pct(e.mean_control, 1) : e.mean_control.toFixed(3)} holdout · n = ${e.n_treated} / ${e.n_control}`,
  };
}

function ReportView({ report }: { report: Report }) {
  const c = report.criteria;
  const check = (ok: boolean | null, yes: string, no: string, na: string) => (
    <li className={ok === null ? "na" : ok ? "ok" : "bad"}>
      <span aria-hidden>{ok === null ? "–" : ok ? "✓" : "✕"}</span> {ok === null ? na : ok ? yes : no}
    </li>
  );
  const worse = report.subgroups.filter((s) => s.made_worse);
  return (
    <>
      <ul className="criteria">
        {check(c.significant_primary_lift, "Significant lift on a primary outcome (Holm-adjusted)", "No significant lift on a primary outcome yet", "")}
        {check(c.no_subgroup_worse, "No subgroup made worse", `Made worse: ${worse.map((w) => `${w.dimension}=${w.group}`).join(", ")}`, "")}
        {check(c.leak_rate_ok,
          `Tutor answer leaks: ${report.tutor_leaks.leaks} in ${report.tutor_leaks.tutor_turns} turns`,
          `Tutor leak rate above ceiling (${report.tutor_leaks.leaks} / ${report.tutor_leaks.tutor_turns})`,
          "No tutor turns yet")}
      </ul>
      <p className={`verdict ${report.success ? "ok" : ""}`}>{report.success ? "Success criteria met." : "Success criteria not met yet."}</p>
      {report.primary.some((p) => p.small_holdout) && (
        <div className="banner" role="note">
          Only {report.primary[0].adjusted.n_control} learners are in the holdout. With a group this small, chance
          differences look large and intervals are unreliable: read these numbers as a dry run, not as evidence.
        </div>
      )}

      {report.primary.map((p) => (
        <div key={p.adjusted.outcome} className="effect">
          <h3>{OUTCOME_LABEL[p.adjusted.outcome] ?? p.adjusted.outcome}</h3>
          <p className="headline">
            <span className="big">{p.adjusted.outcome === "completed" ? pp(p.adjusted.estimate) : (p.adjusted.estimate >= 0 ? "+" : "") + p.adjusted.estimate.toFixed(3)}</span>
            <span className="muted"> covariate-adjusted, 95% CI {p.adjusted.outcome === "completed" ? `${pp(p.adjusted.ci_low)} to ${pp(p.adjusted.ci_high)}` : `${p.adjusted.ci_low.toFixed(3)} to ${p.adjusted.ci_high.toFixed(3)}`} · p (Holm) = {p.adjusted.p_holm?.toFixed(3)}</span>
          </p>
          <p className="muted small">
            Smallest effect this sample can reliably detect: ±{p.adjusted.outcome === "completed" ? pp(p.achieved_mde).replace("+", "") : p.achieved_mde.toFixed(3)}.
          </p>
          <ForestPlot rows={[effectRow(p.unadjusted, "Difference in means"), effectRow(p.adjusted, "Covariate-adjusted")]}
            format={p.adjusted.outcome === "completed" ? (v) => pp(v, 0) : (v) => v.toFixed(2)} />
        </div>
      ))}

      {report.subgroups.length > 0 && (
        <SubgroupSection rows={report.subgroups} />
      )}
    </>
  );
}

function SubgroupSection({ rows }: { rows: Report["subgroups"] }) {
  const [outcome, setOutcome] = useState("completed");
  const dims = [...new Set(rows.map((r) => r.dimension))];
  const [dim, setDim] = useState(dims[0]);
  const shown = rows.filter((r) => r.outcome === outcome && r.dimension === dim);
  const plot = shown.filter((r) => r.estimate != null && r.ci_low != null && r.ci_high != null).map((r) => ({
    label: String(r.group), estimate: r.estimate!, low: r.ci_low!, high: r.ci_high!,
    detail: `n = ${r.n} · p (Holm) = ${r.p_holm?.toFixed(3) ?? "–"}${r.made_worse ? " · made worse" : ""}`,
    flag: !!r.made_worse,
  }));
  const tooFew = shown.filter((r) => r.estimate == null);
  return (
    <div className="effect">
      <h3>By subgroup</h3>
      <div className="filters" role="toolbar" aria-label="Subgroup options">
        <select value={outcome} onChange={(e) => setOutcome(e.target.value)} aria-label="Outcome">
          {Object.entries(OUTCOME_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {dims.map((d) => <button key={d} aria-pressed={dim === d} onClick={() => setDim(d)}>{d.replace(/_/g, " ")}</button>)}
      </div>
      {plot.length ? <ForestPlot rows={plot} format={outcome === "completed" ? (v) => pp(v, 0) : (v) => v.toFixed(2)} /> : <p className="muted">No subgroup large enough to estimate.</p>}
      {tooFew.length > 0 && <p className="muted small">Too few learners to estimate: {tooFew.map((r) => r.group).join(", ")}.</p>}
    </div>
  );
}

function OutcomeUpload({ onDone }: { onDone: () => void }) {
  const [text, setText] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const submit = async () => {
    const lines = text.trim().split(/\r?\n/).filter(Boolean);
    const header = lines.shift()?.split(",").map((h) => h.trim()) ?? [];
    if (!header.includes("learner_id")) { setMsg("The first line must be a header containing learner_id."); return; }
    const items = lines.map((l) => {
      const cells = l.split(",").map((c) => c.trim());
      const rec: Record<string, string> = Object.fromEntries(header.map((h, i) => [h, cells[i] ?? ""]));
      const covariates: Record<string, number> = {};
      for (const h of header) if (!["learner_id", "completed", "unassisted_score"].includes(h) && rec[h] !== "") covariates[h] = Number(rec[h]);
      return {
        learner_id: rec.learner_id,
        completed: rec.completed === "" || rec.completed === undefined ? null : ["1", "true", "yes"].includes(rec.completed.toLowerCase()),
        unassisted_score: rec.unassisted_score ? Number(rec.unassisted_score) : null,
        covariates,
      };
    });
    try {
      const r = await api.post<{ stored: number }>("/prove/outcomes", items);
      setMsg(`Stored ${r.stored} outcomes.`);
      onDone();
    } catch (e) { setMsg((e as Error).message); }
  };
  return (
    <section className="card">
      <h2>Upload end-of-term outcomes</h2>
      <p className="muted small">CSV with a header: <code>learner_id,completed,unassisted_score</code>, plus any
        pre-registered covariates (e.g. <code>prior_gpa</code>). Learner ids are the pseudonyms shown in exports.</p>
      <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder={"learner_id,completed,unassisted_score,prior_gpa\np_3f9a…,1,0.72,3.1"} />
      <div className="row"><button className="primary" onClick={submit} disabled={!text.trim()}>Upload</button>{msg && <span className="muted small" role="status">{msg}</span>}</div>
    </section>
  );
}
