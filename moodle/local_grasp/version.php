<?php
// This file is part of the Grasp Moodle integration.

/**
 * Grasp: learning-state telemetry for Moodle.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

$plugin->component = 'local_grasp';
$plugin->version   = 2026120300;
$plugin->requires  = 2022112800;   // Moodle 4.1 LTS.
$plugin->supported = [401, 405];
$plugin->maturity  = MATURITY_BETA;
$plugin->release   = '0.1.0';
