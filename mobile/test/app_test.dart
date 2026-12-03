import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:grasp_learner/api.dart';
import 'package:grasp_learner/main.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

String jwt(Map<String, dynamic> claims) {
  String part(Map<String, dynamic> m) => base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  return '${part({'alg': 'HS256', 'typ': 'JWT'})}.${part(claims)}.sig';
}

int inHours(int h) => DateTime.now().add(Duration(hours: h)).millisecondsSinceEpoch ~/ 1000;

class MemoryStore implements SessionStore {
  MemoryStore([this.session]);
  Session? session;

  @override
  Future<Session?> load() async => session;
  @override
  Future<void> save(Session s) async => session = s;
  @override
  Future<void> clear() async => session = null;
}

/// A fake Grasp server with one learner, recording what the app sends.
class FakeGrasp {
  final requests = <http.Request>[];
  bool treated = true;
  bool tutor = true;
  bool federated = false;
  int tutorTurns = 0;

  late final client = MockClient((req) async {
    requests.add(req);
    if (req.headers['Authorization'] != 'Bearer $token') return http.Response('{"detail":"bad token"}', 401);
    final path = req.url.path;
    Map<String, dynamic>? body = req.body.isEmpty ? null : jsonDecode(req.body) as Map<String, dynamic>;
    Object? out;
    if (path == '/me') {
      out = {
        'learner_id': 'p_1', 'course_id': 'C0', 'display_name': 'Asha Rao', 'grasp_features': treated,
        'struggling_skills': ['fractions'],
        'suggested_problems': tutor
            ? [
                {'problem_id': 'frac-1', 'skill_id': 'fractions', 'question': 'What is 1/2 + 1/3?'},
                {'problem_id': 'alg-1', 'skill_id': 'linear-equations', 'question': 'Solve 2x + 3 = 11.'},
              ]
            : [],
        'pending_checks': ['fractions'],
        'consent': {'tutor': tutor, 'checks': true, 'research': false, 'federated': federated},
      };
    } else if (path == '/learners/p_1/why') {
      out = {'messages': ['The tutor offered help on fractions because several attempts in a row hadn\'t clicked yet.']};
    } else if (path == '/tutor/sessions') {
      out = {'session_id': 7, 'text': 'What do the two fractions need in common before you add them?', 'done': false, 'sources': []};
    } else if (path == '/tutor/sessions/7/messages') {
      tutorTurns++;
      out = {'text': tutorTurns > 1 ? 'Well done.' : 'Right. Which number works for both?', 'done': tutorTurns > 1,
             'sources': ['Week 3 notes']};
    } else if (path == '/checks') {
      out = {'check_id': 'chk1', 'notice': 'Not graded.', 'time_limit_s': 300,
             'explain_prompt': 'Explain how you add fractions.', 'transfer_prompt': 'What is 1/4 + 1/6?'};
    } else if (path == '/checks/chk1/answers') {
      out = {'outcome': 'confirmed', 'next_step': 'Move on to mixed numbers.'};
    } else if (path == '/privacy/notice') {
      out = {'collected': ['Answers'], 'never_collected': ['Webcam'], 'used_for': ['Hints'],
             'never_used_for': ['Grades'], 'retention': 'Raw activity is deleted after 180 days.', 'your_choices': ''};
    } else if (path == '/consent') {
      if (body!['purpose'] == 'tutor') tutor = body['granted'] as bool;
      if (body['purpose'] == 'federated') federated = body['granted'] as bool;
      out = {'ok': true};
    } else if (path == '/learners/p_1/data') {
      out = {'learner': {'id': 'p_1'}, 'events': []};
    } else {
      return http.Response('{"detail":"not found"}', 404);
    }
    return http.Response(jsonEncode(out), 200, headers: {'content-type': 'application/json'});
  });

  final token = jwt({'sub': 'p_1', 'course': 'C0', 'roles': ['learner'], 'exp': inHours(4)});
  String get link => 'https://grasp.college.edu/app/#/learner?course=C0&token=$token';
  Iterable<String> get paths => requests.map((r) => '${r.method} ${r.url.path}');
}

/// A tall phone: 412 x 915 logical pixels.
void phone(WidgetTester tester) {
  tester.view.physicalSize = const Size(1236, 2745);
  tester.view.devicePixelRatio = 3.0;
  addTearDown(tester.view.reset);
}

void main() {
  WidgetController.hitTestWarningShouldBeFatal = true;

  group('Session', () {
    test('reads the server and token from a learner link', () {
      final g = FakeGrasp();
      final s = Session.fromLink('  ${g.link}  ')!;
      expect(s.server.toString(), 'https://grasp.college.edu');
      expect(s.token, g.token);
      expect(s.claims['sub'], 'p_1');
      expect(s.isExpired, isFalse);
    });

    test('rejects links without a token, and spots expired ones', () {
      expect(Session.fromLink('https://grasp.college.edu/app/#/learner?course=C0'), isNull);
      expect(Session.fromLink('not a link'), isNull);
      expect(Session.fromLink('https://x.edu/app/#/learner?token=abc'), isNull);
      final old = jwt({'sub': 'p_1', 'exp': inHours(-1)});
      expect(Session.fromLink('https://x.edu/app/#/learner?token=$old')!.isExpired, isTrue);
    });
  });

  testWidgets('connect, read why, run the tutor to the end', (tester) async {
    phone(tester);
    final g = FakeGrasp();
    final store = MemoryStore();
    await tester.pumpWidget(GraspApp(store: store, httpClient: g.client));
    await tester.pumpAndSettle();

    await tester.enterText(find.byKey(const Key('link')), 'https://example.com/nothing');
    await tester.tap(find.byKey(const Key('connect')));
    await tester.pumpAndSettle();
    expect(find.textContaining("doesn't look like a Grasp link"), findsOneWidget);

    await tester.enterText(find.byKey(const Key('link')), g.link);
    await tester.tap(find.byKey(const Key('connect')));
    await tester.pumpAndSettle();
    expect(store.session?.token, g.token);
    expect(find.text('Hi Asha'), findsOneWidget);
    expect(find.textContaining('several attempts in a row'), findsOneWidget);
    expect(find.text('Quick check: fractions'), findsOneWidget);

    await tester.ensureVisible(find.byKey(const Key('start')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('start')));
    await tester.pumpAndSettle();
    expect(g.paths, contains("POST /tutor/sessions"));
    expect(find.textContaining("need in common"), findsOneWidget);
    final start = g.requests.firstWhere((r) => r.url.path == '/tutor/sessions');
    expect(jsonDecode(start.body), {'learner_id': 'p_1', 'problem_id': 'frac-1'});

    await tester.enterText(find.byKey(const Key('message')), 'A common denominator');
    await tester.tap(find.byKey(const Key('send')));
    await tester.pumpAndSettle();
    expect(find.text('A common denominator'), findsOneWidget);
    expect(find.text('From: Week 3 notes'), findsOneWidget);

    await tester.enterText(find.byKey(const Key('message')), '6');
    await tester.tap(find.byKey(const Key('send')));
    await tester.pumpAndSettle();
    expect(find.text('Session finished.'), findsOneWidget);
  });

  testWidgets('a learning check, start to result', (tester) async {
    phone(tester);
    final g = FakeGrasp();
    await tester.pumpWidget(GraspApp(store: MemoryStore(Session.fromLink(g.link)), httpClient: g.client));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Start the check'));
    await tester.pumpAndSettle();
    final submit = find.widgetWithText(FilledButton, 'Submit');
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);
    await tester.enterText(find.widgetWithText(TextField, 'Explain how you add fractions.'), 'Common denominator first.');
    await tester.enterText(find.widgetWithText(TextField, 'What is 1/4 + 1/6?'), '5/12');
    await tester.pump();
    await tester.tap(submit);
    await tester.pumpAndSettle();
    expect(find.text("Nice, that's solid."), findsOneWidget);
    final sent = jsonDecode(g.requests.firstWhere((r) => r.url.path == '/checks/chk1/answers').body);
    expect(sent, {'explanation': 'Common denominator first.', 'transfer_answer': '5/12'});
  });

  testWidgets('turning the tutor off is sent and reflected on Practice', (tester) async {
    phone(tester);
    final g = FakeGrasp();
    await tester.pumpWidget(GraspApp(store: MemoryStore(Session.fromLink(g.link)), httpClient: g.client));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Your data'));
    await tester.pumpAndSettle();
    expect(find.text('Never collected'), findsOneWidget);
    // Opt-in purposes start off, as the server reports them.
    expect(tester.widget<SwitchListTile>(find.byKey(const Key('consent-federated'))).value, isFalse);
    expect(tester.widget<SwitchListTile>(find.byKey(const Key('consent-tutor'))).value, isTrue);
    await tester.tap(find.byKey(const Key('consent-tutor')));
    await tester.pumpAndSettle();
    expect(find.text('Saved.'), findsOneWidget);
    final c = jsonDecode(g.requests.lastWhere((r) => r.url.path == '/consent').body);
    expect(c, {'learner_id': 'p_1', 'purpose': 'tutor', 'granted': false});

    await tester.tap(find.text('See my data'));
    await tester.pumpAndSettle();
    expect(find.textContaining('"events"'), findsOneWidget);
    await tester.tap(find.text('Close'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Practice'));
    await tester.pumpAndSettle();
    expect(find.textContaining("You've turned the tutor off"), findsOneWidget);
  });

  testWidgets('holdout learners see their usual support, nothing else', (tester) async {
    phone(tester);
    final g = FakeGrasp()..treated = false;
    await tester.pumpWidget(GraspApp(store: MemoryStore(Session.fromLink(g.link)), httpClient: g.client));
    await tester.pumpAndSettle();
    expect(find.textContaining('usual support this term'), findsOneWidget);
    expect(find.text('Work through a problem'), findsNothing);
  });

  testWidgets('an ended session sends the learner back to connect', (tester) async {
    phone(tester);
    final g = FakeGrasp();
    final other = jwt({'sub': 'p_1', 'exp': inHours(1)});        // server no longer accepts it
    final store = MemoryStore(Session.fromLink('https://grasp.college.edu/app/#/learner?token=$other'));
    await tester.pumpWidget(GraspApp(store: store, httpClient: g.client));
    await tester.pumpAndSettle();
    expect(find.textContaining('session has ended'), findsOneWidget);
    await tester.tap(find.text('Connect again'));
    await tester.pumpAndSettle();
    expect(store.session, isNull);
    expect(find.text('Connect to your course'), findsOneWidget);
  });
}
