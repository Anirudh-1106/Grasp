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
 * Scheduled task: report assignment deadlines that passed without a submission.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp\task;

use local_grasp\client;
use local_grasp\statements;

/**
 * Looks at assignments due since the last run, in enabled courses, and reports each enrolled
 * learner with no submitted work. Extensions and user overrides are respected.
 */
class report_deadlines extends \core\task\scheduled_task {

    /**
     * Name.
     *
     * @return string
     */
    public function get_name() {
        return get_string('task_deadlines', 'local_grasp');
    }

    /**
     * Run.
     */
    public function execute() {
        $client = new client();
        if (!get_config('local_grasp', 'deadlines') || !$client->configured()) {
            return;
        }
        $now = time();
        $since = (int) (get_config('local_grasp', 'deadlines_lastrun') ?: $now - DAYSECS);
        $out = self::collect($since, $now);
        if ($out && !$client->send_statements($out)) {
            throw new \moodle_exception('Grasp server unreachable; will retry');
        }
        set_config('deadlines_lastrun', $now, 'local_grasp');
    }

    /**
     * Missed-deadline statements for assignments in enabled courses due in (since, now].
     *
     * @param int $since
     * @param int $now
     * @return array
     */
    public static function collect(int $since, int $now): array {
        global $DB;
        $courses = array_filter(array_map('intval', explode(',', (string) get_config('local_grasp', 'courses'))));
        if (!$courses) {
            return [];
        }
        [$insql, $params] = $DB->get_in_or_equal($courses, SQL_PARAMS_NAMED);
        $params += ['since' => $since, 'now' => $now];
        $assigns = $DB->get_records_select(
            'assign',
            "course $insql AND duedate > :since AND duedate <= :now",
            $params,
            '',
            'id, course, duedate'
        );
        $out = [];
        foreach ($assigns as $a) {
            $cm = get_coursemodule_from_instance('assign', $a->id, $a->course);
            if (!$cm) {
                continue;
            }
            $context = \context_module::instance($cm->id);
            $learners = get_enrolled_users($context, 'mod/assign:submit', 0, 'u.id', null, 0, 0, true);
            if (!$learners) {
                continue;
            }
            [$usql, $uparams] = $DB->get_in_or_equal(array_keys($learners), SQL_PARAMS_NAMED);
            $submitted = $DB->get_fieldset_select(
                'assign_submission',
                'userid',
                "assignment = :aid AND latest = 1 AND status = 'submitted' AND userid $usql",
                ['aid' => $a->id] + $uparams
            );
            $extended = $DB->get_records_select_menu(
                'assign_user_flags',
                "assignment = :aid AND extensionduedate > :now",
                ['aid' => $a->id, 'now' => $now],
                '',
                'userid, extensionduedate'
            );
            $overridden = $DB->get_records_select_menu(
                'assign_overrides',
                "assignid = :aid AND userid IS NOT NULL AND duedate > :now",
                ['aid' => $a->id, 'now' => $now],
                '',
                'userid, duedate'
            );
            $url = (new \moodle_url('/mod/assign/view.php', ['id' => $cm->id])) . '';
            foreach (array_keys($learners) as $uid) {
                if (in_array($uid, $submitted) || isset($extended[$uid]) || isset($overridden[$uid])) {
                    continue;
                }
                $out[] = statements::deadline_missed((int) $uid, (int) $a->course, $url, (int) $a->duedate);
            }
        }
        return $out;
    }
}
