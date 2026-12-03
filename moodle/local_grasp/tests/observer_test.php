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

namespace local_grasp;

/**
 * Observers queue work only for enabled courses, and the deadline scan reports the right learners.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 * @covers     \local_grasp\observer
 * @covers     \local_grasp\task\report_deadlines
 */
final class observer_test extends \advanced_testcase {

    /**
     * Configure the plugin.
     */
    protected function setUp(): void {
        parent::setUp();
        $this->resetAfterTest();
        set_config('endpoint', 'https://grasp.invalid', 'local_grasp');
        set_config('apitoken', 'platform-token', 'local_grasp');
        set_config('forwardevents', 1, 'local_grasp');
        set_config('deadlines', 1, 'local_grasp');
    }

    /**
     * Queued Grasp quiz tasks.
     *
     * @return array
     */
    private function quiz_tasks(): array {
        return \core\task\manager::get_adhoc_tasks('\\local_grasp\\task\\send_quiz_attempt');
    }

    /**
     * Submitting a quiz attempt queues a task in an enabled course and nothing elsewhere.
     */
    public function test_quiz_submission_queues_task_only_when_enabled(): void {
        $gen = $this->getDataGenerator();
        $course = $gen->create_course();
        $user = $gen->create_user();
        $quiz = $gen->create_module('quiz', ['course' => $course->id]);
        $event = \mod_quiz\event\attempt_submitted::create([
            'objectid' => 99,
            'relateduserid' => $user->id,
            'courseid' => $course->id,
            'context' => \context_module::instance($quiz->cmid),
            'other' => ['submitterid' => $user->id, 'quizid' => $quiz->id],
        ]);

        set_config('courses', '', 'local_grasp');
        observer::quiz_attempt_submitted($event);
        $this->assertCount(0, $this->quiz_tasks());

        set_config('courses', (string) $course->id, 'local_grasp');
        observer::quiz_attempt_submitted($event);
        $tasks = $this->quiz_tasks();
        $this->assertCount(1, $tasks);
        $data = reset($tasks)->get_custom_data();
        $this->assertEquals(99, $data->attemptid);
        $this->assertEquals($course->id, $data->courseid);

        set_config('forwardevents', 0, 'local_grasp');
        observer::quiz_attempt_submitted($event);
        $this->assertCount(1, $this->quiz_tasks());
    }

    /**
     * Of four enrolled learners on an overdue assignment, only the one who neither submitted nor
     * has an extension or override is reported.
     */
    public function test_deadline_scan(): void {
        global $DB;
        $gen = $this->getDataGenerator();
        $course = $gen->create_course();
        $now = time();
        $assign = $gen->create_module('assign', ['course' => $course->id, 'duedate' => $now - HOURSECS]);
        $learners = [];
        for ($i = 0; $i < 4; $i++) {
            $u = $gen->create_user();
            $gen->enrol_user($u->id, $course->id, 'student');
            $learners[] = $u;
        }
        [$submitted, $extended, $overridden, $missed] = $learners;
        $teacher = $gen->create_user();
        $gen->enrol_user($teacher->id, $course->id, 'editingteacher');

        $submission = (object) [
            'assignment' => $assign->id, 'userid' => $submitted->id, 'status' => 'submitted', 'latest' => 1,
            'attemptnumber' => 0, 'timecreated' => $now - DAYSECS, 'timemodified' => $now - DAYSECS, 'groupid' => 0,
        ];
        $DB->insert_record('assign_submission', $submission);
        $flags = (object) [
            'assignment' => $assign->id, 'userid' => $extended->id, 'extensionduedate' => $now + DAYSECS,
            'locked' => 0, 'mailed' => 0, 'workflowstate' => '', 'allocatedmarker' => 0,
        ];
        $DB->insert_record('assign_user_flags', $flags);
        $override = (object) [
            'assignid' => $assign->id, 'userid' => $overridden->id, 'duedate' => $now + DAYSECS,
        ];
        $DB->insert_record('assign_overrides', $override);

        set_config('courses', '', 'local_grasp');
        $this->assertSame([], task\report_deadlines::collect($now - DAYSECS, $now));

        set_config('courses', (string) $course->id, 'local_grasp');
        $out = task\report_deadlines::collect($now - DAYSECS, $now);
        $this->assertCount(1, $out);
        $this->assertStringEndsWith('|' . $missed->id, $out[0]['actor']['account']['name']);
        $this->assertSame(statements::GRASP . 'missed-deadline', $out[0]['verb']['id']);

        // Already reported in an earlier run: not reported again.
        $this->assertSame([], task\report_deadlines::collect($now, $now + HOURSECS));
    }

    /**
     * The scheduled task sends and records its watermark.
     */
    public function test_deadline_task_records_last_run(): void {
        $gen = $this->getDataGenerator();
        $course = $gen->create_course();
        $assign = $gen->create_module('assign', ['course' => $course->id, 'duedate' => time() - HOURSECS]);
        $u = $gen->create_user();
        $gen->enrol_user($u->id, $course->id, 'student');
        set_config('courses', (string) $course->id, 'local_grasp');
        set_config('deadlines_lastrun', time() - DAYSECS, 'local_grasp');
        \curl::mock_response('{"stored":1,"rejected":[]}');

        (new task\report_deadlines())->execute();
        $this->assertGreaterThanOrEqual(time() - 5, (int) get_config('local_grasp', 'deadlines_lastrun'));
        $this->assertNotEmpty($assign->id);
    }
}
