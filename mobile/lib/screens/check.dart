import 'package:flutter/material.dart';

import '../api.dart';
import 'home.dart';

/// A short, ungraded check that a topic has clicked: explain it, then apply it to a new case.
class CheckCard extends StatefulWidget {
  const CheckCard({super.key, required this.api, required this.learnerId, required this.skill, required this.onDone});

  final GraspApi api;
  final String learnerId;
  final String skill;
  final VoidCallback onDone;

  @override
  State<CheckCard> createState() => _CheckCardState();
}

class _CheckCardState extends State<CheckCard> {
  Check? check;
  Map<String, dynamic>? result;
  final explanation = TextEditingController();
  final answer = TextEditingController();
  String? error;

  Future<void> open() async {
    try {
      final c = await widget.api.openCheck(widget.learnerId, widget.skill);
      setState(() => check = c);
    } on ApiException catch (e) {
      setState(() => error = e.message);
    }
  }

  Future<void> submit() async {
    final c = check;
    if (c == null) return;
    try {
      final r = await widget.api.answerCheck(c.id, explanation.text.trim(), answer.text.trim());
      setState(() => result = r);
    } on ApiException catch (e) {
      setState(() => error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = check, r = result;
    final small = Theme.of(context).textTheme.bodySmall;
    return SectionCard(
      title: 'Quick check: ${widget.skill.replaceAll('-', ' ')}',
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (c == null) ...[
          Text('Two short questions to confirm this topic has clicked. Not graded.', style: small),
          const SizedBox(height: 8),
          OutlinedButton(onPressed: open, child: const Text('Start the check')),
        ] else if (r != null) ...[
          Text(r['outcome'] == 'confirmed' ? "Nice, that's solid." : 'Worth another look.',
              style: const TextStyle(fontWeight: FontWeight.w600)),
          Text('${r['next_step'] ?? ''}'),
          const SizedBox(height: 8),
          OutlinedButton(onPressed: widget.onDone, child: const Text('Done')),
        ] else ...[
          Text(c.notice, style: small),
          const SizedBox(height: 12),
          TextField(
            controller: explanation,
            minLines: 3,
            maxLines: 6,
            decoration: InputDecoration(labelText: c.explainPrompt, alignLabelWithHint: true),
            onChanged: (_) => setState(() {}),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: answer,
            decoration: InputDecoration(labelText: c.transferPrompt),
            onChanged: (_) => setState(() {}),
          ),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: explanation.text.trim().isEmpty || answer.text.trim().isEmpty ? null : submit,
            child: const Text('Submit'),
          ),
        ],
        if (error != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
      ]),
    );
  }
}
