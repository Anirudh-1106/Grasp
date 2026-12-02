"""Deep knowledge tracing models: DKT (LSTM) and a compact simpleKT-style attention model.

These are faithful-in-spirit reimplementations sized for this project. For leaderboard-grade
benchmarks on EdNet / XES3G5M, run the pyKT reference implementations (simpleKT, AKT) with the
same temporal splits; `grasp.experiments.kt` writes data in a layout pyKT can ingest.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import torch
from torch import nn


def build_sequences(attempts: pd.DataFrame, skill_index: dict[str, int], max_len: int = 200):
    """Per learner: arrays of skill indices, correctness and the original row index."""
    df = attempts.sort_values(["learner_id", "timestamp"])
    seqs = []
    for lid, g in df.groupby("learner_id", sort=False):
        s = np.array([skill_index.get(str(x), 0) for x in g["skill_id"]], dtype=np.int64)
        c = g["correct"].to_numpy(dtype=np.int64)
        idx = g.index.to_numpy()
        for start in range(0, len(s), max_len):   # long histories are split into windows
            seqs.append((lid, s[start:start + max_len], c[start:start + max_len], idx[start:start + max_len]))
    return seqs


def _batch(seqs, n_skills: int):
    t = max(len(s[1]) for s in seqs)
    b = len(seqs)
    skill = torch.zeros(b, t, dtype=torch.long)
    corr = torch.zeros(b, t, dtype=torch.long)
    mask = torch.zeros(b, t, dtype=torch.bool)
    for i, (_, s, c, _) in enumerate(seqs):
        skill[i, : len(s)] = torch.from_numpy(s)
        corr[i, : len(c)] = torch.from_numpy(c)
        mask[i, : len(s)] = True
    inter = skill + n_skills * corr     # interaction token: (skill, correct)
    return skill, corr, inter, mask


class DKTNet(nn.Module):
    def __init__(self, n_skills: int, hidden: int = 64):
        super().__init__()
        self.emb = nn.Embedding(2 * n_skills + 1, hidden)
        self.rnn = nn.LSTM(hidden, hidden, batch_first=True)
        self.out = nn.Linear(hidden, n_skills)
        self.drop = nn.Dropout(0.2)

    def forward(self, inter):
        h, _ = self.rnn(self.emb(inter))
        return self.out(self.drop(h))   # logits for every skill, given history up to t


class SimpleKTNet(nn.Module):
    """Causal self-attention over interactions; the query is the next question's embedding
    plus a Rasch-style scalar difficulty offset, as in simpleKT."""

    def __init__(self, n_skills: int, d: int = 64, heads: int = 4, layers: int = 2, max_len: int = 512):
        super().__init__()
        self.skill_emb = nn.Embedding(n_skills + 1, d)
        self.inter_emb = nn.Embedding(2 * n_skills + 1, d)
        self.difficulty = nn.Embedding(n_skills + 1, 1)
        self.pos = nn.Embedding(max_len, d)
        layer = nn.TransformerEncoderLayer(d, heads, 2 * d, dropout=0.1, batch_first=True)
        self.enc = nn.TransformerEncoder(layer, layers)
        self.head = nn.Sequential(nn.Linear(2 * d, d), nn.ReLU(), nn.Linear(d, 1))

    def forward(self, skill, inter):
        b, t = skill.shape
        pos = self.pos(torch.arange(t, device=skill.device))[None]
        causal = torch.triu(torch.ones(t, t, dtype=torch.bool, device=skill.device), 1)
        h = self.enc(self.inter_emb(inter) + pos, mask=causal)
        # Predict attempt t+1 from history <= t and the next skill's query.
        q = self.skill_emb(skill[:, 1:]) + self.difficulty(skill[:, 1:])
        return self.head(torch.cat([h[:, :-1], q], dim=-1)).squeeze(-1)


class _DeepKT:
    name = "deep"

    def __init__(self, epochs: int = 15, lr: float = 2e-3, batch_size: int = 64, seed: int = 0, **net_kw):
        self.epochs, self.lr, self.batch_size, self.seed, self.net_kw = epochs, lr, batch_size, seed, net_kw
        self.skill_index: dict[str, int] = {}
        self.net: nn.Module | None = None

    def _make_net(self, n_skills):
        raise NotImplementedError

    def _logits_next(self, skill, inter):
        """Logits for attempt t+1 (shape [B, T-1])."""
        raise NotImplementedError

    def fit(self, attempts: pd.DataFrame):
        torch.manual_seed(self.seed)
        rng = np.random.default_rng(self.seed)
        self.skill_index = {s: i for i, s in enumerate(sorted(attempts["skill_id"].astype(str).unique()))}
        n = len(self.skill_index)
        self.net = self._make_net(n)
        opt = torch.optim.Adam(self.net.parameters(), lr=self.lr)
        seqs = [s for s in build_sequences(attempts, self.skill_index) if len(s[1]) >= 2]
        lossf = nn.BCEWithLogitsLoss()
        for _ in range(self.epochs):
            self.net.train()
            order = rng.permutation(len(seqs))
            for start in range(0, len(order), self.batch_size):
                batch = [seqs[i] for i in order[start:start + self.batch_size]]
                skill, corr, inter, mask = _batch(batch, n)
                logits = self._logits_next(skill, inter)
                m = mask[:, 1:]
                loss = lossf(logits[m], corr[:, 1:][m].float())
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(self.net.parameters(), 1.0)
                opt.step()
        return self

    @torch.no_grad()
    def predict_proba(self, attempts: pd.DataFrame) -> pd.Series:
        self.net.eval()
        n = len(self.skill_index)
        out = pd.Series(np.nan, index=attempts.index)
        seqs = build_sequences(attempts, self.skill_index)
        for start in range(0, len(seqs), 256):
            batch = seqs[start:start + 256]
            skill, _, inter, _ = _batch(batch, n)
            probs = torch.sigmoid(self._logits_next(skill, inter)).numpy()
            for i, (_, s, _, idx) in enumerate(batch):
                out.loc[idx[1:]] = probs[i, : len(s) - 1]
                out.loc[idx[0]] = 0.5 if np.isnan(out.loc[idx[0]]) else out.loc[idx[0]]
        return out

    @torch.no_grad()
    def mastery(self, attempts: pd.DataFrame) -> pd.DataFrame:
        """P(correct on a fresh item of each practised skill), read after the full history."""
        self.net.eval()
        n = len(self.skill_index)
        rows = []
        practised = attempts.groupby("learner_id")["skill_id"].unique()
        for lid, s, c, _ in build_sequences(attempts, self.skill_index, max_len=10_000):
            skills_seen = [str(x) for x in practised[lid]]
            probs = self._mastery_vector(torch.from_numpy(s)[None], torch.from_numpy(s + n * c)[None], n)
            rows += [{"learner_id": lid, "skill_id": sk, "p_mastery": float(probs[self.skill_index[sk]])}
                     for sk in skills_seen if sk in self.skill_index]
        return pd.DataFrame(rows)


class DKT(_DeepKT):
    name = "dkt"

    def _make_net(self, n_skills):
        return DKTNet(n_skills, **self.net_kw)

    def _logits_next(self, skill, inter):
        all_logits = self.net(inter)[:, :-1]                      # history <= t
        return all_logits.gather(-1, skill[:, 1:, None]).squeeze(-1)   # pick skill at t+1

    def _mastery_vector(self, skill, inter, n):
        return torch.sigmoid(self.net(inter)[0, -1]).numpy()


class SimpleKT(_DeepKT):
    name = "simplekt"

    def _make_net(self, n_skills):
        return SimpleKTNet(n_skills, **self.net_kw)

    def _logits_next(self, skill, inter):
        return self.net(skill, inter)

    def _mastery_vector(self, skill, inter, n):
        # Append a probe for every skill after the history and read its prediction.
        probs = np.zeros(n)
        t = min(skill.shape[1], 511)
        sk, it = skill[:, -t:], inter[:, -t:]
        for j in range(n):
            s2 = torch.cat([sk, torch.tensor([[j]])], 1)
            i2 = torch.cat([it, torch.tensor([[0]])], 1)
            probs[j] = torch.sigmoid(self.net(s2, i2)[0, -1]).item()
        return probs
