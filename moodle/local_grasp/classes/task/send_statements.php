<?php
// This file is part of the Grasp Moodle integration.

/**
 * Ad-hoc task: post prepared statements.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp\task;

defined('MOODLE_INTERNAL') || die();

/**
 * Sends statements; throwing makes Moodle retry the task with backoff.
 */
class send_statements extends \core\task\adhoc_task {

    /**
     * Run.
     */
    public function execute() {
        $data = $this->get_custom_data();
        $statements = json_decode(json_encode($data->statements), true);
        if (!(new \local_grasp\client())->send_statements($statements)) {
            throw new \moodle_exception('Grasp server unreachable; will retry');
        }
    }
}
