<?php
// This file is part of the Grasp Moodle integration.

/**
 * Event observers.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

$observers = [
    [
        'eventname' => '\mod_quiz\event\attempt_submitted',
        'callback' => '\local_grasp\observer::quiz_attempt_submitted',
        'internal' => false,
    ],
    [
        'eventname' => '\core\event\user_graded',
        'callback' => '\local_grasp\observer::user_graded',
        'internal' => false,
    ],
];
