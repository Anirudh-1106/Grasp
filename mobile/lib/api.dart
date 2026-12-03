// Client for the learner-facing Grasp endpoints. Mirrors dashboard/src/api.ts.
//
// The app holds only what the web learner view holds: the server's address and a 4-hour session
// token scoped to one learner and course. It never sees the institution's platform token.

import 'dart:convert';

import 'package:http/http.dart' as http;

class ApiException implements Exception {
  ApiException(this.status, this.message);
  final int status;
  final String message;

  bool get expired => status == 401;

  @override
  String toString() => message;
}

/// A Grasp server address plus a learner session token.
class Session {
  Session({required this.server, required this.token});

  final Uri server;
  final String token;

  /// Accepts the learner link Grasp hands out after an LTI launch, e.g.
  /// `https://grasp.college.edu/app/#/learner?course=C0&token=eyJ...`.
  static Session? fromLink(String link) {
    final uri = Uri.tryParse(link.trim());
    if (uri == null || !uri.hasScheme || uri.host.isEmpty) return null;
    // The token travels in the URL fragment so browsers never send it to servers or logs.
    final fragment = uri.fragment;
    final q = fragment.contains('?') ? fragment.substring(fragment.indexOf('?') + 1) : uri.query;
    final token = Uri.splitQueryString(q)['token'];
    if (token == null || token.split('.').length != 3) return null;
    // Only scheme, host and port: Uri.replace(fragment: null) would keep the token-bearing fragment.
    final server = Uri(scheme: uri.scheme, host: uri.host, port: uri.hasPort ? uri.port : null);
    return Session(server: server, token: token);
  }

  Map<String, dynamic> get claims {
    try {
      final part = token.split('.')[1];
      return jsonDecode(utf8.decode(base64Url.decode(base64Url.normalize(part)))) as Map<String, dynamic>;
    } catch (_) {
      return const {};
    }
  }

  DateTime? get expiresAt {
    final exp = claims['exp'];
    return exp is int ? DateTime.fromMillisecondsSinceEpoch(exp * 1000, isUtc: true) : null;
  }

  bool get isExpired {
    final e = expiresAt;
    return e != null && DateTime.now().toUtc().isAfter(e);
  }
}

class Problem {
  Problem({required this.id, required this.skill, required this.question});
  factory Problem.fromJson(Map<String, dynamic> j) =>
      Problem(id: j['problem_id'] as String, skill: j['skill_id'] as String, question: j['question'] as String);
  final String id;
  final String skill;
  final String question;
}

class Me {
  Me({
    required this.learnerId,
    required this.courseId,
    required this.displayName,
    required this.graspFeatures,
    required this.strugglingSkills,
    required this.suggestedProblems,
    required this.pendingChecks,
    required this.tutorOn,
    required this.checksOn,
    required this.consent,
  });

  factory Me.fromJson(Map<String, dynamic> j) {
    final consent = (j['consent'] as Map<String, dynamic>?) ?? const {};
    return Me(
      learnerId: j['learner_id'] as String,
      courseId: j['course_id'] as String,
      displayName: j['display_name'] as String?,
      graspFeatures: j['grasp_features'] as bool? ?? false,
      strugglingSkills: List<String>.from(j['struggling_skills'] as List? ?? const []),
      suggestedProblems: [
        for (final p in (j['suggested_problems'] as List? ?? const [])) Problem.fromJson(p as Map<String, dynamic>),
      ],
      pendingChecks: List<String>.from(j['pending_checks'] as List? ?? const []),
      tutorOn: consent['tutor'] as bool? ?? false,
      checksOn: consent['checks'] as bool? ?? false,
      consent: {for (final e in consent.entries) e.key: e.value == true},
    );
  }

  final String learnerId;
  final String courseId;
  final String? displayName;
  final bool graspFeatures;
  final List<String> strugglingSkills;
  final List<Problem> suggestedProblems;
  final List<String> pendingChecks;
  final bool tutorOn;
  final bool checksOn;

  /// Every consent switch as the server applies it: tutor, checks, research, federated.
  final Map<String, bool> consent;
}

class TutorTurn {
  TutorTurn({required this.sessionId, required this.text, required this.done, required this.sources});
  factory TutorTurn.fromJson(Map<String, dynamic> j, {int? sessionId}) => TutorTurn(
        sessionId: (j['session_id'] as int?) ?? sessionId,
        text: j['text'] as String? ?? '',
        done: j['done'] as bool? ?? false,
        sources: List<String>.from(j['sources'] as List? ?? const []),
      );
  final int? sessionId;
  final String text;
  final bool done;
  final List<String> sources;
}

class Check {
  Check({
    required this.id,
    required this.notice,
    required this.explainPrompt,
    required this.transferPrompt,
    required this.timeLimitS,
  });
  factory Check.fromJson(Map<String, dynamic> j) => Check(
        id: j['check_id'] as String,
        notice: j['notice'] as String? ?? '',
        explainPrompt: j['explain_prompt'] as String,
        transferPrompt: j['transfer_prompt'] as String,
        timeLimitS: (j['time_limit_s'] as num?)?.toInt() ?? 0,
      );
  final String id;
  final String notice;
  final String explainPrompt;
  final String transferPrompt;
  final int timeLimitS;
}

class Notice {
  Notice.fromJson(Map<String, dynamic> j)
      : collected = List<String>.from(j['collected'] as List? ?? const []),
        neverCollected = List<String>.from(j['never_collected'] as List? ?? const []),
        usedFor = List<String>.from(j['used_for'] as List? ?? const []),
        neverUsedFor = List<String>.from(j['never_used_for'] as List? ?? const []),
        retention = j['retention'] as String? ?? '',
        choices = j['your_choices'] as String? ?? '';
  final List<String> collected;
  final List<String> neverCollected;
  final List<String> usedFor;
  final List<String> neverUsedFor;
  final String retention;
  final String choices;
}

class GraspApi {
  GraspApi(this.session, {http.Client? client}) : _http = client ?? http.Client();

  final Session session;
  final http.Client _http;

  Map<String, String> get _headers => {
        'Authorization': 'Bearer ${session.token}',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      };

  Uri _u(String path) => session.server.replace(path: path);

  Future<dynamic> _send(Future<http.Response> req) async {
    final http.Response r;
    try {
      r = await req.timeout(const Duration(seconds: 30));
    } catch (e) {
      throw ApiException(0, "Can't reach Grasp. Check your connection and try again.");
    }
    if (r.statusCode == 401) {
      throw ApiException(401, 'Your session has ended. Open Grasp again from your course page.');
    }
    if (r.statusCode < 200 || r.statusCode >= 300) {
      String detail = 'Something went wrong (${r.statusCode}).';
      try {
        final d = jsonDecode(r.body);
        if (d is Map && d['detail'] is String) detail = d['detail'] as String;
      } catch (_) {}
      throw ApiException(r.statusCode, detail);
    }
    return r.body.isEmpty ? null : jsonDecode(utf8.decode(r.bodyBytes));
  }

  Future<dynamic> get(String path) => _send(_http.get(_u(path), headers: _headers));
  Future<dynamic> post(String path, Object body) =>
      _send(_http.post(_u(path), headers: _headers, body: jsonEncode(body)));

  Future<Me> me() async => Me.fromJson(await get('/me') as Map<String, dynamic>);

  Future<List<String>> why(String learnerId) async {
    final r = await get('/learners/${Uri.encodeComponent(learnerId)}/why') as Map<String, dynamic>;
    return List<String>.from(r['messages'] as List? ?? const []);
  }

  Future<TutorTurn> startTutor(String learnerId, String problemId) async => TutorTurn.fromJson(
      await post('/tutor/sessions', {'learner_id': learnerId, 'problem_id': problemId}) as Map<String, dynamic>);

  Future<TutorTurn> sendTutor(int sessionId, String text) async => TutorTurn.fromJson(
      await post('/tutor/sessions/$sessionId/messages', {'text': text}) as Map<String, dynamic>,
      sessionId: sessionId);

  Future<Check> openCheck(String learnerId, String skill) async =>
      Check.fromJson(await post('/checks', {'learner_id': learnerId, 'skill_id': skill}) as Map<String, dynamic>);

  Future<Map<String, dynamic>> answerCheck(String checkId, String explanation, String answer) async =>
      await post('/checks/${Uri.encodeComponent(checkId)}/answers',
          {'explanation': explanation, 'transfer_answer': answer}) as Map<String, dynamic>;

  Future<Notice> notice() async => Notice.fromJson(await get('/privacy/notice') as Map<String, dynamic>);

  Future<void> setConsent(String learnerId, String purpose, bool granted) =>
      post('/consent', {'learner_id': learnerId, 'purpose': purpose, 'granted': granted});

  Future<String> exportData(String learnerId) async =>
      const JsonEncoder.withIndent('  ').convert(await get('/learners/${Uri.encodeComponent(learnerId)}/data'));
}
