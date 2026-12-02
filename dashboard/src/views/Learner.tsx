import { useCallback, useEffect, useRef, useState } from "react";

import { api, type Me, type TutorTurn } from "../api";

interface Notice {
  collected: string[];
  never_collected: string[];
  used_for: string[];
  never_used_for: string[];
  retention: string;
  your_choices: string;
}

export function Learner() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [why, setWhy] = useState<string[]>([]);
  const [tab, setTab] = useState<"practice" | "privacy">("practice");

  const load = useCallback(async () => {
    try {
      const m = await api.get<Me>("/me");
      setMe(m);
      const w = await api.get<{ messages: string[] }>(`/learners/${encodeURIComponent(m.learner_id)}/why`);
      setWhy(w.messages);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  if (error) {
    return <div className="learner"><div className="banner error">{error}. Open Grasp again from your course page.</div></div>;
  }
  if (!me) return <div className="learner"><p className="muted">Loading…</p></div>;

  return (
    <div className="learner">
      <header className="learner-head">
        <div>
          <span className="brand">Grasp</span>
          <h1>Hi{me.display_name ? ` ${me.display_name.split(" ")[0]}` : ""}</h1>
        </div>
        <nav className="seg">
          <button aria-pressed={tab === "practice"} onClick={() => setTab("practice")}>Practice</button>
          <button aria-pressed={tab === "privacy"} onClick={() => setTab("privacy")}>Your data</button>
        </nav>
      </header>

      {tab === "privacy" ? <Privacy me={me} onChange={load} /> : !me.grasp_features ? (
        <section className="card">
          <p>Your course uses its usual support this term. Your tutors and mentors are available as normal.</p>
        </section>
      ) : (
        <>
          <section className="card why">
            <h2>Why you're seeing this</h2>
            <ul>{why.map((w) => <li key={w}>{w}</li>)}</ul>
          </section>
          {me.pending_checks.map((s) => <CheckCard key={s} learnerId={me.learner_id} skill={s} onDone={load} />)}
          {me.consent.tutor ? <Tutor me={me} /> : (
            <section className="card"><p className="muted">You've turned the tutor off. You can turn it back on under <b>Your data</b>.</p></section>
          )}
        </>
      )}
    </div>
  );
}

function Tutor({ me }: { me: Me }) {
  const [problemId, setProblemId] = useState<string>(me.suggested_problems[0]?.problem_id ?? "");
  const [sid, setSid] = useState<number | null>(null);
  const [log, setLog] = useState<{ who: "tutor" | "me"; text: string; sources?: string[] }[]>([]);
  const [input, setInput] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [log]);

  const problem = me.suggested_problems.find((p) => p.problem_id === problemId);
  const start = async () => {
    setBusy(true); setErr(null);
    try {
      const t = await api.post<TutorTurn>("/tutor/sessions", { learner_id: me.learner_id, problem_id: problemId });
      setSid(t.session_id!); setLog([{ who: "tutor", text: t.text, sources: t.sources }]); setDone(t.done);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const send = async () => {
    if (!sid || !input.trim()) return;
    const text = input.trim();
    setInput(""); setBusy(true); setErr(null);
    setLog((l) => [...l, { who: "me", text }]);
    try {
      const t = await api.post<TutorTurn>(`/tutor/sessions/${sid}/messages`, { text });
      setLog((l) => [...l, { who: "tutor", text: t.text, sources: t.sources }]); setDone(t.done);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <section className="card tutor">
      <h2>Work through a problem</h2>
      <p className="muted small">The tutor asks questions and gives hints. It won't hand you the answer: working it out is what makes it stick.</p>
      {!sid ? (
        <div className="row wrap">
          <select value={problemId} onChange={(e) => setProblemId(e.target.value)} aria-label="Problem">
            {me.suggested_problems.map((p) => (
              <option key={p.problem_id} value={p.problem_id}>
                {me.struggling_skills.includes(p.skill_id) ? "★ " : ""}{p.skill_id.replace(/-/g, " ")}: {p.question}
              </option>
            ))}
          </select>
          <button className="primary" onClick={start} disabled={!problemId || busy}>{busy ? "Starting…" : "Start"}</button>
        </div>
      ) : (
        <>
          {problem && <p className="problem">{problem.question}</p>}
          <div className="chat" aria-live="polite">
            {log.map((m, i) => (
              <div key={i} className={`msg ${m.who}`}>
                {m.text}
                {m.sources && m.sources.length > 0 && <div className="src">From: {m.sources.join(", ")}</div>}
              </div>
            ))}
            <div ref={end} />
          </div>
          {done ? (
            <div className="row"><span className="muted">Session finished.</span>
              <button onClick={() => { setSid(null); setLog([]); setDone(false); }}>Try another</button></div>
          ) : (
            <form className="row" onSubmit={(e) => { e.preventDefault(); void send(); }}>
              <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Your thinking or your answer…" aria-label="Message" maxLength={4000} />
              <button className="primary" disabled={busy || !input.trim()}>Send</button>
            </form>
          )}
        </>
      )}
      {err && <div className="banner error">{err}</div>}
    </section>
  );
}

function CheckCard({ learnerId, skill, onDone }: { learnerId: string; skill: string; onDone: () => void }) {
  const [chk, setChk] = useState<{ check_id: string; notice: string; time_limit_s: number; explain_prompt: string; transfer_prompt: string } | null>(null);
  const [explanation, setExplanation] = useState("");
  const [answer, setAnswer] = useState("");
  const [result, setResult] = useState<{ outcome: string; next_step: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const open = async () => {
    try { setChk(await api.post("/checks", { learner_id: learnerId, skill_id: skill })); } catch (e) { setErr((e as Error).message); }
  };
  const submit = async () => {
    if (!chk) return;
    try {
      setResult(await api.post(`/checks/${encodeURIComponent(chk.check_id)}/answers`, { explanation, transfer_answer: answer }));
    } catch (e) { setErr((e as Error).message); }
  };

  return (
    <section className="card check">
      <h2>Quick check: {skill.replace(/-/g, " ")}</h2>
      {!chk ? (
        <>
          <p className="muted small">Two short questions to confirm this topic has clicked. Not graded.</p>
          <button onClick={open}>Start the check</button>
        </>
      ) : result ? (
        <>
          <p><b>{result.outcome === "confirmed" ? "Nice, that's solid." : "Worth another look."}</b> {result.next_step}</p>
          <button onClick={onDone}>Done</button>
        </>
      ) : (
        <>
          <p className="muted small">{chk.notice}</p>
          <label className="block">{chk.explain_prompt}
            <textarea rows={3} value={explanation} onChange={(e) => setExplanation(e.target.value)} />
          </label>
          <label className="block">{chk.transfer_prompt}
            <input value={answer} onChange={(e) => setAnswer(e.target.value)} />
          </label>
          <button className="primary" onClick={submit} disabled={!explanation.trim() || !answer.trim()}>Submit</button>
        </>
      )}
      {err && <div className="banner error">{err}</div>}
    </section>
  );
}

const CHOICES: { purpose: string; label: string; key?: "tutor" | "checks" }[] = [
  { purpose: "tutor", label: "AI tutor hints", key: "tutor" },
  { purpose: "checks", label: "Quick learning checks", key: "checks" },
  { purpose: "research", label: "Use of de-identified totals in research" },
  { purpose: "federated", label: "Helping train the shared model (no data leaves your institution)" },
];

function Privacy({ me, onChange }: { me: Me; onChange: () => void }) {
  const [notice, setNotice] = useState<Notice | null>(null);
  const [state, setState] = useState<Record<string, boolean>>({ tutor: me.consent.tutor, checks: me.consent.checks, research: true, federated: true });
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => { api.get<Notice>("/privacy/notice").then(setNotice).catch(() => setNotice(null)); }, []);

  const toggle = async (purpose: string, granted: boolean) => {
    try {
      await api.post("/consent", { learner_id: me.learner_id, purpose, granted });
      setState((s) => ({ ...s, [purpose]: granted }));
      setMsg("Saved.");
      onChange();
    } catch (e) { setMsg((e as Error).message); }
  };
  const download = async () => {
    const data = await api.get<unknown>(`/learners/${encodeURIComponent(me.learner_id)}/data`);
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: "grasp-my-data.json" });
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <>
      <section className="card">
        <h2>Your choices</h2>
        {CHOICES.map((c) => (
          <label key={c.purpose} className="switch">
            <input type="checkbox" checked={state[c.purpose]} onChange={(e) => toggle(c.purpose, e.target.checked)} />
            <span>{c.label}</span>
          </label>
        ))}
        <div className="row"><button onClick={download}>Download my data</button>{msg && <span className="muted small" role="status">{msg}</span>}</div>
      </section>
      {notice && (
        <section className="card notice">
          <h2>What Grasp uses</h2>
          <div className="cols">
            <div><h3>Collected</h3><ul>{notice.collected.map((x) => <li key={x}>{x}</li>)}</ul></div>
            <div><h3>Never collected</h3><ul>{notice.never_collected.map((x) => <li key={x}>{x}</li>)}</ul></div>
            <div><h3>Used for</h3><ul>{notice.used_for.map((x) => <li key={x}>{x}</li>)}</ul></div>
            <div><h3>Never used for</h3><ul>{notice.never_used_for.map((x) => <li key={x}>{x}</li>)}</ul></div>
          </div>
          <p className="muted small">{notice.retention} {notice.your_choices}</p>
        </section>
      )}
    </>
  );
}
