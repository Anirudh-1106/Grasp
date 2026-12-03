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
 * Ad-hoc task: post prepared statements.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp\task;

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
