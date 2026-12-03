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
 * Privacy API: this plugin stores nothing in Moodle and sends activity to the Grasp server.
 * Export and erasure for that copy are served by Grasp's /privacy endpoints.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp\privacy;

use core_privacy\local\metadata\collection;

/**
 * Metadata provider.
 */
class provider implements \core_privacy\local\metadata\provider {

    /**
     * Describe what leaves Moodle.
     *
     * @param collection $collection
     * @return collection
     */
    public static function get_metadata(collection $collection): collection {
        $fields = [
            'userid' => 'privacy:metadata:grasp:userid',
            'courseid' => 'privacy:metadata:grasp:courseid',
            'activity' => 'privacy:metadata:grasp:activity',
            'timestamp' => 'privacy:metadata:grasp:timestamp',
        ];
        $collection->add_external_location_link('grasp', $fields, 'privacy:metadata:grasp');
        return $collection;
    }
}
