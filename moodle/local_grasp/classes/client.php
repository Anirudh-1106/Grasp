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
 * HTTP client for the Grasp API.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp;

defined('MOODLE_INTERNAL') || die();

require_once($GLOBALS['CFG']->libdir . '/filelib.php');

/**
 * Talks to the Grasp server with the platform token. Only ever called server-side.
 */
class client {

    /** @var string */
    private $endpoint;
    /** @var string */
    private $token;

    /**
     * Constructor.
     */
    public function __construct() {
        $this->endpoint = rtrim((string) get_config('local_grasp', 'endpoint'), '/');
        $this->token = (string) get_config('local_grasp', 'apitoken');
    }

    /**
     * Whether the plugin has been configured.
     *
     * @return bool
     */
    public function configured(): bool {
        return $this->endpoint !== '' && $this->token !== '';
    }

    /**
     * Public base URL of the Grasp server.
     *
     * @return string
     */
    public function endpoint(): string {
        return $this->endpoint;
    }

    /**
     * Whether Grasp is switched on for a course.
     *
     * @param int $courseid
     * @return bool
     */
    public static function course_enabled(int $courseid): bool {
        $ids = array_filter(array_map('trim', explode(',', (string) get_config('local_grasp', 'courses'))));
        return in_array((string) $courseid, $ids, true);
    }

    /**
     * POST JSON and decode the response.
     *
     * @param string $path
     * @param mixed $body
     * @param array $query
     * @param int $timeout Seconds.
     * @return array|null Decoded body, or null on failure.
     */
    public function post(string $path, $body, array $query = [], int $timeout = 10): ?array {
        $url = $this->endpoint . $path . ($query ? '?' . http_build_query($query) : '');
        $curl = new \curl(['ignoresecurity' => false]);
        $curl->setHeader([
            'Content-Type: application/json',
            'Authorization: Bearer ' . $this->token,
        ]);
        $raw = $curl->post($url, json_encode($body), ['CURLOPT_TIMEOUT' => $timeout, 'CURLOPT_CONNECTTIMEOUT' => min(5, $timeout)]);
        $info = $curl->get_info();
        $code = (int) ($info['http_code'] ?? 0);
        if ($curl->get_errno() || $code < 200 || $code >= 300) {
            debugging("local_grasp: POST {$path} failed ({$code})", DEBUG_DEVELOPER);
            return null;
        }
        $data = json_decode($raw, true);
        return is_array($data) ? $data : [];
    }

    /**
     * Send statements. Moodle user ids go out as-is; the server pseudonymises them before storage.
     *
     * @param array $statements
     * @return bool
     */
    public function send_statements(array $statements): bool {
        if (!$statements) {
            return true;
        }
        $ok = true;
        foreach (array_chunk($statements, 200) as $chunk) {
            $ok = $this->post('/xapi/statements', $chunk, ['pseudonymized' => 'false']) !== null && $ok;
        }
        return $ok;
    }

    /**
     * Session token for the in-page SDK, cached in the user's session until shortly before expiry.
     *
     * @param int $userid
     * @param int $courseid
     * @return array|null ['learner_id' => ..., 'token' => ...]
     */
    public function session_token(int $userid, int $courseid): ?array {
        global $SESSION;
        $key = "{$courseid}";
        $cached = $SESSION->local_grasp_tokens[$key] ?? null;
        if ($cached && $cached['expires'] > time() + 300) {
            return $cached;
        }
        $body = [
            'platform' => statements::platform(),
            'user_id' => (string) $userid,
            'course_id' => (string) $courseid,
        ];
        // Runs during page render: fail fast, the page just goes without the SDK.
        $resp = $this->post('/platform/session-token', $body, [], 3);
        if (!$resp || empty($resp['token'])) {
            return null;
        }
        $entry = [
            'learner_id' => $resp['learner_id'],
            'token' => $resp['token'],
            'expires' => time() + (int) ($resp['expires_in'] ?? 3600),
        ];
        $SESSION->local_grasp_tokens[$key] = $entry;
        return $entry;
    }
}
