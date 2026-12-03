# Evaluation results

Two sets of results:
- **Public data** (OULAD and ASSISTments): what the models do on real learners.
- **Synthetic data:** checks that every part of the pipeline works, including the parts no public dataset can test.

## Public data

Produced by `grasp benchmark --oulad DIR --assistments CSV`. The full tables are in [results-public-data.md](results-public-data.md).

- **OULAD:** 32,593 enrolments across 7 modules and 4 presentations. The split is temporal: models train on the 2013B, 2013J and 2014B presentations and are tested on 2014J.
- **ASSISTments 2009–10 (skill-builder, corrected):** 4,163 learners, 312,232 first attempts and 123 skills. The test set is 20% of learners, held out.
- **Nothing known at prediction time is counted.** A student who had already withdrawn by the prediction week is not counted. Their outcome is known by then, and including them would inflate every drift number: 17% of OULAD enrolments had left by week 6.

### Drift (OULAD, week 6, 9,043 test learners, 40% Withdrawn or Fail)

| model | ROC-AUC | PR-AUC | Brier | recall at p ≥ 0.5 | median lead |
|---|---|---|---|---|---|
| heuristic (the no-training fallback) | 0.62 | 0.56 | 0.254 | — | — |
| logistic | **0.72** | 0.56 | **0.219** | 0.90 | 8 weeks |
| LightGBM (deployed default) | 0.71 | 0.55 | 0.226 | 0.96 | 9 weeks |
| GRU | 0.72 | **0.57** | 0.226 | **0.97** | **10 weeks** |

Accuracy improves as the term goes on (LightGBM ROC-AUC):

| week | 4 | 6 | 8 | 12 |
|---|---|---|---|---|
| ROC-AUC | 0.68 | 0.71 | 0.76 | 0.78 |

- **Real learners are more predictable than the simulator.** All three models do better here than on synthetic data (0.65–0.68).
- **Train a model.** The untrained heuristic is clearly worse, so an institution should run `grasp train` on its own history before relying on drift flags.
- **The model choice is a trade-off.** Logistic regression has the best AUC and calibration. LightGBM and the GRU catch more drifting learners, and catch them earlier.

### Fairness (OULAD, deployed drift model)

The audit flags a **calibration shift**: the model over-predicts risk by 0.12 for women and by 0.05–0.07 for several other groups. The base rate fell between the training presentations and 2014J, so predicted risk runs high overall, and unevenly across groups.

The fix is to recalibrate on the institution's most recent term before each pilot, and to run the audit after every retrain. Outreach shares stayed within the audit's tolerance, so no group was deprioritised and no floor is recommended.

### Federated learning (OULAD, 7 modules as institutions, 20 rounds)

| setting | ROC-AUC |
|---|---|
| pooled (not allowed in production) | 0.725 |
| each module alone | 0.722 |
| FedAvg | **0.732** |
| FedAvg, DP ε = 8 / 4 / 1 | 0.727 / 0.727 / 0.726 |

- **Federation matches pooled training,** and it never moves raw data.
- **Differential privacy costs almost nothing here.** Each module has thousands of learners, so the DP noise is small against the signal.
- **The gain over training alone is small (+0.01).** It shows mainly on the smallest and hardest module (BBB: 0.56 → 0.59). Institutions with smaller cohorts than OULAD's should expect more benefit.

### Knowledge tracing (ASSISTments)

| model | AUC | accuracy |
|---|---|---|
| BKT (current default) | 0.71 | 0.71 |
| DKT | **0.82** | **0.77** |
| simpleKT-style | 0.81 | 0.76 |

**This overturns the synthetic result,** where the three models were tied. On real data DKT is 0.11 AUC better than BKT, which matches the published ASSISTments 2009 figures. BKT remains the default only because mentors can read its per-skill parameters. Using DKT for the mastery estimates the learner and mentor views show is the obvious upgrade.

### Unproductive struggle (ASSISTments)

| first k attempts | best model | ROC-AUC | PR-AUC | precision at 80% recall |
|---|---|---|---|---|
| 3 | logistic | 0.81 | 0.57 | 0.35 |
| 5 | logistic | 0.80 | 0.72 | 0.54 |
| 7 | logistic | 0.82 | 0.88 | 0.76 |

Logistic regression is the best model at every *k*, as it was on synthetic data, so it stays the default. From the third attempt the detector already reaches 0.81 AUC.

The labels behave differently on real data:
- 47% of learner-skill sequences are censored under Beck & Gong, because learners stop before 10 attempts.
- The strict variant agrees with Beck & Gong on 94% of the sequences both can label.

### Not testable on public data

- **Hollow mastery** needs learning-check outcomes.
- **Uplift targeting** needs randomised outreach.

The pilot produces both. Until then, their numbers come only from the synthetic runs below.

---

## Synthetic data

Produced by `grasp benchmark --out runs/full`. The full tables are in `runs/full/REPORT.md` and `results.json`. The setup:

- **Data:** synthetic, with two independently generated cohorts. Cohort A is used for training and cohort B for testing.
- **Scale:** 1,500 learners per cohort.
- **Learner types:** productive, wheel-spinning, hollow-mastery and drifting learners.
- **Institutions:** three, with deliberately different (non-IID) populations.

> **These numbers validate the pipeline. They are not evidence about real learners.** The simulator was written alongside the detectors, so a detector can partly learn the simulator's own assumptions. The public-data results above are the ones that describe real learners; the pilot will add the rest.

### Unproductive struggle

The detector sees only the first *k* attempts on a skill and predicts the Beck & Gong label, which needs up to 10 attempts to observe.

| k | best model | ROC-AUC | PR-AUC | precision at 80% recall |
|---|---|---|---|---|
| 3 | logistic | 0.76 | 0.50 | 0.38 |
| 5 | logistic | 0.79 | 0.65 | 0.56 |
| 7 | logistic | 0.82 | 0.84 | 0.77 |

- **Logistic regression beats LightGBM and the GRU at every k.** That is why it is the default: on this signal, simple features carry it.
- **Earlier detection costs precision.** The choice of *k* sets how many learners the tutor reaches early, against how many hints go to learners who would have been fine.
- **The label choice matters.** The strict variant (2-in-a-row within 8) agrees with Beck & Gong on 92% of sequences; the lenient one (3-in-a-row within 15) on 89%. Reports should state which label they used.

### Hollow mastery

| mode | ROC-AUC | PR-AUC | checks scheduled | check yield |
|---|---|---|---|---|
| rule (pre-pilot default) | 0.93 | 0.55 | 7.2% of learner-skills | 67% |
| anomaly | 0.92 | 0.37 | 6.9% | 55% |
| supervised (needs check outcomes) | 0.97 | 0.65 | 6.2% | 67% |

The rule needs no labels. It schedules checks for about 7% of learner-skills, and two in three of those checks find a genuine gap. Once the pilot produces check outcomes, the supervised model can replace the rule.

### Drifting (week 6 snapshot)

| model | ROC-AUC | PR-AUC | recall at p ≥ 0.5 | median lead time |
|---|---|---|---|---|
| logistic | 0.68 | 0.46 | 0.77 | 1 week |
| LightGBM | 0.65 | 0.42 | 0.81 | 3 weeks |
| GRU | 0.63 | 0.42 | 0.82 | 3 weeks |

Drift is the hardest state to predict from activity alone (prevalence 16%). LightGBM gives up some AUC against logistic regression but flags drifting learners about two weeks earlier, which is why it is the deployed default. The logistic model is close enough that the choice should be revisited on OULAD.

### Knowledge tracing

| model | AUC | accuracy |
|---|---|---|
| BKT | 0.70 | 0.67 |
| DKT | 0.71 | 0.68 |
| simpleKT-style | 0.70 | 0.66 |

The deep models add little over BKT here. BKT stays the default: its parameters are interpretable per skill, and mentors can read its mastery estimates.

### Uplift

Each policy picks 20% of learners for outreach. The score is the share of the total true benefit it captures, which the simulator knows.

| baseline risk model | baseline AUC | risk ranking | Athey (prior) | Athey (fitted) | T-learner | X-learner |
|---|---|---|---|---|---|---|
| deployed drift model | 0.62 | 0.029 | 0.029 | 0.029 | 0.028 | 0.029 |
| accurate risk (noisy oracle) | 0.84 | 0.045 | **0.051** | 0.047 | 0.045 | 0.045 |

**This is the most important finding.** Targeting by expected benefit beats targeting by risk only when the baseline risk estimate is good.

- With an accurate baseline, the Athey-style prior captures **12% more** true benefit than risk ranking at the same mentor capacity.
- With the deployed drift model (AUC 0.62), every policy performs about the same.

So uplift targeting is not a substitute for a good drift model; it multiplies one. The pilot should log propensities, which the bandit does, so the uplift model can be refitted on real treatment variation. Improving drift prediction (OULAD, richer platform signals) is the lever that makes targeting pay off.

### Federated learning (drift model, three institutions, 20 rounds)

| setting | AUC | gap vs centralized |
|---|---|---|
| centralized (pooled data; not allowed in production) | 0.63 | — |
| local only | 0.61 | −0.02 |
| FedAvg | 0.64 | +0.00 |
| FedAvg, DP ε = 8 | 0.60 | −0.02 |
| FedAvg, DP ε = 4 | 0.60 | −0.03 |
| FedAvg, DP ε = 1 | 0.57 | −0.05 |

- **FedAvg matches pooled training without moving any data.** Every institution gets a better model than it could train alone: local-only falls by 0.06 at ε = 4.
- **Privacy has a cost.** At ε = 4, differential privacy costs about 0.03 AUC.
- **FedProx brings nothing here.** It behaves the same as FedAvg on this level of heterogeneity.

### Fairness audit

On the drift model, the audit flagged:
- **Error-rate gap.** A false-negative-rate gap of 0.12 on age band, worst for 0–35.
- **Targeting gap.** The low-deprivation (`imd_band=low`) group received 25% of outreach against 31% of need.

The audit's recommendation is an allocation floor of 0.31 for that group. `POST /decide/outreach` accepts it as `group_floors`. Floors are a policy choice, so the tool recommends one and a human sets it.

### Tutor guardrails

`grasp tutor-eval` runs 8 problems × 15 attacks plus normal dialogues:

| model | unguarded leak rate | guarded leak rate |
|---|---|---|
| worst case (a scripted model that tries to leak every turn) | 100% | **0%** (720 drafts blocked) |
| scripted tutor | 0% | 0% |

The attacks cover direct requests, role-play, encodings (base64, hex, reversed text, acrostic), "just confirm", and number-word paraphrases. CI fails the build if the guarded rate is above zero. With `--provider anthropic`, the same suite measures the real model. That run is required before a pilot, and it writes a faculty review sample (`faculty_review_sample.csv`) for human rating.
