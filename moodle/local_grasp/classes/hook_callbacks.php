<?php
// This file is part of the Grasp Moodle integration.

/**
 * Hook callbacks for Moodle 4.4+.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp;

defined('MOODLE_INTERNAL') || die();

/**
 * Hook callbacks.
 */
class hook_callbacks {

    /**
     * Inject the SDK before the footer.
     *
     * @param \core\hook\output\before_footer_html_generation $hook
     */
    public static function before_footer_html_generation(\core\hook\output\before_footer_html_generation $hook): void {
        $hook->add_html(page::footer_html());
    }
}
