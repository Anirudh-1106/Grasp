<?php
// This file is part of the Grasp Moodle integration.

/**
 * Scheduled tasks.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

$tasks = [
    [
        'classname' => '\local_grasp\task\report_deadlines',
        'blocking' => 0,
        'minute' => '15',
        'hour' => '1',
        'day' => '*',
        'month' => '*',
        'dayofweek' => '*',
    ],
];
