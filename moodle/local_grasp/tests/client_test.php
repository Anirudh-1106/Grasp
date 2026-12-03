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
 * Client: course switch, sending, failure handling and the session-token cache.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 * @covers     \local_grasp\client
 * @covers     \local_grasp\task\send_statements
 */
final class client_test extends \advanced_testcase {

    /**
     * Point the plugin at a host that never resolves, so only mocked responses succeed.
     */
    protected function setUp(): void {
        parent::setUp();
        $this->resetAfterTest();
        set_config('endpoint', 'https://grasp.invalid/', 'local_grasp');
        set_config('apitoken', 'platform-token', 'local_grasp');
    }

    /**
     * Grasp is opt-in per course.
     */
    public function test_course_enabled(): void {
        set_config('courses', '3, 5', 'local_grasp');
        $this->assertTrue(client::course_enabled(3));
        $this->assertTrue(client::course_enabled(5));
        $this->assertFalse(client::course_enabled(4));
        set_config('courses', '', 'local_grasp');
        $this->assertFalse(client::course_enabled(3));
    }

    /**
     * Configured only with both an endpoint and a token; the trailing slash is dropped.
     */
    public function test_configured(): void {
        $client = new client();
        $this->assertTrue($client->configured());
        $this->assertSame('https://grasp.invalid', $client->endpoint());
        set_config('apitoken', '', 'local_grasp');
        $this->assertFalse((new client())->configured());
    }

    /**
     * Statements go out in chunks of 200: 450 statements need three accepted posts.
     */
    public function test_send_statements_in_chunks(): void {
        foreach (range(1, 3) as $unused) {
            \curl::mock_response('{"stored":200,"rejected":[]}');
        }
        $one = statements::deadline_missed(1, 1, 'a', time());
        $this->assertTrue((new client())->send_statements(array_fill(0, 450, $one)));
        $this->assertTrue((new client())->send_statements([]));
    }

    /**
     * An unreachable server is reported as failure, and the task throws so Moodle retries it.
     */
    public function test_unreachable_server_makes_task_retry(): void {
        $this->assertFalse((new client())->send_statements([statements::deadline_missed(1, 1, 'a', time())]));
        $this->assertDebuggingCalled();

        $task = new task\send_statements();
        $task->set_custom_data(['statements' => [statements::deadline_missed(1, 1, 'a', time())]]);
        $this->expectException(\moodle_exception::class);
        try {
            $task->execute();
        } finally {
            $this->resetDebugging();
        }
    }

    /**
     * The task sends its statements when the server answers.
     */
    public function test_task_sends(): void {
        \curl::mock_response('{"stored":1,"rejected":[]}');
        $task = new task\send_statements();
        $task->set_custom_data(['statements' => [statements::deadline_missed(1, 1, 'a', time())]]);
        $task->execute();
        $this->assertDebuggingNotCalled();
    }

    /**
     * The session token is fetched once and then served from the user's session.
     */
    public function test_session_token_is_cached(): void {
        global $SESSION;
        unset($SESSION->local_grasp_tokens);
        \curl::mock_response('{"learner_id":"p_abc","course_id":"7","token":"t1","expires_in":14400}');
        $client = new client();
        $first = $client->session_token(42, 7);
        $this->assertSame('p_abc', $first['learner_id']);
        $this->assertSame('t1', $first['token']);
        // No mocked response is left: a second request would fail and return null.
        $this->assertSame($first, $client->session_token(42, 7));
    }

    /**
     * A failed token fetch returns null, so the page renders without the SDK.
     */
    public function test_session_token_failure(): void {
        global $SESSION;
        unset($SESSION->local_grasp_tokens);
        $this->assertNull((new client())->session_token(42, 8));
        $this->assertDebuggingCalled();
    }
}
