import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';
import 'home.dart';

class _Choice {
  const _Choice(this.purpose, this.label);
  final String purpose;
  final String label;
}

const _choices = [
  _Choice('tutor', 'AI tutor hints'),
  _Choice('checks', 'Quick learning checks'),
  _Choice('research', 'Use of de-identified totals in research'),
  _Choice('federated', 'Helping train the shared model (no data leaves your institution)'),
];

/// Consent switches, a copy of everything Grasp holds, and the plain-language notice.
class PrivacyView extends StatefulWidget {
  const PrivacyView({super.key, required this.api, required this.me, required this.onChanged});

  final GraspApi api;
  final Me me;
  final VoidCallback onChanged;

  @override
  State<PrivacyView> createState() => _PrivacyViewState();
}

class _PrivacyViewState extends State<PrivacyView> {
  late final Map<String, bool> state = Map.of(widget.me.consent);
  Notice? notice;
  String? status;

  @override
  void initState() {
    super.initState();
    widget.api.notice().then((n) {
      if (mounted) setState(() => notice = n);
    }).catchError((_) {});
  }

  Future<void> toggle(String purpose, bool granted) async {
    try {
      await widget.api.setConsent(widget.me.learnerId, purpose, granted);
      setState(() {
        state[purpose] = granted;
        status = 'Saved.';
      });
      widget.onChanged();
    } on ApiException catch (e) {
      setState(() => status = e.message);
    }
  }

  Future<void> export() async {
    try {
      final json = await widget.api.exportData(widget.me.learnerId);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Your data'),
          content: SizedBox(
            width: 560,
            child: SingleChildScrollView(child: SelectableText(json, style: const TextStyle(fontFamily: 'monospace'))),
          ),
          actions: [
            TextButton(
              onPressed: () {
                Clipboard.setData(ClipboardData(text: json));
                Navigator.pop(ctx);
                ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Copied')));
              },
              child: const Text('Copy'),
            ),
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
          ],
        ),
      );
    } on ApiException catch (e) {
      setState(() => status = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final n = notice;
    final t = Theme.of(context).textTheme;
    return ListView(padding: const EdgeInsets.all(16), children: [
      SectionCard(
        title: 'Your choices',
        child: Column(children: [
          for (final c in _choices)
            SwitchListTile(
              key: Key('consent-${c.purpose}'),
              contentPadding: EdgeInsets.zero,
              title: Text(c.label),
              value: state[c.purpose] ?? false,
              onChanged: (v) => toggle(c.purpose, v),
            ),
          Row(children: [
            OutlinedButton.icon(onPressed: export, icon: const Icon(Icons.download), label: const Text('See my data')),
            const SizedBox(width: 12),
            if (status != null) Expanded(child: Text(status!, style: t.bodySmall)),
          ]),
        ]),
      ),
      if (n != null)
        SectionCard(
          title: 'What Grasp uses',
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            for (final (heading, items) in [
              ('Collected', n.collected),
              ('Never collected', n.neverCollected),
              ('Used for', n.usedFor),
              ('Never used for', n.neverUsedFor),
            ]) ...[
              Text(heading, style: t.titleSmall),
              for (final i in items) Padding(padding: const EdgeInsets.only(left: 8, top: 2), child: Text('• $i')),
              const SizedBox(height: 8),
            ],
            Text('${n.retention} ${n.choices}', style: t.bodySmall),
          ]),
        ),
    ]);
  }
}
