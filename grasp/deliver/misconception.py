"""Misconception diagnosis: classify a learner's wrong answers against a per-course list built
with faculty. Rule patterns (cheap, exact) run first; the LLM handles the rest with a
JSON-schema-constrained output. Evaluated against faculty-labelled samples.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from sklearn.metrics import accuracy_score, f1_score

from grasp.deliver.llm import LLM
from grasp.deliver.tutor.answers import equivalent


@dataclass
class Misconception:
    misconception_id: str
    skill_id: str
    description: str
    examples: list[str] = field(default_factory=list)
    # Optional exact rule: (question_params, wrong_answer) -> bool
    rule: Callable[[dict, str], bool] | None = None


@dataclass
class Diagnosis:
    misconception_id: str | None
    description: str | None
    confidence: float
    source: str           # "rule" | "llm" | "none"
    rationale: str = ""


def _add_tops_and_bottoms(params: dict, answer: str) -> bool:
    try:
        a, b, c, d = params["a"], params["b"], params["c"], params["d"]
    except KeyError:
        return False
    return equivalent(answer, f"{a + c}/{b + d}")


def _percent_as_whole(params: dict, answer: str) -> bool:
    try:
        return equivalent(answer, str(params["pct"] * params["base"]))
    except KeyError:
        return False


DEFAULT_LIBRARY = [
    Misconception("FRAC-ADD-ACROSS", "fractions", "Adds numerators and denominators separately (a/b + c/d = (a+c)/(b+d)).",
                  ["1/2 + 1/4 = 2/6"], _add_tops_and_bottoms),
    Misconception("FRAC-NO-COMMON-DENOM", "fractions", "Adds fractions without converting to a common denominator."),
    Misconception("PCT-AS-WHOLE", "percentages", "Treats the percent as a whole number multiplier (15% of 80 = 1200).",
                  ["15% of 80 = 1200"], _percent_as_whole),
    Misconception("EQ-ONE-SIDE", "linear-equations", "Applies an operation to only one side of the equation."),
    Misconception("EQ-SIGN-FLIP", "linear-equations", "Changes the sign of a term incorrectly when moving it across."),
]

SCHEMA = {
    "type": "object",
    "properties": {
        "misconception_id": {"type": "string"},
        "confidence": {"type": "number"},
        "rationale": {"type": "string"},
    },
    "required": ["misconception_id", "confidence", "rationale"],
    "additionalProperties": False,
}


class MisconceptionDiagnoser:
    def __init__(self, library: list[Misconception] | None = None, llm: LLM | None = None, min_confidence: float = 0.5):
        self.library = library or DEFAULT_LIBRARY
        self.by_id = {m.misconception_id: m for m in self.library}
        self.llm, self.min_conf = llm, min_confidence

    @classmethod
    def from_json(cls, path: str | Path, llm: LLM | None = None) -> "MisconceptionDiagnoser":
        items = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([Misconception(**i) for i in items], llm)

    def diagnose(self, skill_id: str, question: str, wrong_answers: list[str], params: dict | None = None) -> Diagnosis:
        cands = [m for m in self.library if m.skill_id == skill_id]
        for m in cands:
            if m.rule and params and any(m.rule(params, a) for a in wrong_answers):
                return Diagnosis(m.misconception_id, m.description, 0.95, "rule", "matched exact error pattern")
        if not cands or self.llm is None:
            return Diagnosis(None, None, 0.0, "none")
        options = "\n".join(f"- {m.misconception_id}: {m.description}" for m in cands)
        prompt = (f"Question: {question}\nLearner's wrong answers, in order: {wrong_answers}\n\n"
                  f"Known misconceptions for this skill:\n{options}\n- NONE: none of these fits\n\n"
                  "Pick the single best-fitting misconception id (or NONE) and your confidence 0-1.")
        out = self.llm.complete_json("You diagnose student misconceptions for faculty. Be conservative.",
                                     prompt, SCHEMA, max_tokens=400)
        mid = out.get("misconception_id")
        conf = float(out.get("confidence", 0))
        if mid not in self.by_id or conf < self.min_conf:
            return Diagnosis(None, None, conf, "llm", out.get("rationale", ""))
        return Diagnosis(mid, self.by_id[mid].description, conf, "llm", out.get("rationale", ""))

    def evaluate(self, labelled: list[dict]) -> dict:
        """labelled: [{skill_id, question, wrong_answers, params?, label (id or None)}]"""
        y, yhat = [], []
        for ex in labelled:
            d = self.diagnose(ex["skill_id"], ex["question"], ex["wrong_answers"], ex.get("params"))
            y.append(ex["label"] or "NONE")
            yhat.append(d.misconception_id or "NONE")
        return {"n": len(y), "accuracy": round(accuracy_score(y, yhat), 4),
                "macro_f1": round(f1_score(y, yhat, average="macro", zero_division=0), 4)}
