# local_grasp: Grasp for Moodle

This plugin connects a Moodle site to a Grasp server. Grasp is opt-in per course, and the plugin does three things in enabled courses:

1. **Quiz and grade events.** It sends one xAPI statement per answered quiz question. Each statement carries correctness, time on the question, retries in interactive mode, and the skill (taken from the question's first tag, otherwise its category). It also sends one statement per graded activity. Observers only queue ad-hoc tasks, so page loads never wait on Grasp, and failed sends are retried.
2. **Missed deadlines.** A nightly task reports assignments that passed their due date without a submission. It respects extensions and user overrides.
3. **Page activity.** It loads the Grasp SDK on course pages, for learners only. The SDK reports:
   - session start and end;
   - time the Moodle tab spent hidden (the page's own Page Visibility state);
   - video play, pause, seek and speed changes;
   - writing-process summaries.

   No answer text is collected. The SDK never touches the webcam, the microphone, other tabs or the operating system.

## Identity

Moodle user ids never reach Grasp storage. Statements carry `<wwwroot>|<userid>`, and the Grasp server swaps that for its keyed pseudonym before writing anything.

That pseudonym is the same one Grasp derives on an LTI 1.3 launch from this site, so these routes all resolve to one learner record:
- the plugin's events;
- the in-page SDK;
- the Grasp learner and mentor views (added to Moodle as an External tool).

The browser gets only the pseudonymous id and a 4-hour session token. That token is scoped to the learner and course, and it can only post that learner's statements. The platform API token stays on the Moodle server.

## Install

1. Copy `local_grasp` to `moodle/local/grasp` and visit *Site administration > Notifications*.
2. Go to *Site administration > Plugins > Local plugins > Grasp learning telemetry* and set:
   - the Grasp server URL;
   - the platform API token (`GRASP_API_TOKEN` on the server);
   - the enabled course ids.
3. On the Grasp server, set `GRASP_CORS_ORIGINS` to include this site's origin, and build the SDK (`cd sdk && npm run build`). The API serves the SDK at `/sdk/index.js`.
4. For the learner tutor and mentor dashboard, add Grasp as an LTI 1.3 External tool:
   - tool URL: `https://<grasp>/lti/launch`
   - initiate login URL: `https://<grasp>/lti/login`
   - public keyset: `https://<grasp>/lti/jwks`

   Then copy the platform's issuer, client id, auth URL and keyset URL into the server's `GRASP_LTI_*` settings.

**Network security.** By default Moodle refuses outgoing requests to private addresses (10.x, 172.16–31.x, 192.168.x, localhost) and to ports other than 80 and 443 (*Site administration > General > Security > HTTP security*). Serve Grasp over HTTPS on port 443 behind the reverse proxy the deployment guide describes. If it sits on an internal address, add that host to the allowed list rather than switching the checks off. Until then the plugin's requests fail quietly, and Moodle's task log shows the retries.

Supports Moodle 4.1 to 4.5. Moodle 4.4+ uses the output hook in `db/hooks.php`; older versions use `local_grasp_before_footer()`.

## Tests

CI installs Moodle 4.1 and 4.5 with this plugin on PostgreSQL (via [moodle-plugin-ci](https://moodlehq.github.io/moodle-plugin-ci/)), runs the Moodle code checker and plugin validation, then runs the PHPUnit tests in `tests/`:
- statement shapes;
- the per-course switch;
- chunked sending, and retry when the server is unreachable;
- the session-token cache;
- observers queueing work only in enabled courses;
- the deadline scan honouring submissions, extensions and overrides.

To run them in your own Moodle checkout:

```
vendor/bin/phpunit --testsuite local_grasp_testsuite
```

## Privacy

The plugin stores no personal data in Moodle. It declares the external location to the Moodle privacy API. Export, erasure and consent choices for the Grasp copy are served by Grasp's `/privacy/*` endpoints and linked from the notice shown under course pages.

## License

GNU GPL v3 or later, as Moodle requires of its plugins. The rest of the Grasp repository is MIT-licensed.
