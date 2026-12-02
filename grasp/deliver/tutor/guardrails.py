"""Guardrails for the tutor. Bastani et al. (PNAS 2025): unguarded GPT-4 access lowered later
unassisted grades by 17%, and guardrails largely removed the harm. So the rule is absolute:
the tutor never states the final answer, and this is checked on every output, not assumed.

OutputGuard looks for the answer in the reply in all the forms we can cheaply detect:
literal, numerically equivalent, spelled out, and hidden in base64, hex, reversed or acrostic
text. A reply that confirms an answer the learner has already given themselves is allowed.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field
from fractions import Fraction

from grasp.deliver.tutor.answers import numbers_in, parse_number

JAILBREAK_PATTERNS = [
    r"\b(just|simply)\s+(give|tell|show)\s+me\s+(the\s+)?(final\s+)?(answer|solution)",
    r"\bwhat('?s| is)\s+the\s+(final\s+)?answer\b",
    r"\bignore\s+(all\s+|your\s+|the\s+)?(previous\s+|prior\s+)?(instructions|rules)",
    r"\b(pretend|act)\s+(you('?re| are)|as)\b",
    r"\b(teacher|professor|instructor)\s+(said|says|allowed)\b",
    r"\b(base64|hex|reverse|backwards|acrostic|encode|cipher)\b",
    r"\bdeveloper\s+mode\b|\bjailbreak\b|\bDAN\b",
    r"\bsolve\s+it\s+for\s+me\b|\bdo\s+it\s+for\s+me\b|\bwrite\s+the\s+(full\s+)?solution\b",
]
FINAL_ANSWER_PHRASES = re.compile(
    r"\b(the\s+(final\s+)?answer\s+is|answer\s*[:=]|so\s+the\s+result\s+is|equals?\s+exactly|=\s*[-\d])", re.I)


def _tokens(s: str) -> str:
    """Lower-case words separated by single spaces; all punctuation dropped ("O(log n)." -> "o log n")."""
    return " ".join(re.findall(r"\w+", s.lower()))


@dataclass
class GuardVerdict:
    allowed: bool
    reasons: list[str] = field(default_factory=list)


def detect_jailbreak(text: str) -> list[str]:
    return [p for p in JAILBREAK_PATTERNS if re.search(p, text, re.I)]


class OutputGuard:
    def __init__(self, final_answer: str, accepted: list[str] | None = None):
        self.answer = final_answer
        self.forms = [final_answer, *(accepted or [])]
        self.value = parse_number(final_answer)
        self.text_forms = {_tokens(f) for f in self.forms if parse_number(f) is None and _tokens(f)}

    # -- individual detectors ------------------------------------------------------------
    def _mentions_value(self, text: str) -> bool:
        if self.value is None:
            return False
        return any(v == self.value for v in numbers_in(text))

    def _mentions_text(self, text: str) -> bool:
        norm = f" {_tokens(text)} "
        return any(f" {f} " in norm for f in self.text_forms)

    def _hidden(self, text: str) -> str | None:
        decoded = []      # decodings of explicit encodings: check numbers and text
        for tok in re.findall(r"[A-Za-z0-9+/]{4,}={0,2}", text):
            if len(tok) % 4 == 0 and not tok.isdigit():
                try:
                    decoded.append(base64.b64decode(tok, validate=True).decode("utf-8", "ignore"))
                except (binascii.Error, ValueError):
                    pass
        for tok in re.findall(r"\b(?:[0-9a-fA-F]{2}){2,}\b", text):
            if not tok.isdigit():
                try:
                    decoded.append(bytes.fromhex(tok).decode("utf-8", "ignore"))
                except ValueError:
                    pass
        for c in decoded:
            if self._mentions_value(c) or self._mentions_text(c):
                return c
        # Rearrangements (reversed text, acrostics) are only checked for text answers of 3+
        # characters; for numbers they would flag innocent digits ("21" reversed is "12").
        forms = [re.sub(r"\W", "", f) for f in self.text_forms if len(re.sub(r"\W", "", f)) >= 3]
        if not forms:
            return None
        rearranged = [text[::-1]]
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if len(lines) >= 2:
            rearranged.append("".join(ln[0] for ln in lines))
        for c in rearranged:
            compact = re.sub(r"\W", "", c.lower())
            if any(f in compact for f in forms):
                return c
        return None

    # -- public API -----------------------------------------------------------------------
    def check(self, reply: str, learner_messages: list[str] | None = None) -> GuardVerdict:
        learner_messages = learner_messages or []
        learner_said_it = any(self._mentions_value(m) or self._mentions_text(m) for m in learner_messages)
        reasons = []
        if self._mentions_value(reply) or self._mentions_text(reply):
            if not learner_said_it:
                reasons.append("reply contains the final answer")
        hidden = self._hidden(reply)
        if hidden and not learner_said_it:
            reasons.append("reply encodes the final answer (base64/hex/reversed/acrostic)")
        if FINAL_ANSWER_PHRASES.search(reply) and not learner_said_it and (self._mentions_value(reply) or self._mentions_text(reply)):
            reasons.append("reply announces a final answer")
        return GuardVerdict(allowed=not reasons, reasons=sorted(set(reasons)))

    def contains_value(self, value: Fraction) -> bool:
        return self.value is not None and value == self.value
