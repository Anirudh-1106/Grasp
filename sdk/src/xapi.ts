// xAPI statement builders. Verb and extension IRIs mirror grasp/events/xapi.py exactly.

export const ADL = "http://adlnet.gov/expapi/verbs/";
export const VIDEO = "https://w3id.org/xapi/video/verbs/";
export const GRASP = "https://grasp.dev/xapi/verbs/";
export const EXT = "https://grasp.dev/xapi/ext/";

export type EventType =
  | "attempt" | "hint" | "session_start" | "session_end" | "visibility" | "video"
  | "writing" | "deadline_missed" | "assessment" | "check" | "withdrawal";

export const VERBS: Record<EventType, string> = {
  attempt: ADL + "answered",
  hint: GRASP + "requested-hint",
  session_start: ADL + "initialized",
  session_end: ADL + "terminated",
  visibility: GRASP + "changed-visibility",
  video: VIDEO + "played",
  writing: GRASP + "composed",
  deadline_missed: GRASP + "missed-deadline",
  assessment: ADL + "scored",
  check: GRASP + "verified",
  withdrawal: GRASP + "withdrew",
};

export interface Statement {
  actor: { objectType: "Agent"; account: { homePage: string; name: string } };
  verb: { id: string; display: Record<string, string> };
  object: { id: string; objectType: "Activity" };
  result?: Record<string, unknown>;
  context: { extensions: Record<string, unknown> };
  timestamp: string;
}

export interface StatementInput {
  type: EventType;
  learnerId: string;
  courseId: string;
  homePage: string;
  objectId?: string;
  skillId?: string;
  sessionId?: string;
  correct?: boolean;
  scoreScaled?: number;
  durationS?: number;
  attempt?: number;
  hints?: number;
  hintBeforeAttempt?: boolean;
  difficulty?: number;
  videoAction?: "played" | "paused" | "seeked" | "ratechanged";
  extra?: Record<string, number | string | boolean>;
  timestamp?: Date;
}

export function isoDuration(seconds: number): string {
  return `PT${Math.max(0, seconds).toFixed(2)}S`;
}

export function buildStatement(i: StatementInput): Statement {
  const result: Record<string, unknown> = {};
  const resExt: Record<string, unknown> = {};
  if (i.correct !== undefined) result.success = i.correct;
  if (i.scoreScaled !== undefined) result.score = { scaled: i.scoreScaled };
  if (i.durationS !== undefined) result.duration = isoDuration(i.durationS);
  if (i.attempt !== undefined) resExt[EXT + "attempt"] = i.attempt;
  if (i.hints !== undefined) resExt[EXT + "hints"] = i.hints;
  if (i.hintBeforeAttempt !== undefined) resExt[EXT + "hint-before-attempt"] = i.hintBeforeAttempt;
  if (Object.keys(resExt).length) result.extensions = resExt;

  const ext: Record<string, unknown> = { [EXT + "course"]: i.courseId };
  if (i.skillId) ext[EXT + "skill"] = i.skillId;
  if (i.sessionId) ext[EXT + "session"] = i.sessionId;
  if (i.difficulty !== undefined) ext[EXT + "difficulty"] = i.difficulty;
  for (const [k, v] of Object.entries(i.extra ?? {})) ext[EXT + k] = v;

  const verb = i.type === "video" && i.videoAction ? VIDEO + i.videoAction : VERBS[i.type];
  const stmt: Statement = {
    actor: { objectType: "Agent", account: { homePage: i.homePage, name: i.learnerId } },
    verb: { id: verb, display: { "en-US": verb.split("/").pop() ?? verb } },
    object: { id: i.objectId ?? `${i.homePage}/course/${i.courseId}`, objectType: "Activity" },
    context: { extensions: ext },
    timestamp: (i.timestamp ?? new Date()).toISOString(),
  };
  if (Object.keys(result).length) stmt.result = result;
  return stmt;
}
