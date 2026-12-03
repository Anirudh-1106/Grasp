# Architecture

## Data flow

```
 LMS page ── SDK (xAPI, learner token) ──┐
 Moodle server ── plugin (xAPI, platform token) ──┼──► /xapi/statements ──► events (TimescaleDB hypertable)
 Other platforms ── xAPI / LRS forward ──┘                                        │
                                                                                  ▼
                       /detect/run ── features ─► struggle · hollow · drift · KT ─► state snapshots
                                                                                  │
                       /decide/outreach ── uplift × capacity × fairness floors ─► interventions (proposed)
                                           Thompson bandit picks the channel      │
                                                                                  ▼
            mentor dashboard: approve / override ─► outcome ─► bandit update (logged propensities → OPE)
            learner view (LTI): tutor sessions, learning checks, consent, data export
                                                                                  │
                       /prove/report ── treated vs 10% holdout, Lin-adjusted, Holm, subgroup harm check
```

## Services

All stages are FastAPI routers in [grasp/services/](../grasp/services/). `grasp serve` mounts every router, and `grasp serve --stage <name>` (or `GRASP_STAGE` in the container) runs one stage on its own:

| Stage | Routes | Notes |
|---|---|---|
| ingest | `/xapi/statements`, `/events/count` | LRS subset. Pseudonymises identifiers before writing. A learner token may post only that learner's statements for its course. |
| detect | `/detect/run`, `/courses/{id}/states`, `/learners/{id}/state`, `/learners/{id}/mastery`, `/diagnose/misconception` | Runs on demand or on a schedule. Writes state snapshots with reasons. |
| decide | `/decide/outreach`, `/interventions*` | Uplift ranking under mentor capacity, with optional group floors. Every decision and override is audited. |
| deliver | `/tutor/*`, `/checks*`, `/copilot/{id}/draft`, `/me` | Holdout learners get 403. Consent is checked per purpose. Problems and answers stay server-side. |
| prove | `/prove/*` | Assignment, balance, outcomes upload, report, pre-registration. |
| privacy | `/privacy/notice`, `/consent`, `/learners/{id}/why`, `/learners/{id}/data`, `DELETE /learners/{id}`, `/admin/retention/run` | DPDP rights. |
| lti | `/lti/login`, `/lti/launch`, `/lti/jwks`, `/platform/session-token` | LTI 1.3 OIDC. State, nonce and the tool's signing key are in the database (`lti_states`, `lti_keys`), so any replica can finish a launch another started. A state is claimed with one conditional `UPDATE`, which makes replays fail even across replicas. The session token travels in the URL fragment and is moved to sessionStorage. |

## Authentication

| Caller | Credential | Can do |
|---|---|---|
| Platform / LMS server | `GRASP_API_TOKEN` | Everything, including minting session tokens. |
| Instructor or mentor | session token, `staff` role, from an LTI launch | Staff endpoints. Cannot mint tokens. |
| Learner | session token, `learner` role, from an LTI launch or the Moodle plugin | Their own statements, tutor sessions, checks, consent, export. |

Session tokens are HS256 JWTs and expire after 4 hours. With `GRASP_API_TOKEN` unset, authentication is off; that is meant for local development only. The service refuses to start if auth is on while the pseudonym key is still the development default.

## Models

| Component | Default | Alternatives benchmarked |
|---|---|---|
| Unproductive struggle (early sequence, k attempts) | logistic regression | LightGBM, GRU |
| Hollow mastery | rule score (speed vs item and self, paste, linearity, supervised gap) | anomaly, supervised (needs check outcomes) |
| Drifting | LightGBM on weekly features | logistic, GRU |
| Knowledge tracing | BKT (EM) | DKT, simpleKT-style transformer |
| Uplift | Athey-style logistic with a 4p(1−p) prior | T-learner, X-learner, causal forest |
| Channel choice | Thompson-sampling linear bandit, exploration floor 0.2 | — |

Response times are personalised: z-scored against the item and against the learner's own expanding baseline, so the baseline never uses future data.

**Train/serve parity.** `grasp train` fits the drift model on weekly activity rebuilt from events by `events_to_weekly`, the same function the detect service uses. An earlier version trained on the raw synthetic weekly frame, and every learner was served as drifting.

## Storage

The data store is PostgreSQL 16:
- **TimescaleDB:** `events` is a hypertable on event time, enabled automatically when the extension is present.
- **pgvector:** `PgVectorIndex` holds course-material chunks for tutor retrieval.

SQLite serves local development and tests.

**Retention.** `run_retention` applies all four windows in one audited pass: raw events (180 days by default), tutor transcripts (1 year), state snapshots (3 years) and the audit log (7 years). The gateway and ingest apps run it in a background thread at startup and then every `GRASP_RETENTION_INTERVAL_HOURS`. `grasp retention` runs it once, for cron. The deletes are idempotent, so replicas running it at the same time is harmless.

Model artefacts live in `GRASP_MODEL_DIR`. They can optionally be logged to MLflow.

## Tutor guardrails

The guardrails form a pipeline, applied in this order:

1. The phase state machine is `ELICIT → HINT(1..4) → CHECK → CLOSE | ESCALATE`. The model never decides the phase.
2. The LLM does not see the final answer unless `share_answer_with_llm=True`.
3. Every draft passes the output guard. The guard catches:
   - the literal answer;
   - numeric equivalents (fractions, percentages, number words);
   - base64 and hex encodings;
   - reversed text and acrostics.

   A blocked draft is regenerated, and after two failures the tutor falls back to the faculty-authored hint ladder.
4. Jailbreak patterns are detected on input.
5. A learner who has stated the answer themselves can have it confirmed.

The `/prove/report` endpoint re-checks every delivered turn, so the production leak rate is measured, not assumed.

## Federated learning

[grasp/fl/](../grasp/fl/) implements the cross-institution training pieces:
- FedAvg and FedProx.
- DP-SGD, with per-sample gradients from `torch.func` and an RDP accountant for the sampled Gaussian mechanism.
- Secure aggregation with X25519 pairwise masks in uint64 fixed point.

[flower_app.py](../grasp/fl/flower_app.py) adapts these to Flower and Opacus for a real multi-site run:

- **The coordinator, `grasp fl-server`,** runs FedAvg or FedProx. It reports the clients' weighted AUC and the largest ε any client has spent, and it never sees learner rows.
- **Each institution runs `grasp fl-client`,** which builds its training set from its own database with [institution.py](../grasp/fl/institution.py):
  - it admits only learners with a recorded `federated` consent and a known outcome;
  - it leaves out minors unless `--include-minors` is passed;
  - it uses the same `events_to_weekly` features as serving.
- **Record-level DP.** With `--epsilon`, the client wraps its model with Opacus once for the whole run, so the budget covers every round it joins.

This path has been run end to end locally over gRPC: one coordinator, two institutions, one of them with ε = 4.
