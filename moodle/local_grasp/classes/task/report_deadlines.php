<?php
// This file is part of the Grasp Moodle integration.

/**
 * Scheduled task: report assignment deadlines that passed without a submission.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp\task;

use local_grasp\client;
use local_grasp\statements;

defined('MOODLE_INTERNAL') || die();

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
        global $DB;
        $client = new client();
        if (!get_config('local_grasp', 'deadlines') || !$client->configured()) {
            return;
        }
        $now = time();
        $since = (int) (get_config('local_grasp', 'deadlines_lastrun') ?: $now - DAYSECS);
        $courses = array_filter(array_map('intval', explode(',', (string) get_config('local_grasp', 'courses'))));
        if (!$courses) {
            set_config('deadlines_lastrun', $now, 'local_grasp');
            return;
        }
        [$insql, $params] = $DB->get_in_or_equal($courses, SQL_PARAMS_NAMED);
        $params += ['since' => $since, 'now' => $now];
        $assigns = $DB->get_records_select('assign', "course $insql AND duedate > :since AND duedate <= :now",
            $params, '', 'id, course, duedate');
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
            $submitted = $DB->get_fieldset_select('assign_submission', 'userid',
                "assignment = :aid AND latest = 1 AND status = 'submitted' AND userid $usql",
                ['aid' => $a->id] + $uparams);
            $extended = $DB->get_records_select_menu('assign_user_flags', "assignment = :aid AND extensionduedate > :now",
                ['aid' => $a->id, 'now' => $now], '', 'userid, extensionduedate');
            $overridden = $DB->get_records_select_menu('assign_overrides',
                "assignid = :aid AND userid IS NOT NULL AND duedate > :now",
                ['aid' => $a->id, 'now' => $now], '', 'userid, duedate');
            $url = (new \moodle_url('/mod/assign/view.php', ['id' => $cm->id])) . '';
            foreach (array_keys($learners) as $uid) {
                if (in_array($uid, $submitted) || isset($extended[$uid]) || isset($overridden[$uid])) {
                    continue;
                }
                $out[] = statements::deadline_missed((int) $uid, (int) $a->course, $url, (int) $a->duedate);
            }
        }
        if ($out && !$client->send_statements($out)) {
            throw new \moodle_exception('Grasp server unreachable; will retry');
        }
        set_config('deadlines_lastrun', $now, 'local_grasp');
    }
}
