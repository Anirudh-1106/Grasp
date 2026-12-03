// Grasp learner app: the learner view of the web dashboard, as a phone app.
//
// A learner connects by pasting the Grasp link their course gives them (or opening it on the
// phone). The app then offers the same three things as the web view: the tutor, short learning
// checks, and their privacy choices and data.

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'api.dart';
import 'screens/connect.dart';
import 'screens/home.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const GraspApp());
}

const brand = Color(0xFF257DE0);

ThemeData graspTheme(Brightness b) => ThemeData(
      colorScheme: ColorScheme.fromSeed(seedColor: brand, brightness: b),
      useMaterial3: true,
      inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder()),
    );

/// Where the session lives between launches. Swappable in tests.
abstract class SessionStore {
  Future<Session?> load();
  Future<void> save(Session s);
  Future<void> clear();
}

class PrefsSessionStore implements SessionStore {
  static const _server = 'grasp.server';
  static const _token = 'grasp.token';

  @override
  Future<Session?> load() async {
    final p = await SharedPreferences.getInstance();
    final server = p.getString(_server), token = p.getString(_token);
    if (server == null || token == null) return null;
    final s = Session(server: Uri.parse(server), token: token);
    return s.isExpired ? null : s;
  }

  @override
  Future<void> save(Session s) async {
    final p = await SharedPreferences.getInstance();
    await p.setString(_server, s.server.toString());
    await p.setString(_token, s.token);
  }

  @override
  Future<void> clear() async {
    final p = await SharedPreferences.getInstance();
    await p.remove(_server);
    await p.remove(_token);
  }
}

class GraspApp extends StatefulWidget {
  const GraspApp({super.key, this.store, this.httpClient});

  final SessionStore? store;
  final http.Client? httpClient;

  @override
  State<GraspApp> createState() => _GraspAppState();
}

class _GraspAppState extends State<GraspApp> {
  late final SessionStore store = widget.store ?? PrefsSessionStore();
  Session? session;
  bool loading = true;

  @override
  void initState() {
    super.initState();
    store.load().then((s) => setState(() {
          session = s;
          loading = false;
        }));
  }

  Future<void> connect(Session s) async {
    await store.save(s);
    setState(() => session = s);
  }

  Future<void> signOut() async {
    await store.clear();
    setState(() => session = null);
  }

  @override
  Widget build(BuildContext context) {
    final s = session;
    return MaterialApp(
      title: 'Grasp',
      theme: graspTheme(Brightness.light),
      darkTheme: graspTheme(Brightness.dark),
      debugShowCheckedModeBanner: false,
      home: loading
          ? const Scaffold(body: Center(child: CircularProgressIndicator()))
          : s == null
              ? ConnectScreen(onConnect: connect)
              : HomeScreen(
                  key: ValueKey(s.token),
                  api: GraspApi(s, client: widget.httpClient),
                  onSignOut: signOut,
                ),
    );
  }
}
