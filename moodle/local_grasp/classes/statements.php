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
 * xAPI statement builders matching the Grasp server's mapping (grasp/events/xapi.py).
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp;

/**
 * Builds statements. The actor name is "<platform>|<userid>"; the server replaces it with the
 * same keyed pseudonym an LTI launch from this site produces.
 */
class statements {

    /** ADL verbs. */
    const ADL = 'http://adlnet.gov/expapi/verbs/';
    /** Grasp verbs. */
    const GRASP = 'https://grasp.dev/xapi/verbs/';
    /** Grasp extensions. */
    const EXT = 'https://grasp.dev/xapi/ext/';

    /**
     * The LTI issuer Moodle uses for this site.
     *
     * @return string
     */
    public static function platform(): string {
        global $CFG;
        return $CFG->wwwroot;
    }

    /**
     * Base statement.
     *
     * @param int $userid
     * @param int $courseid
     * @param string $verb Full verb IRI.
     * @param string $objectid
     * @param int $time Unix time.
     * @return array
     */
    public static function base(int $userid, int $courseid, string $verb, string $objectid, int $time): array {
        return [
            'actor' => ['objectType' => 'Agent', 'account' => [
                'homePage' => self::platform(),
                'name' => self::platform() . '|' . $userid,
            ]],
            'verb' => ['id' => $verb, 'display' => ['en-US' => substr(strrchr($verb, '/'), 1)]],
            'object' => ['objectType' => 'Activity', 'id' => $objectid],
            'context' => ['extensions' => [self::EXT . 'course' => (string) $courseid]],
            'timestamp' => gmdate('Y-m-d\TH:i:s\Z', $time),
        ];
    }

    /**
     * One answered question.
     *
     * @param int $userid
     * @param int $courseid
     * @param string $itemid
     * @param string $skillid
     * @param bool $correct
     * @param float|null $seconds
     * @param int $hints
     * @param int $time
     * @param bool $supervised Whether the quiz is proctored/in-class (Moodle: has a password or IP limit).
     * @return array
     */
    public static function attempt(
        int $userid,
        int $courseid,
        string $itemid,
        string $skillid,
        bool $correct,
        ?float $seconds,
        int $hints,
        int $time,
        bool $supervised
    ): array {
        $s = self::base($userid, $courseid, self::ADL . 'answered', $itemid, $time);
        $s['result'] = ['success' => $correct, 'extensions' => [self::EXT . 'hints' => $hints]];
        if ($seconds !== null) {
            $s['result']['duration'] = sprintf('PT%.2fS', max(0.0, $seconds));
        }
        $s['context']['extensions'][self::EXT . 'skill'] = $skillid;
        $s['context']['extensions'][self::EXT . 'supervised'] = $supervised;
        return $s;
    }

    /**
     * A graded assessment.
     *
     * @param int $userid
     * @param int $courseid
     * @param string $itemid
     * @param float $scaled Grade in [0, 1].
     * @param int $time
     * @return array
     */
    public static function assessment(int $userid, int $courseid, string $itemid, float $scaled, int $time): array {
        $s = self::base($userid, $courseid, self::ADL . 'scored', $itemid, $time);
        $s['result'] = ['score' => ['scaled' => round(max(0.0, min(1.0, $scaled)), 4)]];
        return $s;
    }

    /**
     * A deadline that passed without a submission.
     *
     * @param int $userid
     * @param int $courseid
     * @param string $itemid
     * @param int $time The due date.
     * @return array
     */
    public static function deadline_missed(int $userid, int $courseid, string $itemid, int $time): array {
        return self::base($userid, $courseid, self::GRASP . 'missed-deadline', $itemid, $time);
    }
}
