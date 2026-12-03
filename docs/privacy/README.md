# DPDP compliance pack

These documents support an institution deploying Grasp under India's Digital Personal Data Protection Act, 2023 and its Rules. They are templates, written against what the code actually does. The institution's Data Protection Officer and legal counsel must review and adapt them before a pilot. **They are not legal advice.**

| Document | Purpose |
|---|---|
| [notice.md](notice.md) | Notice to learners (DPDP s.5): what is processed, why, and their rights |
| [processing-record.md](processing-record.md) | Record of processing: purposes, data, recipients, safeguards |
| [retention.md](retention.md) | Retention schedule and how deletion is carried out |
| [breach-runbook.md](breach-runbook.md) | Personal-data breach response |

## Roles

| Role | Who |
|---|---|
| **Data Fiduciary** | The institution. It decides why and how learner data is processed. |
| **Data Processor** | The Grasp deployment, run by or for the institution. Each institution runs its own instance, and raw learner data never leaves it. |
| **LLM sub-processor** | Anthropic, only when `GRASP_LLM_PROVIDER=anthropic`. Tutor turns and copilot drafts send problem text and the learner's chat messages. They do not send learner identifiers. The default scripted provider sends nothing. |

## Safeguards built into the code

| Safeguard | What the code does |
|---|---|
| **Pseudonymisation at the door** | `HMAC-SHA256(GRASP_PSEUDONYM_KEY, issuer|user)`. LMS user ids and names are never stored. The only exception is a first name, shown to the learner's mentor. |
| **Data minimisation** | The SDK sends counts, timings and summaries, never typed text. It has no webcam, microphone, OS, or cross-tab access. |
| **Purpose limitation** | Consent per purpose (`tutor`, `checks`, `mentor_outreach`, `research`, `federated`), enforced in the API. No state label is used for grades, admission, placement, progression, or misconduct decisions. |
| **Rights** | Access/export (`GET /learners/{id}/data`), erasure (`DELETE /learners/{id}`), consent withdrawal (`POST /consent`), and an explanation of any prompt (`GET /learners/{id}/why`). |
| **Accountability** | An append-only audit log covers ingest, detection, plans, approvals and overrides, erasure, and retention runs. |
| **Cross-institution learning** | Federated learning only. Updates are clipped, noised (DP-SGD, ε reported) and securely aggregated. |

## Open items for the institution

| Item | What the institution must do |
|---|---|
| **Learners under 18** | DPDP s.9 requires verifiable parental consent and restricts tracking and behavioural monitoring of children. Grasp marks minors (`is_minor`) and keeps them out of research use. Deploying to under-18 cohorts needs legal review of s.9 and any exemption available to educational institutions under the Rules, before launch. |
| **Consent defaults** | `research` and `federated` are opt-in: no recorded choice means no. `tutor` and `checks` are on until the learner switches them off. One function, `consent_decision` in `grasp/privacy`, applies this rule for the API, the FL client and both learner apps. Minors are never used for research. |
| **Federated training** | `grasp fl-client` builds its training set with `grasp.fl.institution.institution_dataset`. It admits only learners with recorded `federated` consent and a known outcome, and leaves out minors unless `--include-minors` is passed (which needs verifiable parental consent). |
| **Data Protection Board contact** | Fill in the breach runbook's contact list. |
