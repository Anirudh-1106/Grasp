<?php
// This file is part of the Grasp Moodle integration.

/**
 * Admin settings.
 *
 * @package    local_grasp
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

defined('MOODLE_INTERNAL') || die();

if ($hassiteconfig) {
    $settings = new admin_settingpage('local_grasp', get_string('pluginname', 'local_grasp'));
    $ADMIN->add('localplugins', $settings);

    $settings->add(new admin_setting_heading('local_grasp/intro', '',
        get_string('settings_intro', 'local_grasp')));

    $settings->add(new admin_setting_configtext('local_grasp/endpoint',
        get_string('endpoint', 'local_grasp'), get_string('endpoint_desc', 'local_grasp'),
        '', PARAM_URL));

    $settings->add(new admin_setting_configpasswordunmask('local_grasp/apitoken',
        get_string('apitoken', 'local_grasp'), get_string('apitoken_desc', 'local_grasp'), ''));

    $settings->add(new admin_setting_configtext('local_grasp/courses',
        get_string('courses', 'local_grasp'), get_string('courses_desc', 'local_grasp'),
        '', PARAM_SEQUENCE));

    $settings->add(new admin_setting_configcheckbox('local_grasp/injectsdk',
        get_string('injectsdk', 'local_grasp'), get_string('injectsdk_desc', 'local_grasp'), 1));

    $settings->add(new admin_setting_configcheckbox('local_grasp/forwardevents',
        get_string('forwardevents', 'local_grasp'), get_string('forwardevents_desc', 'local_grasp'), 1));

    $settings->add(new admin_setting_configcheckbox('local_grasp/deadlines',
        get_string('deadlines', 'local_grasp'), get_string('deadlines_desc', 'local_grasp'), 1));
}
