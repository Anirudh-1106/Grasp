"""Verification checks for hollow mastery.

A check is short (about two minutes), unassisted, and low-stakes: one "explain it back" prompt
and one transfer item (same skill, different surface). The only consequences of a low result
are more practice and a fresh look at the skill. Results never feed grades or discipline, and
the learner is told so in plain language.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timezone

from grasp.deliver.llm import LLM
from grasp.deliver.tutor.answers import equivalent

LEARNER_NOTICE = ("Quick check-in: two short questions to make sure this topic has really clicked. "
                  "It isn't graded, and nothing bad happens if it's hard - it just helps us suggest what to practise next.")


@dataclass
class TransferItem:
    item_id: str
    skill_id: str
    prompt: str
    answer: str
    accepted: list[str] = field(default_factory=list)


@dataclass
class Check:
    check_id: str
    learner_id: str
    skill_id: str
    explain_prompt: str
    transfer: TransferItem
    notice: str = LEARNER_NOTICE
    time_limit_s: int = 120
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class CheckResult:
    check_id: str
    learner_id: str
    skill_id: str
    transfer_correct: bool
    explanation_score: float
    score: float
    outcome: str        # "confirmed" | "back_to_practice"
    next_step: str


EXPLAIN_PROMPTS = [
    "In two or three sentences, explain how you would solve a problem like the ones you just practised on {skill}.",
    "Explain the key idea behind {skill} to a classmate who missed the lesson.",
    "What is the most common mistake people make with {skill}, and how do you avoid it?",
]

RUBRIC_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "number"}, "missing": {"type": "string"}},
    "required": ["score", "missing"],
    "additionalProperties": False,
}


class CheckService:
    def __init__(self, item_bank: list[TransferItem], key_concepts: dict[str, list[str]] | None = None,
                 llm: LLM | None = None, pass_mark: float = 0.6, seed: int = 0):
        self.bank, self.concepts, self.llm, self.pass_mark = item_bank, key_concepts or {}, llm, pass_mark
        self.rng = random.Random(seed)

    def create(self, learner_id: str, skill_id: str, seen_items: set[str] | None = None) -> Check:
        seen = seen_items or set()
        pool = [i for i in self.bank if i.skill_id == skill_id and i.item_id not in seen] or \
               [i for i in self.bank if i.skill_id == skill_id]
        if not pool:
            raise LookupError(f"no transfer items for skill {skill_id}")
        item = self.rng.choice(pool)
        prompt = self.rng.choice(EXPLAIN_PROMPTS).format(skill=skill_id.replace("-", " "))
        return Check(f"chk-{learner_id}-{skill_id}-{self.rng.randrange(10**8):08d}", learner_id, skill_id, prompt, item)

    def _score_explanation(self, skill_id: str, prompt: str, text: str) -> float:
        words = len(text.split())
        if words < 5:
            return 0.0
        concepts = self.concepts.get(skill_id, [])
        if self.llm is not None:
            out = self.llm.complete_json(
                "Score a learner's short explanation from 0 to 1 for correctness and completeness. Be fair, not harsh.",
                f"Skill: {skill_id}\nKey concepts: {concepts}\nPrompt: {prompt}\nExplanation: {text}", RUBRIC_SCHEMA, 200)
            return float(min(max(out.get("score", 0.0), 0.0), 1.0))
        if not concepts:
            return min(1.0, words / 25)
        hits = sum(c.lower() in text.lower() for c in concepts)
        return min(1.0, 0.3 + 0.7 * hits / len(concepts))

    def grade(self, check: Check, explanation: str, transfer_answer: str) -> CheckResult:
        ok = any(equivalent(transfer_answer, a) for a in [check.transfer.answer, *check.transfer.accepted])
        expl = self._score_explanation(check.skill_id, check.explain_prompt, explanation)
        score = 0.6 * float(ok) + 0.4 * expl
        if score >= self.pass_mark:
            return CheckResult(check.check_id, check.learner_id, check.skill_id, ok, expl, score, "confirmed",
                               "Mastery confirmed - carry on to the next topic.")
        return CheckResult(check.check_id, check.learner_id, check.skill_id, ok, expl, score, "back_to_practice",
                           "Let's revisit this topic with a few more practice items and the tutor's help.")
