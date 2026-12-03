import 'package:flutter/material.dart';

import '../api.dart';
import 'home.dart';

class _Line {
  _Line(this.mine, this.text, [this.sources = const []]);
  final bool mine;
  final String text;
  final List<String> sources;
}

/// Socratic tutor chat. It asks questions and gives hints; the server's guard makes sure it
/// never hands over the answer.
class TutorCard extends StatefulWidget {
  const TutorCard({super.key, required this.api, required this.me});

  final GraspApi api;
  final Me me;

  @override
  State<TutorCard> createState() => _TutorCardState();
}

class _TutorCardState extends State<TutorCard> {
  late String? problemId = widget.me.suggestedProblems.isEmpty ? null : widget.me.suggestedProblems.first.id;
  int? sessionId;
  final log = <_Line>[];
  final input = TextEditingController();
  bool done = false, busy = false;
  String? error;

  Problem? get problem => widget.me.suggestedProblems.where((p) => p.id == problemId).firstOrNull;

  Future<void> start() async {
    final id = problemId;
    if (id == null) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final t = await widget.api.startTutor(widget.me.learnerId, id);
      setState(() {
        sessionId = t.sessionId;
        log
          ..clear()
          ..add(_Line(false, t.text, t.sources));
        done = t.done;
      });
    } on ApiException catch (e) {
      setState(() => error = e.message);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> send() async {
    final sid = sessionId, text = input.text.trim();
    if (sid == null || text.isEmpty) return;
    input.clear();
    setState(() {
      busy = true;
      error = null;
      log.add(_Line(true, text));
    });
    try {
      final t = await widget.api.sendTutor(sid, text);
      setState(() {
        log.add(_Line(false, t.text, t.sources));
        done = t.done;
      });
    } on ApiException catch (e) {
      setState(() => error = e.message);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final problems = widget.me.suggestedProblems;
    return SectionCard(
      title: 'Work through a problem',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text(
          "The tutor asks questions and gives hints. It won't hand you the answer: working it out is what makes it stick.",
          style: Theme.of(context).textTheme.bodySmall,
        ),
        const SizedBox(height: 12),
        if (sessionId == null) ...[
          if (problems.isEmpty)
            const Text('No practice problems are set up for your course yet.')
          else
            DropdownButtonFormField<String>(
              key: const Key('problem'),
              isExpanded: true,
              value: problemId,
              decoration: const InputDecoration(labelText: 'Problem'),
              items: [
                for (final p in problems)
                  DropdownMenuItem(
                    value: p.id,
                    child: Text(
                      '${widget.me.strugglingSkills.contains(p.skill) ? '★ ' : ''}'
                      '${p.skill.replaceAll('-', ' ')}: ${p.question}',
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
              onChanged: (v) => setState(() => problemId = v),
            ),
          const SizedBox(height: 12),
          FilledButton(
            key: const Key('start'),
            onPressed: problemId == null || busy ? null : start,
            child: Text(busy ? 'Starting…' : 'Start'),
          ),
        ] else ...[
          if (problem != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(problem!.question, style: const TextStyle(fontWeight: FontWeight.w600)),
            ),
          for (final l in log)
            Align(
              alignment: l.mine ? Alignment.centerRight : Alignment.centerLeft,
              child: Container(
                margin: const EdgeInsets.symmetric(vertical: 4),
                padding: const EdgeInsets.all(10),
                constraints: const BoxConstraints(maxWidth: 520),
                decoration: BoxDecoration(
                  color: l.mine ? scheme.primaryContainer : scheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(l.text),
                  if (l.sources.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text('From: ${l.sources.join(', ')}', style: Theme.of(context).textTheme.bodySmall),
                    ),
                ]),
              ),
            ),
          const SizedBox(height: 8),
          if (done)
            Row(children: [
              const Expanded(child: Text('Session finished.')),
              OutlinedButton(
                onPressed: () => setState(() {
                  sessionId = null;
                  log.clear();
                  done = false;
                }),
                child: const Text('Try another'),
              ),
            ])
          else
            Row(children: [
              Expanded(
                child: TextField(
                  key: const Key('message'),
                  controller: input,
                  maxLength: 4000,
                  minLines: 1,
                  maxLines: 4,
                  decoration: const InputDecoration(hintText: 'Your thinking or your answer…', counterText: ''),
                  onSubmitted: (_) => send(),
                ),
              ),
              const SizedBox(width: 8),
              IconButton.filled(
                key: const Key('send'),
                icon: const Icon(Icons.send),
                tooltip: 'Send',
                onPressed: busy ? null : send,
              ),
            ]),
        ],
        if (error != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(error!, style: TextStyle(color: scheme.error)),
          ),
      ]),
    );
  }
}
