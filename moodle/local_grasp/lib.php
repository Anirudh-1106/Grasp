<?php
// This file is part of the Grasp Moodle integration.

/**
 * Legacy callbacks (Moodle 4.1 - 4.3). Moodle 4.4+ uses db/hooks.php instead.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

/**
 * Inject the SDK before the footer.
 *
 * @return string
 */
function local_grasp_before_footer() {
    return \local_grasp\page::footer_html();
}
