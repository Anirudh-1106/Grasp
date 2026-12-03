#!/usr/bin/env sh
# End-to-end check of a running deployment: health, static assets, the platform-token path a
# Moodle site uses, xAPI ingest in the plugin's exact shape, detection, the dashboard and the
# retention job. CI runs it against the docker compose stack.
#
#   GRASP_URL=http://127.0.0.1:8000 GRASP_API_TOKEN=... sh deploy/smoke.sh
set -eu

URL=${GRASP_URL:-http://127.0.0.1:8000}
TOKEN=${GRASP_API_TOKEN:?set GRASP_API_TOKEN}
AUTH="Authorization: Bearer $TOKEN"
TMP=${TMPDIR:-/tmp}/grasp-smoke.$$
trap 'rm -f "$TMP".*' EXIT

step() { printf '\n== %s\n' "$1"; }
fail() { echo "FAIL: $1" >&2; exit 1; }

# call METHOD PATH [curl args...]: print the response body; on an HTTP error, fail with the
# status and the body so the cause is visible.
call() {
  method=$1; path=$2; shift 2
  code=$(curl -sS -o "$TMP.out" -w '%{http_code}' -X "$method" "$URL$path" "$@") || fail "$method $path: no connection"
  case "$code" in
    2*) cat "$TMP.out" ;;
    *) fail "$method $path -> HTTP $code: $(head -c 800 "$TMP.out")" ;;
  esac
}

step "waiting for /health"
i=0
until curl -fsS "$URL/health" >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -gt 60 ] && fail "API never became healthy"; sleep 2
done
call GET /health

step "static assets"
call GET /app/ | grep -q '<div id="root">' || fail "dashboard index has no root element"
call GET /sdk/index.js >/dev/null

step "write APIs reject a missing token"
code=$(curl -s -o /dev/null -w "%{http_code}" -X POST "$URL/detect/run?course_id=SMOKE")
[ "$code" = 401 ] || [ "$code" = 403 ] || fail "expected 401/403 without a token, got $code"

step "platform session token (the Moodle plugin's path)"
resp=$(call POST /platform/session-token -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"platform":"https://lms.example.edu","user_id":"42","course_id":"SMOKE"}')
LEARNER=$(echo "$resp" | sed -n 's/.*"learner_id":"\([^"]*\)".*/\1/p')
[ -n "$LEARNER" ] || fail "no learner id in: $resp"
echo "pseudonym: $LEARNER"

step "xAPI ingest, in the exact shape the Moodle plugin sends (statements::attempt)"
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
cat > "$TMP.json" <<EOF
[{"actor":{"objectType":"Agent","account":{"homePage":"https://lms.example.edu","name":"https://lms.example.edu|42"}},
  "verb":{"id":"http://adlnet.gov/expapi/verbs/answered","display":{"en-US":"answered"}},
  "object":{"objectType":"Activity","id":"https://lms.example.edu/question/7"},
  "result":{"success":false,"extensions":{"https://grasp.dev/xapi/ext/hints":0},"duration":"PT41.50S"},
  "context":{"extensions":{"https://grasp.dev/xapi/ext/course":"SMOKE","https://grasp.dev/xapi/ext/skill":"fractions",
             "https://grasp.dev/xapi/ext/supervised":false}},
  "timestamp":"$NOW"}]
EOF
resp=$(call POST "/xapi/statements?pseudonymized=false" -H "$AUTH" -H 'Content-Type: application/json' \
  --data @"$TMP.json")
echo "$resp"
echo "$resp" | grep -q '"stored":1' || fail "statement not stored: $resp"

step "detect and dashboard"
call POST "/detect/run?course_id=SMOKE" -H "$AUTH" >/dev/null
call GET "/dashboard/summary?course_id=SMOKE" -H "$AUTH" | grep -q 'learners' || fail "dashboard summary"

step "the plugin's event and the session token resolve to one pseudonymous learner"
learners=$(call GET "/dashboard/learners?course_id=SMOKE" -H "$AUTH")
echo "$learners" | grep -q "$LEARNER" || fail "stored learner is not the session-token pseudonym: $learners"
if echo "$learners" | grep -q 'lms.example.edu|42'; then fail "raw Moodle id reached storage"; fi

step "retention job"
call POST /admin/retention/run -H "$AUTH" | grep -q 'raw_events_deleted' || fail "retention"

printf '\nsmoke test passed\n'
