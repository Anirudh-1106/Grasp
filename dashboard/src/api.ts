// Thin API client. The session token arrives in the URL fragment from the LTI launch; it is
// moved to sessionStorage and removed from the address bar so it does not linger in history.

const TOKEN_KEY = "grasp.token";

export function captureToken(): void {
  const [path, query = ""] = location.hash.slice(1).split("?");
  const params = new URLSearchParams(query);
  const token = params.get("token");
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
    params.delete("token");
    const rest = params.toString();
    history.replaceState(null, "", `${location.pathname}#${path}${rest ? "?" + rest : ""}`);
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(method: string, path: string, body?: unknown, query?: Record<string, string | number | undefined>): Promise<T> {
  const qs = query ? "?" + new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)])) : "";
  const headers: Record<string, string> = {};
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(path + qs, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail ?? detail; } catch { /* not JSON */ }
    throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  const type = r.headers.get("content-type") ?? "";
  return (type.includes("json") ? r.json() : r.text()) as Promise<T>;
}

export const api = {
  get: <T,>(path: string, query?: Record<string, string | number | undefined>) => request<T>("GET", path, undefined, query),
  post: <T,>(path: string, body?: unknown, query?: Record<string, string | number | undefined>) => request<T>("POST", path, body, query),
};

// ---- response types (mirror grasp/services/*.py)
export type State = "drifting" | "unproductive_struggle" | "hollow_mastery" | "productive_struggle" | "on_track";

export interface Summary {
  course_id: string;
  learners: number;
  arms: Record<string, number>;
  states: Partial<Record<State, number>>;
  states_by_arm: Record<string, Partial<Record<State, number>>>;
  mean_p_drift_by_arm: Record<string, number>;
  interventions: Record<string, number>;
  tutor_sessions: number;
  tutor_drafts_blocked: number;
  checks: { total: number; confirmed?: number; back_to_practice?: number };
  computed_at: string | null;
}

export interface LearnerRow {
  learner_id: string;
  display_name: string | null;
  arm: string | null;
  primary_state: State;
  action: string;
  p_drift: number;
  struggling_skills: string[];
  check_skills: string[];
  productive_skills: string[];
  why: string[];
  check_reasons: Record<string, string[]>;
  expected_uplift: number | null;
  intervention_id: number | null;
  intervention_status: string | null;
  channel: string | null;
}

export interface Draft {
  learner_id: string;
  summary_for_mentor: string[];
  draft_message: string;
  suggested_channel: string;
  source: string;
  note: string;
}

export interface Effect {
  outcome: string;
  estimator: string;
  estimate: number;
  se: number;
  ci_low: number;
  ci_high: number;
  p_value: number;
  p_holm?: number;
  n_treated: number;
  n_control: number;
  mean_treated: number;
  mean_control: number;
}

export interface SubgroupRow {
  dimension: string;
  group: string;
  outcome: string;
  n: number;
  estimate: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
  p_holm?: number | null;
  made_worse?: boolean | null;
  note?: string | null;
}

export interface Report {
  primary: { unadjusted: Effect; adjusted: Effect; achieved_mde: number; small_holdout: boolean }[];
  subgroups: SubgroupRow[];
  criteria: { significant_primary_lift: boolean; no_subgroup_worse: boolean; leak_rate_ok: boolean | null };
  success: boolean;
  tutor_leaks: { tutor_turns: number; leaks: number; leak_rate: number | null };
}

export interface Me {
  learner_id: string;
  course_id: string;
  display_name: string | null;
  grasp_features: boolean;
  struggling_skills: string[];
  suggested_problems: { problem_id: string; skill_id: string; question: string }[];
  pending_checks: string[];
  consent: { tutor: boolean; checks: boolean; research: boolean; federated: boolean };
}

export interface TutorTurn {
  session_id?: number;
  text: string;
  phase: string;
  hint_level: number;
  sources: string[];
  done: boolean;
}
