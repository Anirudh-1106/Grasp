# Personal-data breach runbook

A breach is any unauthorised processing, disclosure, alteration, loss of access to, or destruction of learner data. Accidental cases count too. When in doubt, treat it as a breach and start here.

## Contacts (fill in)

| Role | Name | Phone / email |
|---|---|---|
| Incident lead (Grasp operator) | | |
| Institution DPO | | |
| Institution IT security | | |
| Legal counsel | | |
| Data Protection Board of India | portal / address per the current Rules | |

## First hour: contain

1. **Start a log.** Open an incident log with the time noticed, the reporter and the first facts, and timestamp every later step.
2. **Revoke and rotate.**
   - Rotate `GRASP_API_TOKEN` and the database password.
   - Revoke any leaked session tokens by rotating `GRASP_PSEUDONYM_KEY`. Note that this invalidates sessions **and** re-keys pseudonyms, so take a mapping snapshot first if continuity matters.
   - Rotate the LTI tool key. The JWKS is regenerated on restart.
3. **Isolate.** If the API or database is exposed, take it off the network. The LMS keeps working without Grasp.
4. **Preserve evidence.** Snapshot logs, the audit table and affected hosts before changing anything else.

## First 24 hours: assess

- **What data.** Raw events, transcripts, outcomes, or audit records? Pseudonymised or not? The key matters: pseudonyms plus the key are re-identifiable.
- **Whose data.** Which learners (count, courses), and are minors included?
- **What happened.** How did it happen, and is it ongoing?
- **Consequences.** Is there likely harm to learners?

## Notify

DPDP s.8(6) requires the Fiduciary (the institution) to notify the Data Protection Board and **each affected learner**, in the form and manner the Rules prescribe. The Rules require an intimation without delay and a detailed report within 72 hours of becoming aware. Confirm the current deadlines with counsel at the time.

The learner notice should state:
- what happened and when;
- what data was involved;
- the likely consequences;
- what has been done;
- what learners can do;
- a contact point.

Grasp operators notify the institution's DPO immediately; the institution notifies the Board and learners.

## Within two weeks: recover and review

- Fix the root cause.
- Restore from known-good state.
- Verify with the audit log that no unauthorised changes persist.
- Write a post-incident review covering the timeline, the cause, the data affected, the notifications sent, and the changes made. File it with the processing record.
