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
 * Ad-hoc task: one statement per answered question of a submitted quiz attempt.
 *
 * @package    local_grasp
 * @copyright  2026 Grasp contributors
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */

namespace local_grasp\task;

use local_grasp\statements;

defined('MOODLE_INTERNAL') || die();

/**
 * Reads the question usage and sends correctness, time on question, hint use (interactive-mode
 * retries) and the skill, taken from the question's first tag or else its category.
 */
class send_quiz_attempt extends \core\task\adhoc_task {

    /**
     * Run.
     */
    public function execute() {
        global $DB, $CFG;
        require_once($CFG->dirroot . '/question/engine/lib.php');
        $data = $this->get_custom_data();
        $attempt = $DB->get_record('quiz_attempts', ['id' => $data->attemptid]);
        if (!$attempt) {
            return;
        }
        $quiz = $DB->get_record('quiz', ['id' => $attempt->quiz], 'id, password, subnet', MUST_EXIST);
        $supervised = !empty($quiz->password) || !empty($quiz->subnet);
        $quba = \question_engine::load_questions_usage_by_activity($attempt->uniqueid);
        $out = [];
        foreach ($quba->get_slots() as $slot) {
            $qa = $quba->get_question_attempt($slot);
            $fraction = $qa->get_fraction();
            if ($fraction === null) {
                continue;   // Not answered or not auto-graded (e.g. essay awaiting a mark).
            }
            $question = $qa->get_question(false);
            $first = $qa->get_step(0)->get_timecreated();
            $last = $qa->get_last_step()->get_timecreated();
            $tries = 0;
            foreach ($qa->get_step_iterator() as $step) {
                if ($step->has_behaviour_var('submit') || $step->has_behaviour_var('tryagain')) {
                    $tries++;
                }
            }
            $out[] = statements::attempt(
                (int) $attempt->userid,
                (int) $data->courseid,
                (new \moodle_url('/question/question.php', ['id' => $question->id])) . '',
                self::skill($question),
                $fraction >= 0.999,
                $last > $first ? (float) ($last - $first) : null,
                max(0, $tries - 1),
                (int) ($last ?: $attempt->timefinish),
                $supervised
            );
        }
        if ($out && !(new \local_grasp\client())->send_statements($out)) {
            throw new \moodle_exception('Grasp server unreachable; will retry');
        }
    }

    /**
     * Skill id for a question: its first tag, else its category.
     *
     * @param \question_definition $question
     * @return string
     */
    private static function skill($question): string {
        $tags = \core_tag_tag::get_item_tags_array('core_question', 'question', $question->id);
        if ($tags) {
            return 'tag:' . \core_text::strtolower(reset($tags));
        }
        return 'qcat:' . $question->category;
    }
}
