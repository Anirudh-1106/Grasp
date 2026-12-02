# Record of processing

| | |
|---|---|
| **Fiduciary** | [Institution], [address], DPO: [name, contact] |
| **Processor** | Grasp deployment at [host/region], operated by [team] |
| **Data principals** | Learners enrolled in participating courses. Mentors and instructors, as users. |
| **Legal basis** | Notice and consent (DPDP s.6), with per-purpose withdrawal. [Counsel to confirm whether any legitimate use under s.7 applies to essential support processing.] |

## Purposes and data

| Purpose | Data used | Consent withdrawable | Code |
|---|---|---|---|
| Essential state detection driving the institution's own support | attempts, activity, deadlines, scores | no (core service, per notice) | `/detect/run` |
| Tutor hints | the current problem, the learner's chat messages | yes (`tutor`) | `/tutor/*` |
| Learning checks | transfer answer correctness and an explanation score; the explanation text is graded, not stored | yes (`checks`) | `/checks*` |
| Mentor outreach | state, reasons, first name | yes (`mentor_outreach`) | `/decide/outreach`, `/copilot/*` |
| Evaluation (pilot) | arm, end-of-term outcomes, pre-registered covariates | part of the pilot design approved by ethics | `/prove/*` |
| Research publication | de-identified aggregates only | yes (`research`); never for minors | — |
| Federated model training | local gradients only, clipped, DP-noised, securely aggregated | yes (`federated`) | `grasp/fl` |

## Recipients

| Recipient | What they receive |
|---|---|
| Institution mentors and instructors | Through the dashboard, after authenticating by LTI. |
| LLM provider (optional) | Problem and chat text, no identifiers. |
| Other institutions | Nothing raw. Only DP-protected aggregate model updates. |

## Transfers outside India

None by default. If the Claude provider is enabled, chat text is processed by Anthropic. Record the region and the contract terms here, and check them against any restriction notified under DPDP s.16.

## Security measures

**Access and identity**
- Bearer-token auth with role-scoped session tokens (4 h).
- Holdout and consent enforcement in every learner-facing route.

**Data protection**
- Keyed pseudonyms.
- TLS at the reverse proxy.
- Database credentials held in the environment, not in code.

**Accountability**
- An audit log of every decision, override, erasure and purge.

**Retention**
- Enforced by `/admin/retention/run`, scheduled daily.

## Automated decision-making

Grasp ranks learners for outreach and schedules checks automatically, and in each case a human decides what happens:
- Outreach is proposed to a mentor, who approves or overrides it.
- A check confirms a topic or sends the learner back to practice.

No consequential decision is made automatically.

Fairness audits run on every model release:
- Per-group false-negative-rate and calibration gaps.
- A targeting audit with recommended group floors.
