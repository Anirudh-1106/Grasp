<?php
// This file is part of the Grasp Moodle integration.

/**
 * Hook registrations (Moodle 4.4+).
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

$callbacks = [
    [
        'hook' => \core\hook\output\before_footer_html_generation::class,
        'callback' => [\local_grasp\hook_callbacks::class, 'before_footer_html_generation'],
    ],
];
