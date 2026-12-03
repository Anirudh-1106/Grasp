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
 * Event observers. They only queue an ad-hoc task, so a slow or unreachable Grasp server never
 * delays the learner's page.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp;

/**
 * Observers.
 */
class observer {

    /**
     * Whether forwarding is on for this course.
     *
     * @param int $courseid
     * @return bool
     */
    private static function active(int $courseid): bool {
        return get_config('local_grasp', 'forwardevents') && client::course_enabled($courseid)
            && (new client())->configured();
    }

    /**
     * Quiz attempt submitted: queue per-question statements.
     *
     * @param \mod_quiz\event\attempt_submitted $event
     */
    public static function quiz_attempt_submitted(\mod_quiz\event\attempt_submitted $event): void {
        if (!self::active((int) $event->courseid)) {
            return;
        }
        $task = new task\send_quiz_attempt();
        $task->set_custom_data(['attemptid' => (int) $event->objectid, 'courseid' => (int) $event->courseid]);
        $task->set_component('local_grasp');
        \core\task\manager::queue_adhoc_task($task);
    }

    /**
     * A grade was set for a learner: queue an assessment statement.
     *
     * @param \core\event\user_graded $event
     */
    public static function user_graded(\core\event\user_graded $event): void {
        if (!self::active((int) $event->courseid)) {
            return;
        }
        $grade = $event->get_grade();
        $item = $grade->load_grade_item();
        if ($grade->finalgrade === null || $item->itemtype !== 'mod' || $item->grademax <= $item->grademin) {
            return;
        }
        $scaled = ($grade->finalgrade - $item->grademin) / ($item->grademax - $item->grademin);
        $task = new task\send_statements();
        $statement = statements::assessment(
            (int) $event->relateduserid,
            (int) $event->courseid,
            new \moodle_url('/mod/' . $item->itemmodule . '/view.php', ['id' => self::cmid($item)]) . '',
            (float) $scaled,
            (int) $event->timecreated
        );
        $task->set_custom_data(['statements' => [$statement]]);
        $task->set_component('local_grasp');
        \core\task\manager::queue_adhoc_task($task);
    }

    /**
     * Course module id for a grade item.
     *
     * @param \grade_item $item
     * @return int
     */
    private static function cmid(\grade_item $item): int {
        $cm = get_coursemodule_from_instance($item->itemmodule, $item->iteminstance, $item->courseid);
        return $cm ? (int) $cm->id : 0;
    }
}
