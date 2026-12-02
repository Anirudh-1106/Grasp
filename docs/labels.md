# Label definitions

Every learner state has a written, parameterised rule ([grasp/models/labels.py](../grasp/models/labels.py)). Unproductive struggle has no agreed operationalisation in the literature, so the main rule comes with alternatives. The benchmark reports how sensitive results are to the choice.

## Unproductive struggle (wheel-spinning)

The main rule follows Beck & Gong:
- **Mastery** is reached at the first run of **3 consecutive correct** answers on a skill.
- **Wheel-spinning** means mastery is not reached within **10 attempts**.
- **Censored** sequences are those that stop before 10 attempts without mastery. They get **no label**: we cannot know whether the learner would have mastered the skill. Treating them as negatives would bias detectors toward learners who give up early.

| Variant | Run | Window | Use |
|---|---|---|---|
| `beck_gong` | 3 | 10 | primary |
| `strict_run2_w8` | 2 | 8 | sensitivity |
| `lenient_run3_w15` | 3 | 15 | sensitivity |

**Detection is early.** The detector sees only the first *k* attempts (k = 3–7) and predicts the label, which is defined on up to 10 attempts. A learner it flags at attempt 5 can still be helped.

## Productive struggle

The learner reaches mastery within the window **and** made at least 2 errors in their first 4 attempts. At serving time, a skill is productive when its errors are ≥ 2 and the last three attempts are ≥ 50% correct. Grasp intentionally does nothing here: struggle that resolves is how learning happens.

## Hollow mastery

Practice correctness is ≥ 0.7 on a skill, **and** a later unassisted check on the same skill scores ≤ 0.5.

The label exists only once checks exist. Before the pilot, the detector runs as a weighted rule over:
- speed relative to the item and to the learner's own norm;
- paste share;
- composition linearity;
- the fast-and-correct rate;
- the supervised-vs-unsupervised correctness gap.

The rule decides **who gets a check**, never what anyone is accused of. A check confirms or sends the learner back to practice. It is never graded or disciplinary.

## Drifting

Snapshot at week *w*. A learner is drifting if they finally withdraw or fail, **or** have no platform activity for ≥ 14 days right after *w*. The detector uses weekly activity up to *w*:
- clicks;
- sessions;
- trend against the learner's own first weeks;
- missed deadlines;
- assessment trend;
- inactivity.

The benchmark also reports median lead time (weeks between the first flag and the event).

## Activity counting

Weekly `clicks` = learner-initiated events (attempts, hints, sessions, video, writing, checks). Where the platform reports a click count on a session event (LMS logs, the synthetic generator), that count is used for the session instead of 1. Training and serving use the same function, `grasp.pipeline.events_to_weekly`.
