# Grasp

**Learning integrity and retention intelligence for digital education.**

Grasp reads the activity a learning platform already records. From that it works out which of four states each learner is in, and acts only where acting is expected to help. It then proves, against a randomized holdout, whether it helped.

| State | What it looks like | What Grasp does |
|---|---|---|
| **Unproductive struggle** | many attempts on a skill, no progress | Socratic tutor offers a hint (never the answer) |
| **Hollow mastery** | practice finished unusually fast or by paste | schedules a short, ungraded learning check |
| **Drifting** | engagement falling against the learner's own baseline | ranks for mentor outreach by *expected benefit*, not risk |
| **Productive struggle** | errors, but improving | deliberately left alone |

The system runs as one loop:

```
Detect ──► Diagnose ──► Decide ──► Deliver ──► Prove
events      states,      uplift      tutor,       10% randomized
(xAPI)      reasons,     targeting,  checks,      holdout, causal
            misconcep.   bandit      mentor        analysis
```

## What's in the repository

| Path | What it is |
|---|---|
| [grasp/](grasp/) | Python package: models, decision policies, tutor, causal analysis, federated learning, FastAPI services |
| [sdk/](sdk/) | TypeScript event-capture SDK: emits xAPI from LMS pages and stores no text content |
| [moodle/local_grasp/](moodle/local_grasp/) | Moodle plugin: quiz and grade events, missed deadlines, SDK injection |
| [dashboard/](dashboard/) | React + Vite + Recharts: mentor view, evidence (treated vs holdout) view, learner tutor view |
| [deploy/](deploy/) | Dockerfile and docker-compose (PostgreSQL with TimescaleDB and pgvector) |
| [docs/](docs/) | Architecture, label definitions, results, pilot protocol, DPDP compliance pack |
| [tests/](tests/) | Unit and end-to-end API tests |

## Quick start

Requires Python 3.12 and Node 22.

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[gbm,dev]"

grasp train                      # fit detectors on synthetic data -> models_store/
grasp demo                       # seed a demo database through the API, print links
(cd sdk && npm ci && npm run build)
(cd dashboard && npm ci && npm run build)
GRASP_DATABASE_URL=sqlite:///./grasp-demo.db grasp serve
```

Then open the URLs `grasp demo` printed:
- the mentor dashboard at `http://localhost:8000/app/#/mentor?course=C0`;
- a learner view with a session token.

The demo simulates a 1,000-learner course up to week 6. It then uploads simulated end-of-term outcomes, so the Evidence view has a treated-vs-holdout comparison to show.

Other commands:

```bash
pytest -q                                  # tests (PostgreSQL tests run when GRASP_TEST_PG_URL is set)
grasp benchmark --out runs/full            # offline evaluation -> runs/full/REPORT.md
grasp tutor-eval --max-leak-rate 0         # answer-leak red-team of the tutor guardrails
grasp prereg --learners 1500               # pre-registration text with power calculation
```

The tutor and copilot run offline with a scripted model by default. To use Claude, set:

```bash
GRASP_LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=...
```

## Deploying for an institution

See [deploy/](deploy/) and [docs/architecture.md](docs/architecture.md). In short:

```bash
cp deploy/.env.example deploy/.env           # set secrets, LTI and CORS values
docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
docker compose -f deploy/docker-compose.yml exec api grasp train --model-dir /srv/models
```

Then:
1. Install the Moodle plugin ([moodle/local_grasp/README.md](moodle/local_grasp/README.md)).
2. Register Grasp as an LTI 1.3 external tool.
3. Write the pilot's pre-registration ([docs/pilot-protocol.md](docs/pilot-protocol.md)) before the term starts.

Each institution runs its own deployment, and raw learner data never leaves it. The shared model is trained by federated learning: only differentially private, securely aggregated updates leave the institution.

## Status and limits

These are stated plainly because the Prove step depends on them:

- **Every number in [docs/results.md](docs/results.md) comes from synthetic data.** It validates that the pipeline works end to end. It is not evidence that Grasp helps learners. The loaders for OULAD (drift) and ASSISTments (struggle and knowledge tracing) are in place. Those public-data results and the pilot are the evidence that counts.
- **Uplift targeting depends on the baseline risk model.** It beats risk ranking only when the baseline risk is reasonably accurate. With a weak drift model it does no better. See [docs/results.md](docs/results.md#uplift).
- **Hollow-mastery labels need checks.** They can only be measured once learning checks exist, so before the pilot the detector runs as a rule that decides who gets a check.
- **The learner mobile app (Flutter) is not built.** The learner experience is the responsive web view in [dashboard/](dashboard/), reached through LTI.
- **Some parts are untested locally.** PostgreSQL, TimescaleDB, pgvector and the Docker image were not run on the development machine. CI covers them through a database service container and an image build.
