# Pilot protocol

The Prove step is what makes Grasp's claims testable. This page is the operating procedure. The pre-registration itself is generated from the pilot plan, so its power numbers always match the code that analyses the results:

```bash
grasp prereg --learners 1500 --baseline 0.70 --institution "Partner College" --term "Jan–May 2027"
```

## Before the term

1. **Fix the salt.** Set `GRASP_RANDOMIZATION_SALT` once and record it in the pre-registration. Assignment is `SHA-256(salt ‖ learner id)`, which makes it deterministic and auditable, and nobody can steer it. Changing the salt mid-pilot invalidates the experiment.
2. **Check power.** With 1,500 learners and a 10% holdout, the minimum detectable effect at 80% power is about **11 pp on completion** (baseline 70%) and **0.04 on the unassisted score**. If effects that large are not realistic, add courses before launch. Do not run underpowered.
3. **Register.** File the generated pre-registration (OSF or the institution's registry) with ethics approval, before any outcome data exists.
4. **Collect covariates.** Gather the covariates named in the plan, e.g. `prior_gpa` and early activity, all measured before randomisation.

## During the term

- Holdout learners get everything the institution already provides, and no Grasp intervention: no tutor, no checks, no Grasp-initiated outreach. The API enforces this with a 403. Mentors still see holdout learners in the dashboard, labelled, so nobody is ignored.
- The bandit logs a propensity for every outreach decision. That lets the channel policy be re-evaluated offline (IPS, SNIPS, doubly robust) without another experiment.
- Watch the guardrails weekly:
  - opt-out rate;
  - complaints;
  - the tutor leak rate (`/prove/report` re-checks every delivered turn; the ceiling is 0.5%).

## After the term

1. Upload outcomes as `learner_id, completed, unassisted_score, <covariates>`, either from the Evidence view or with `POST /prove/outcomes`.
2. `GET /prove/report` reports:
   - **Estimates:** intention-to-treat effects, Lin-adjusted with HC2 standard errors and the unadjusted difference alongside.
   - **Multiple-comparison correction:** Holm correction across the two primary outcomes.
   - **Subgroup harm:** effects per subgroup, Holm-corrected within each dimension, with a "made worse" flag.
   - **Power actually achieved:** the minimum detectable effect for the realised group sizes. A warning appears when the holdout has fewer than 100 learners: normal-approximation intervals are unreliable there, and chance differences look large.
3. Success means:
   - a significant lift on a primary outcome;
   - **and** no subgroup made worse;
   - **and** a leak rate under the ceiling.

   Report the result whichever way it comes out.

## What the demo shows

`grasp demo` runs this whole procedure on simulated data, so the Evidence view has something to render. Those numbers demonstrate the mechanics. They are not evidence about Grasp.
