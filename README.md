<div align="center">

# Grasp

**Learning integrity and retention intelligence for digital education**

Grasp finds the learners who are stuck, falsely confident, or drifting away. It helps where help is expected to make a difference, and it proves with a randomized holdout whether that help worked.

[![CI](https://github.com/Anirudh-1106/Grasp/actions/workflows/ci.yml/badge.svg)](https://github.com/Anirudh-1106/Grasp/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6)
![FastAPI](https://img.shields.io/badge/FastAPI-services-009688)
![LTI 1.3](https://img.shields.io/badge/LTI-1.3-555)
![xAPI](https://img.shields.io/badge/xAPI-1.0.3-555)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[How it works](#how-it-works) · [Screenshots](#screenshots) · [Quick start](#quick-start) · [Results](#results) · [Docs](#documentation)

</div>

---

## Why Grasp

Digital courses record every click, attempt and deadline, yet most early-warning systems only rank learners by *risk*. Risk ranking has three gaps:

- It sends mentors to learners who would have been fine anyway, or who are beyond a short check-in.
- It cannot tell a learner who is **struggling productively** (who should be left alone) from one who is **spinning their wheels**.
- It never checks whether the intervention helped.

Grasp separates four learner states and treats each differently:

| State | What it looks like in the logs | What Grasp does |
|---|---|---|
| **Unproductive struggle** | many attempts on a skill, no progress | a Socratic tutor offers hints and **never gives the answer** |
| **Hollow mastery** | practice finished unusually fast or by paste | schedules a short, ungraded learning check, never an accusation |
| **Drifting** | engagement falling against the learner's *own* baseline | ranks for mentor outreach by **expected benefit**, not by risk |
| **Productive struggle** | errors, but improving | deliberately does nothing |

Every claim Grasp makes is testable. A random 10% of learners get the institution's usual support only. At the end of term Grasp reports the effect with pre-registered statistics, including whether any subgroup was made worse off.

## How it works

```mermaid
flowchart LR
    A[LMS pages<br/>Moodle plugin<br/>xAPI] -->|events| D
    subgraph Loop[" "]
      D[Detect<br/>struggle · hollow · drift<br/>knowledge tracing] --> G[Diagnose<br/>reasons · misconceptions]
      G --> C[Decide<br/>uplift targeting<br/>bandit · OPE]
      C --> V[Deliver<br/>guardrailed tutor<br/>checks · mentor copilot]
    end
    V --> P[Prove<br/>10% randomized holdout<br/>causal analysis]
    P -. refits .-> C
```

| Stage | What runs |
|---|---|
| **Detect** | Early wheel-spin detection from the first *k* attempts. A hollow-mastery score from speed against the item and the learner's own norm, paste share and composition linearity. Weekly drift risk. BKT, DKT and simpleKT knowledge tracing. |
| **Diagnose** | A plain-language reason for every flag. A misconception library, for example "adds numerators and denominators". |
| **Decide** | Athey-style uplift model plus T- and X-learners. Allocation under mentor capacity with fairness floors. A Thompson-sampling bandit picks the outreach channel and logs propensities for off-policy evaluation (IPS, SNIPS, doubly robust). |
| **Deliver** | A Socratic tutor behind an answer-leak guard. The guard catches literal answers, numeric equivalents, base64 and hex, reversed text and acrostics, and jailbreak attempts. Also: transfer checks, and a mentor copilot that drafts messages for a human to send. |
| **Prove** | Salted-hash holdout assignment. Lin-adjusted estimates with HC2 errors, Holm correction, subgroup harm checks, achieved power, and a generated pre-registration. |
| **Learn across institutions** | FedAvg and FedProx with DP-SGD (RDP accountant) and X25519 secure aggregation. Raw data never leaves an institution. |

## Screenshots

<table>
<tr>
<td width="50%"><img src="docs/images/mentor-view.png" alt="Mentor view: learners ordered by need and expected benefit, with reasons"/><br/><sub><b>Mentor view.</b> Who needs you this week, why, and how much a check-in is expected to help.</sub></td>
<td width="50%"><img src="docs/images/mentor-panel.png" alt="Learner detail with model reasons and a drafted check-in message"/><br/><sub><b>Copilot.</b> The model's reasons and an editable draft. The mentor approves or overrides it.</sub></td>
</tr>
<tr>
<td><img src="docs/images/evidence.png" alt="Evidence view: Grasp vs holdout outcomes with confidence intervals"/><br/><sub><b>Evidence.</b> Treated vs holdout, with confidence intervals, achieved power and subgroup checks.</sub></td>
<td><img src="docs/images/learner.png" alt="Learner tutor refusing to give the answer and asking a guiding question"/><br/><sub><b>Learner tutor.</b> It asks what you tried and guides you; it won't hand over the answer.</sub></td>
</tr>
</table>

<sub>All screenshots come from `grasp demo`: a simulated 1,000-learner course at week 6. The numbers are not real outcomes.</sub>

## Quick start

You need Python 3.12 and Node 22.

```bash
git clone https://github.com/Anirudh-1106/Grasp.git && cd Grasp
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[gbm,dev]"

grasp train                                   # fit the detectors -> models_store/
grasp demo                                    # simulate a course through the API; prints links
(cd sdk && npm ci && npm run build)           # in-page SDK, served at /sdk
(cd dashboard && npm ci && npm run build)     # dashboard, served at /app
GRASP_DATABASE_URL=sqlite:///./grasp-demo.db grasp serve
```

Open http://localhost:8000/app/#/mentor?course=C0 for the mentor view. `grasp demo` also prints a learner link with a 4-hour session token. The interactive API docs are at http://localhost:8000/docs.

The tutor and copilot run offline with a scripted model by default. To use Claude instead:

```bash
pip install -e ".[llm]"
export GRASP_LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=sk-...
```

### CLI

| Command | What it does |
|---|---|
| `grasp train [--oulad DIR] [--assistments CSV]` | Fit the struggle, hollow, drift and KT models, then store held-out metrics with them |
| `grasp demo` | Seed a demo database through the real API |
| `grasp serve [--stage ingest\|detect\|decide\|deliver\|prove]` | Run all services, or one stage |
| `grasp benchmark [--quick]` | Offline evaluation of every component → `runs/*/REPORT.md` |
| `grasp tutor-eval [--provider anthropic]` | Red-team the tutor: 8 problems × 15 attacks |
| `grasp prereg --learners 1500` | Pre-registration text with a power calculation |
| `grasp simulate` | Write a synthetic dataset to disk |

## Results

Offline evaluation on synthetic data: two cohorts of 1,500 learners across three non-IID institutions. The full tables are in [docs/results.md](docs/results.md).

| Component | Result |
|---|---|
| Unproductive struggle, first 5 attempts | ROC-AUC **0.79** (logistic regression beats LightGBM and GRU) |
| Hollow mastery, rule, no labels needed | ROC-AUC **0.93**; checks ~7% of learner-skills, and 2 in 3 checks find a real gap |
| Drifting, week 6 | ROC-AUC **0.65–0.68**, flagged up to 3 weeks ahead |
| Uplift vs risk targeting | **+12%** more true benefit captured, but only when baseline risk is accurate |
| Federated learning | FedAvg matches pooled training (0.64 vs 0.63 AUC); DP at ε = 4 costs ~0.03 |
| Tutor guardrail, worst-case leaky model | leak rate **100% → 0%** (720 drafts blocked) |

> **These numbers validate the pipeline. They are not evidence about real learners.** The loaders for OULAD and ASSISTments are included, and those runs plus the pilot are what count. The uplift result has a practical lesson: targeting by expected benefit *multiplies* a good drift model and does not replace one.

## Integrating with an LMS

| Path | How |
|---|---|
| **Moodle** | Install [moodle/local_grasp](moodle/local_grasp/). It sends per-question quiz results, grades and missed deadlines through ad-hoc tasks, and adds the SDK to course pages for learners only. Grasp is opt-in per course. |
| **Any LMS, LTI 1.3** | Register Grasp as an external tool (`/lti/login`, `/lti/launch`, `/lti/jwks`). Instructors land on the mentor view and learners on the tutor view. |
| **Any page, SDK** | Use [@grasp/sdk](sdk/) for attempts, hints, video, visibility and writing-process summaries. No text content, no webcam, mic or OS access. |
| **Any source, xAPI** | `POST /xapi/statements` with standard xAPI 1.0.3 statements. |

All four paths resolve to the same keyed pseudonym, so one learner is one record.

## Deploying

```bash
cp deploy/.env.example deploy/.env            # secrets, LTI and CORS values
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
docker compose -f deploy/docker-compose.yml exec api grasp train --model-dir /srv/models
```

This brings up PostgreSQL 16 (TimescaleDB for events, pgvector for course-material retrieval) and the API with the dashboard and SDK built in. Each institution runs its own deployment. Put a TLS reverse proxy in front, since LTI requires HTTPS. Run `POST /admin/retention/run` daily.

Before a pilot, follow [docs/pilot-protocol.md](docs/pilot-protocol.md): fix the randomization salt, check power, and register the analysis plan **before** the term starts.

## Privacy and ethics

Grasp is built around constraints that institutions and learners can verify in the code:

- **Pseudonymous by design.** HMAC-keyed ids; names and LMS ids are never stored.
- **Minimal collection.** Counts, timings and summaries only. No typed text, camera, microphone or cross-tab data.
- **Never punitive.** No state label feeds grades, admission, progression or misconduct decisions. Checks are ungraded.
- **Humans decide.** Outreach is proposed to a mentor, who approves or overrides it, and every override is audited.
- **Learner rights in the product.** Per-purpose consent switches, "why am I seeing this", data download, and erasure.
- **Fairness audits.** Per-group error and calibration gaps, plus outreach-share audits with recommended floors.

The [DPDP compliance pack](docs/privacy/) has a notice template, the record of processing, the retention schedule and a breach runbook for India's Digital Personal Data Protection Act. It is a template for the institution's DPO and counsel, not legal advice.

## Repository layout

```
grasp/                 Python package
├── events/            xAPI ⇄ internal events
├── data/              synthetic generator, OULAD and ASSISTments loaders
├── features/          attempt and weekly features (personalised baselines, no leakage)
├── models/            labels, BKT/DKT/simpleKT, struggle, hollow, drift, learner states
├── decide/            uplift models, Thompson bandit, off-policy evaluation, allocation
├── deliver/           LLM clients, tutor and guardrails, checks, copilot, misconceptions
├── prove/             randomization, causal analysis, pilot report and pre-registration
├── fl/                DP-SGD, secure aggregation, federated simulation, Flower adapter
├── fairness/ explain/ privacy/ db/
├── services/          FastAPI routers and LTI 1.3
└── cli.py             the `grasp` command
sdk/                   TypeScript event SDK
dashboard/             React + Vite + Recharts (mentor, evidence, learner)
moodle/local_grasp/    Moodle plugin
deploy/                Dockerfile, docker-compose, env template
docs/                  architecture, labels, results, pilot protocol, DPDP pack
tests/                 unit and end-to-end API tests
```

## Development

```bash
pytest -q                                         # Python tests
GRASP_TEST_PG_URL=postgresql+psycopg://... pytest tests/test_postgres.py
(cd sdk && npm test)                              # SDK tests
(cd dashboard && npm run dev)                     # dashboard with hot reload, proxied to :8000
```

CI (`.github/workflows/ci.yml`) runs on every push:
- the Python tests, against a TimescaleDB + pgvector service;
- the tutor red-team, which fails on any leak;
- a quick benchmark;
- the SDK build and tests;
- the dashboard build;
- the Docker image build.

## Documentation

| Document | Contents |
|---|---|
| [Architecture](docs/architecture.md) | Services, auth model, storage, models, guardrails, federated learning |
| [Label definitions](docs/labels.md) | Exact rules for each state, with sensitivity variants |
| [Results](docs/results.md) | Full offline evaluation and what it does and doesn't show |
| [Pilot protocol](docs/pilot-protocol.md) | How to run and analyse the randomized pilot |
| [DPDP pack](docs/privacy/) | Notice, processing record, retention, breach runbook |
| [Moodle plugin](moodle/local_grasp/README.md) · [SDK](sdk/README.md) | Integration guides |

## Status and limitations

- **Evidence.** All results so far are synthetic. Real-data evaluation (OULAD, ASSISTments) and the pilot are the next steps.
- **Hollow-mastery labels.** They need learning-check outcomes, so until the pilot the detector runs as a transparent rule.
- **Mobile app.** The Flutter learner app is not built yet. The learner experience is the responsive web view, reached through LTI.
- **Untested here.** The Moodle plugin has not been run against a live Moodle. The PostgreSQL and Docker paths are exercised in CI, not on the development machine.
- **Single replica.** LTI state is kept in memory, so running more than one API replica needs a shared store.

## Tech stack

- **Python:** NumPy, pandas, scikit-learn, LightGBM, PyTorch, FastAPI, SQLAlchemy, Anthropic SDK.
- **TypeScript and web:** React, Vite, Recharts.
- **Data:** PostgreSQL with TimescaleDB and pgvector.
- **Packaging and CI:** Docker, GitHub Actions.
- **Learning technology:** Moodle (PHP), LTI 1.3, xAPI 1.0.3.

## License

[MIT](LICENSE). The one exception is the Moodle plugin in [moodle/local_grasp/](moodle/local_grasp/), which is licensed GPL v3 or later because it runs inside Moodle.
