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

namespace local_grasp;

/**
 * Statement shapes must match what the Grasp server maps (grasp/events/xapi.py).
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 * @covers     \local_grasp\statements
 */
final class statements_test extends \advanced_testcase {

    /** 2026-01-01T00:00:00Z. */
    const T = 1767225600;

    /**
     * Answered question: actor, verb, result, skill and timestamp.
     */
    public function test_attempt(): void {
        global $CFG;
        $s = statements::attempt(42, 7, 'https://lms/q/1', 'tag:fractions', true, 41.5, 1, self::T, false);
        $this->assertSame($CFG->wwwroot . '|42', $s['actor']['account']['name']);
        $this->assertSame($CFG->wwwroot, $s['actor']['account']['homePage']);
        $this->assertSame(statements::ADL . 'answered', $s['verb']['id']);
        $this->assertSame('answered', $s['verb']['display']['en-US']);
        $this->assertTrue($s['result']['success']);
        $this->assertSame('PT41.50S', $s['result']['duration']);
        $this->assertSame(1, $s['result']['extensions'][statements::EXT . 'hints']);
        $this->assertSame('7', $s['context']['extensions'][statements::EXT . 'course']);
        $this->assertSame('tag:fractions', $s['context']['extensions'][statements::EXT . 'skill']);
        $this->assertFalse($s['context']['extensions'][statements::EXT . 'supervised']);
        $this->assertSame('2026-01-01T00:00:00Z', $s['timestamp']);
    }

    /**
     * Unknown time on question: no duration rather than a made-up one.
     */
    public function test_attempt_without_duration(): void {
        $s = statements::attempt(1, 1, 'q', 'qcat:3', false, null, 0, self::T, true);
        $this->assertArrayNotHasKey('duration', $s['result']);
        $this->assertFalse($s['result']['success']);
        $this->assertTrue($s['context']['extensions'][statements::EXT . 'supervised']);
    }

    /**
     * Grades are clamped to [0, 1].
     */
    public function test_assessment_clamps(): void {
        $this->assertSame(1.0, statements::assessment(1, 1, 'a', 1.7, self::T)['result']['score']['scaled']);
        $this->assertSame(0.0, statements::assessment(1, 1, 'a', -0.2, self::T)['result']['score']['scaled']);
        $this->assertSame(0.6667, statements::assessment(1, 1, 'a', 2 / 3, self::T)['result']['score']['scaled']);
    }

    /**
     * Missed deadline uses the Grasp verb and the due date as its time.
     */
    public function test_deadline_missed(): void {
        $s = statements::deadline_missed(5, 9, 'https://lms/mod/assign/view.php?id=3', self::T);
        $this->assertSame(statements::GRASP . 'missed-deadline', $s['verb']['id']);
        $this->assertSame('2026-01-01T00:00:00Z', $s['timestamp']);
        $this->assertArrayNotHasKey('result', $s);
    }
}
