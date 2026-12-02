# @grasp/sdk

This SDK captures in-platform learning activity as xAPI statements for Grasp. It never collects text content. It has no webcam, microphone, operating-system or cross-tab access. Visibility is the page's own Page Visibility state.

## Use

The Grasp API serves the built SDK at `/sdk/index.js`. The learner id and token come from your server, either via `POST /platform/session-token` with the platform API token, or from an LTI launch. Never put the platform token in a page.

```html
<script type="module">
  import { init } from "https://grasp.example.edu/sdk/index.js";
  const grasp = init({
    endpoint: "https://grasp.example.edu/xapi/statements",
    courseId: "C101",
    learnerId: "p_3f9a…",      // pseudonym from the token response
    token: "eyJ…",             // learner session token (4 h)
  });

  grasp.trackAttempt({ itemId: "q17", skillId: "fractions", correct: false, durationS: 41, hints: 1 });
  grasp.trackHint("q17", "fractions");
  grasp.observeVideo(document.querySelector("video"), "lecture-3");
  const done = grasp.observeWriting(document.querySelector("textarea"), "essay-2", "argument");
  form.addEventListener("submit", () => done());   // sends paste share, linearity, revisions, pauses
</script>
```

## What it sends

| Call | xAPI verb |
|---|---|
| `start()` / page hide | `initialized` / `terminated` |
| tab hidden then shown | `changed-visibility` (seconds hidden) |
| `trackAttempt` | `answered` (success, duration, attempt number per skill, hints) |
| `trackHint` | `requested-hint` |
| `trackAssessment` | `scored` |
| `observeVideo` | `played` / `paused` / `seeked` / `ratechanged` |
| `observeWriting` | `composed` (aggregates only) |

Statements are batched: 25 per request, flushed every 5 s. Failures back off exponentially. The queue is bounded at 2,000 statements, and the oldest are dropped first. On page hide the queue flushes through `sendBeacon`, or through keepalive `fetch` when a token is set.

## Develop

```bash
npm ci && npm run build && npm test
```
