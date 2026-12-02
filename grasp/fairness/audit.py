"""Fairness audits: per-group false-negative rate and calibration, not only aggregate AUC.

Every model release is audited across the groups available (OULAD: gender, age band,
deprivation band, disability; pilot: language of instruction). Uplift targeting is checked for
whether it systematically deprioritises a group relative to that group's need; if it does, the
audit recommends a capacity floor for that group (see grasp.decide.allocate).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

FNR_GAP_LIMIT = 0.10
CALIBRATION_GAP_LIMIT = 0.05


def _ece(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    return float(sum(abs(p[idx == b].mean() - y[idx == b].mean()) * (idx == b).mean() for b in range(bins) if (idx == b).any()))


def group_metrics(y, p, groups, threshold: float = 0.5, min_n: int = 30) -> pd.DataFrame:
    y, p, groups = np.asarray(y).astype(int), np.asarray(p, dtype=float), np.asarray(groups)
    pred = p >= threshold
    rows = []
    for g in ["__all__", *sorted(pd.unique(groups).tolist(), key=str)]:
        m = np.ones_like(y, bool) if g == "__all__" else groups == g
        yy, pp, pr = y[m], p[m], pred[m]
        pos, neg = yy == 1, yy == 0
        rows.append({
            "group": g, "n": int(m.sum()),
            "prevalence": float(yy.mean()) if m.any() else np.nan,
            "selection_rate": float(pr.mean()) if m.any() else np.nan,
            "fnr": float((~pr[pos]).mean()) if pos.any() else np.nan,
            "fpr": float(pr[neg].mean()) if neg.any() else np.nan,
            "calibration_gap": float(pp.mean() - yy.mean()) if m.any() else np.nan,
            "ece": _ece(yy, pp) if m.sum() >= min_n else np.nan,
            "auc": float(roc_auc_score(yy, pp)) if len(np.unique(yy)) == 2 and m.sum() >= min_n else np.nan,
            "small_sample": bool(m.sum() < min_n),
        })
    return pd.DataFrame(rows)


def audit(name: str, y, p, group_cols: dict[str, np.ndarray], threshold: float = 0.5) -> dict:
    """Return per-dimension tables plus a list of findings that need action."""
    tables, findings = {}, []
    for dim, groups in group_cols.items():
        t = group_metrics(y, p, groups, threshold)
        tables[dim] = t
        sub = t[(t.group != "__all__") & ~t.small_sample]
        if len(sub) < 2:
            continue
        fnr_gap = sub["fnr"].max() - sub["fnr"].min()
        if fnr_gap > FNR_GAP_LIMIT:
            worst = sub.loc[sub["fnr"].idxmax(), "group"]
            findings.append(f"{name}: false-negative rate gap {fnr_gap:.2f} on {dim} (worst: {worst})")
        bad_cal = sub[sub["calibration_gap"].abs() > CALIBRATION_GAP_LIMIT]
        for r in bad_cal.itertuples():
            direction = "over" if r.calibration_gap > 0 else "under"
            findings.append(f"{name}: {direction}-predicts risk by {abs(r.calibration_gap):.2f} for {dim}={r.group}")
    return {"model": name, "threshold": threshold, "tables": {k: v.to_dict(orient="records") for k, v in tables.items()},
            "findings": findings, "passed": not findings}


def targeting_audit(df: pd.DataFrame, group_col: str, selected_col: str = "selected", need_col: str = "drift_outcome",
                    tolerance: float = 0.8) -> pd.DataFrame:
    """Compare each group's share of help with its share of need. A ratio below `tolerance`
    means the group is deprioritised; the recommended floor is its share of need."""
    need = df.groupby(group_col)[need_col].sum()
    got = df.groupby(group_col)[selected_col].sum()
    out = pd.DataFrame({"need_share": need / max(need.sum(), 1), "help_share": got / max(got.sum(), 1)})
    out["ratio"] = out["help_share"] / out["need_share"].replace(0, np.nan)
    out["deprioritised"] = out["ratio"] < tolerance
    out["recommended_floor"] = np.where(out["deprioritised"], out["need_share"].round(3), 0.0)
    return out.reset_index().rename(columns={group_col: "group"})
