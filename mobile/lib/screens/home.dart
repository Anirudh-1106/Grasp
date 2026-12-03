import 'package:flutter/material.dart';

import '../api.dart';
import 'check.dart';
import 'privacy.dart';
import 'tutor.dart';

/// The learner's home: Practice (why, checks, tutor) and Your data.
class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.api, required this.onSignOut});

  final GraspApi api;
  final VoidCallback onSignOut;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  Me? me;
  List<String> why = const [];
  ApiException? error;
  int tab = 0;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    try {
      final m = await widget.api.me();
      final w = await widget.api.why(m.learnerId);
      if (!mounted) return;
      setState(() {
        me = m;
        why = w;
        error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final m = me;
    final name = m?.displayName?.split(' ').first;
    return Scaffold(
      appBar: AppBar(
        title: Text(m == null ? 'Grasp' : 'Hi${name == null ? '' : ' $name'}'),
        actions: [
          IconButton(icon: const Icon(Icons.logout), tooltip: 'Disconnect', onPressed: widget.onSignOut),
        ],
      ),
      body: SafeArea(child: _body(m)),
      bottomNavigationBar: m == null
          ? null
          : NavigationBar(
              selectedIndex: tab,
              onDestinationSelected: (i) => setState(() => tab = i),
              destinations: const [
                NavigationDestination(icon: Icon(Icons.school_outlined), label: 'Practice'),
                NavigationDestination(icon: Icon(Icons.shield_outlined), label: 'Your data'),
              ],
            ),
    );
  }

  Widget _body(Me? m) {
    final e = error;
    if (e != null) {
      return _Message(
        text: e.message,
        action: e.expired
            ? FilledButton(onPressed: widget.onSignOut, child: const Text('Connect again'))
            : OutlinedButton(onPressed: load, child: const Text('Try again')),
      );
    }
    if (m == null) return const Center(child: CircularProgressIndicator());
    if (tab == 1) return PrivacyView(api: widget.api, me: m, onChanged: load);
    if (!m.graspFeatures) {
      return const _Message(
          text: 'Your course uses its usual support this term. Your tutors and mentors are available as normal.');
    }
    return RefreshIndicator(
      onRefresh: load,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          SectionCard(
            title: "Why you're seeing this",
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [for (final w in why) Padding(padding: const EdgeInsets.only(bottom: 6), child: Text(w))],
            ),
          ),
          for (final s in m.pendingChecks) CheckCard(api: widget.api, learnerId: m.learnerId, skill: s, onDone: load),
          if (m.tutorOn)
            TutorCard(api: widget.api, me: m)
          else
            const SectionCard(
              title: 'Tutor',
              child: Text("You've turned the tutor off. You can turn it back on under Your data."),
            ),
        ],
      ),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.text, this.action});
  final String text;
  final Widget? action;

  @override
  Widget build(BuildContext context) => Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text(text, textAlign: TextAlign.center),
            if (action != null) ...[const SizedBox(height: 16), action!],
          ]),
        ),
      );
}

/// Card frame shared by the home screen's sections.
class SectionCard extends StatelessWidget {
  const SectionCard({super.key, required this.title, required this.child});
  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) => Card(
        margin: const EdgeInsets.only(bottom: 12),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            child,
          ]),
        ),
      );
}
