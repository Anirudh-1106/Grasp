import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';

/// First run: the learner pastes the Grasp link from their course page.
class ConnectScreen extends StatefulWidget {
  const ConnectScreen({super.key, required this.onConnect});

  final Future<void> Function(Session) onConnect;

  @override
  State<ConnectScreen> createState() => _ConnectScreenState();
}

class _ConnectScreenState extends State<ConnectScreen> {
  final link = TextEditingController();
  String? error;

  Future<void> paste() async {
    final data = await Clipboard.getData(Clipboard.kTextPlain);
    if (data?.text != null) setState(() => link.text = data!.text!);
  }

  Future<void> submit() async {
    final s = Session.fromLink(link.text);
    if (s == null) {
      setState(() => error = "That doesn't look like a Grasp link. Copy it again from your course page.");
      return;
    }
    if (s.isExpired) {
      setState(() => error = 'That link has expired. Open Grasp from your course page to get a fresh one.');
      return;
    }
    await widget.onConnect(s);
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 480),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text('Grasp', style: t.labelLarge?.copyWith(color: Theme.of(context).colorScheme.primary)),
                  const SizedBox(height: 8),
                  Text('Connect to your course', style: t.headlineSmall),
                  const SizedBox(height: 12),
                  Text(
                    'On your course page, open Grasp and copy the address from your browser. '
                    'Paste it here. The link works for four hours; after that, open Grasp from your course again.',
                    style: t.bodyMedium,
                  ),
                  const SizedBox(height: 20),
                  TextField(
                    key: const Key('link'),
                    controller: link,
                    minLines: 2,
                    maxLines: 4,
                    keyboardType: TextInputType.url,
                    decoration: InputDecoration(
                      labelText: 'Grasp link',
                      errorText: error,
                      errorMaxLines: 3,
                      suffixIcon: IconButton(icon: const Icon(Icons.content_paste), tooltip: 'Paste', onPressed: paste),
                    ),
                  ),
                  const SizedBox(height: 16),
                  FilledButton(key: const Key('connect'), onPressed: submit, child: const Text('Connect')),
                  const SizedBox(height: 24),
                  Text(
                    'Grasp never uses your camera, microphone or other apps, and nothing here is graded.',
                    style: t.bodySmall,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
