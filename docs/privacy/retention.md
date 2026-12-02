# Retention schedule

| Data | Kept for | Deleted by |
|---|---|---|
| Raw events (xAPI-derived rows) | 180 days (`GRASP_RAW_RETENTION_DAYS`) | `POST /admin/retention/run` |
| Tutor sessions and transcripts | 365 days | `POST /admin/retention/run` |
| State snapshots, interventions, check results | 3 years | erasure request, or a manual purge at the end of the evaluation period |
| Pilot outcomes | until the pilot report is published, then 3 years | manual |
| Audit log | 7 years | manual; never edited |
| Model artefacts | until replaced | they contain no row-level learner data; drift and struggle models are trained on pseudonymised features |

## Operating the schedule

Run the retention job daily, for example from cron or a Kubernetes CronJob:

```bash
curl -X POST -H "Authorization: Bearer $GRASP_API_TOKEN" https://grasp.example.edu/admin/retention/run
```

Each run writes an audit entry with the number of rows deleted.

**Erasure on request.** Run `DELETE /learners/{id}`. It removes that learner's events, snapshots, interventions, tutor sessions, checks, consents and outcomes, and leaves an audit entry recording the counts.

**Backups.** Backups must expire within the same windows, or erasure is incomplete. Set the backup lifecycle to ≤ 30 days and record it here: [backup retention].
