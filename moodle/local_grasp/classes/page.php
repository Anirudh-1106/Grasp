<?php
// This file is part of the Grasp Moodle integration.
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with this program.  If not, see <http://www.gnu.org/licenses/>.

/**
 * Puts the SDK on course pages for learners in enabled courses.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp;

/**
 * Builds the footer snippet: a short notice plus a module script that loads the SDK from the
 * Grasp server. The browser receives only the pseudonymous learner id and a short-lived session
 * token scoped to this learner and course; the platform token never leaves this server.
 */
class page {

    /**
     * Footer HTML, or '' when nothing should be injected.
     *
     * @return string
     */
    public static function footer_html(): string {
        global $PAGE, $USER;
        if (!get_config('local_grasp', 'injectsdk') || during_initial_install() || !isloggedin() || isguestuser()) {
            return '';
        }
        $course = $PAGE->course;
        if (!$course || $course->id == SITEID || !client::course_enabled((int) $course->id)) {
            return '';
        }
        $context = \context_course::instance($course->id);
        // Learners only: staff browsing a course are not tracked.
        if (!is_enrolled($context, $USER, '', true) || has_capability('moodle/course:update', $context)) {
            return '';
        }
        $client = new client();
        if (!$client->configured()) {
            return '';
        }
        $session = $client->session_token((int) $USER->id, (int) $course->id);
        if (!$session) {
            return '';
        }
        $settings = [
            'endpoint' => $client->endpoint() . '/xapi/statements',
            'courseId' => (string) $course->id,
            'learnerId' => $session['learner_id'],
            'token' => $session['token'],
            'homePage' => statements::platform(),
        ];
        $config = json_encode($settings, JSON_UNESCAPED_SLASHES | JSON_HEX_TAG | JSON_HEX_AMP);
        $sdk = json_encode($client->endpoint() . '/sdk/index.js', JSON_UNESCAPED_SLASHES | JSON_HEX_TAG);
        $notice = get_string('notice', 'local_grasp', s($client->endpoint() . '/privacy/notice'));
        return <<<HTML
<div class="local-grasp-notice small text-muted mt-2">{$notice}</div>
<script type="module">
import({$sdk}).then(({ init }) => {
  const tracker = init({$config});
  document.querySelectorAll("video").forEach((v, i) => tracker.observeVideo(v, location.pathname + "#video" + i));
}).catch(() => {});
</script>
HTML;
    }
}
