<?php
// This file is part of the Grasp Moodle integration.

/**
 * Privacy API: this plugin stores nothing in Moodle and sends activity to the Grasp server.
 * Export and erasure for that copy are served by Grasp's /privacy endpoints.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp\privacy;

use core_privacy\local\metadata\collection;

defined('MOODLE_INTERNAL') || die();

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
        $collection->add_external_location_link('grasp', [
            'userid' => 'privacy:metadata:grasp:userid',
            'courseid' => 'privacy:metadata:grasp:courseid',
            'activity' => 'privacy:metadata:grasp:activity',
            'timestamp' => 'privacy:metadata:grasp:timestamp',
        ], 'privacy:metadata:grasp');
        return $collection;
    }
}
