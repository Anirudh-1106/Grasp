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
 * English strings.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

$string['pluginname'] = 'Grasp learning telemetry';
$string['settings_intro'] = 'Grasp reads in-platform learning activity (quiz answers, hints, video and page activity, deadlines) to tell mentors which learners are stuck, falling behind, or need a learning check. It never reads the webcam, microphone, other tabs or the operating system, and it never stores answer text. Learners are identified to Grasp by a keyed pseudonym.';
$string['endpoint'] = 'Grasp server URL';
$string['endpoint_desc'] = 'Base URL of the Grasp API, for example https://grasp.college.edu. Add this site to the server\'s GRASP_CORS_ORIGINS.';
$string['apitoken'] = 'Platform API token';
$string['apitoken_desc'] = 'The value of GRASP_API_TOKEN on the Grasp server. Used only by this server, never sent to browsers.';
$string['courses'] = 'Enabled course ids';
$string['courses_desc'] = 'Comma-separated course ids taking part. Leave empty for none: Grasp is opt-in per course.';
$string['injectsdk'] = 'Capture page activity';
$string['injectsdk_desc'] = 'Load the Grasp SDK on course pages to report session, visibility, video and writing-process summaries.';
$string['forwardevents'] = 'Forward quiz and grade events';
$string['forwardevents_desc'] = 'Send per-question quiz results and graded assessments to Grasp as xAPI statements.';
$string['deadlines'] = 'Report missed deadlines';
$string['deadlines_desc'] = 'Each night, report assignments that passed their due date without a submission.';
$string['task_deadlines'] = 'Report missed assignment deadlines to Grasp';
$string['privacy:metadata:grasp'] = 'Learning activity is sent to the institution\'s Grasp server to detect learners who need support. The user is identified only by a keyed pseudonym.';
$string['privacy:metadata:grasp:userid'] = 'Your Moodle user id, replaced by a keyed pseudonym on the Grasp server before storage.';
$string['privacy:metadata:grasp:courseid'] = 'The course the activity belongs to.';
$string['privacy:metadata:grasp:activity'] = 'Question correctness, time taken, hints used, grades, page visibility, video actions and writing-process summaries (no text).';
$string['privacy:metadata:grasp:timestamp'] = 'When the activity happened.';
$string['notice'] = 'This course uses Grasp to help mentors spot when you are stuck. It reads your activity in this course only, never your camera, microphone or other tabs. <a href="{$a}" target="_blank" rel="noopener">What is collected and your choices</a>.';
