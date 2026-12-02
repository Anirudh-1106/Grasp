"""Mentor copilot (after Tutor CoPilot, Wang et al.): summarise why a learner was prioritised and
draft outreach the mentor edits and sends. The mentor is always the sender and can override.

The draft never mentions risk scores, "drifting", hollow mastery or anything that reads as
surveillance or accusation; it is written as an ordinary, warm check-in about specific work.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from grasp.deliver.llm import LLM, LLMRefusal, Message

BANNED_TERMS = ["risk", "drift", "hollow", "cheat", "plagiar", "misconduct", "algorithm", "flagged", "score",
                "surveil", "monitor", "dropout", "at-risk"]


@dataclass
class LearnerBrief:
    learner_id: str
    display_name: str
    course_name: str
    weeks_inactive: int = 0
    deadlines_missed: int = 0
    recent_assessment: float | None = None
    struggling_skills: list[str] = field(default_factory=list)
    misconceptions: list[str] = field(default_factory=list)
    upcoming_deadline: str | None = None
    reasons: list[str] = field(default_factory=list)     # explanation of prioritisation (for mentor only)
    expected_uplift: float | None = None


@dataclass
class OutreachDraft:
    summary_for_mentor: list[str]
    message: str
    suggested_channel: str
    source: str


SYSTEM = """You help a university mentor write a short, warm check-in message to a learner.
Rules: 90 words or fewer. Plain, friendly, specific. Offer one concrete next step and one way to
get help. Never mention risk, data, monitoring, scores, algorithms, cheating, or that the learner
was flagged. Do not invent facts beyond those given. Sign off as the mentor (placeholder [Mentor])."""


def mentor_summary(b: LearnerBrief) -> list[str]:
    lines = []
    if b.weeks_inactive:
        lines.append(f"No activity for {b.weeks_inactive} week(s).")
    if b.deadlines_missed:
        lines.append(f"{b.deadlines_missed} deadline(s) missed.")
    if b.recent_assessment is not None:
        lines.append(f"Most recent assessment: {b.recent_assessment:.0%}.")
    if b.struggling_skills:
        lines.append("Stuck on: " + ", ".join(b.struggling_skills) + ".")
    if b.misconceptions:
        lines.append("Likely misconception: " + "; ".join(b.misconceptions) + ".")
    if b.expected_uplift is not None:
        lines.append(f"Estimated benefit of outreach: {b.expected_uplift:+.0%} completion probability.")
    lines += [f"Why prioritised: {r}" for r in b.reasons]
    return lines


def _template(b: LearnerBrief) -> str:
    first = b.display_name.split()[0] if b.display_name else "there"
    topic = f" on {b.struggling_skills[0]}" if b.struggling_skills else ""
    deadline = f" The next deadline is {b.upcoming_deadline}, and" if b.upcoming_deadline else ""
    return (f"Hi {first},\n\nI wanted to check in on how {b.course_name} is going for you. Lots of people find the "
            f"work{topic} tricky at this point in the term.{deadline} I'd be glad to help you plan the next step. "
            f"Would a 15-minute call this week work? You can also reply here with whatever's on your mind.\n\nBest,\n[Mentor]")


def is_safe_message(text: str) -> bool:
    low = text.lower()
    return not any(t in low for t in BANNED_TERMS)


def draft_outreach(b: LearnerBrief, llm: LLM | None = None) -> OutreachDraft:
    summary = mentor_summary(b)
    channel = "call" if b.weeks_inactive >= 2 or b.deadlines_missed >= 2 else "message"
    if llm is not None:
        facts = "\n".join([f"Learner first name: {b.display_name.split()[0] if b.display_name else ''}",
                           f"Course: {b.course_name}",
                           f"Topics they are finding hard: {', '.join(b.struggling_skills) or 'none recorded'}",
                           f"Next deadline: {b.upcoming_deadline or 'none'}",
                           f"Has been away from the course for {b.weeks_inactive} week(s)"])
        try:
            text = llm.complete(SYSTEM, [Message("user", facts)], max_tokens=300)
            if is_safe_message(text) and len(text.split()) <= 130:
                return OutreachDraft(summary, text.strip(), channel, "llm")
        except LLMRefusal:
            pass
    return OutreachDraft(summary, _template(b), channel, "template")
