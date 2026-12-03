# Grasp learner app (Flutter)

The learner side of Grasp as a phone app. It offers the same three things as the web learner view (`/app/#/learner`):

- **Practice.** Why Grasp suggested something, short learning checks (never graded), and the Socratic tutor.
- **Your data.** The four consent switches, a copy of everything Grasp holds about you, and the plain-language notice.
- **Holdout learners** see only a note that their course uses its usual support this term.

| Tutor | Your data |
|---|---|
| ![Tutor](../docs/images/app-tutor.png) | ![Your data](../docs/images/app-privacy.png) |

## How a learner connects

The app has no login of its own, and it never holds the institution's platform token.

1. The learner opens Grasp from their course page (an LTI launch), which gives them a link like `https://grasp.college.edu/app/#/learner?course=C0&token=…`.
2. They paste that link into the app.
3. The app keeps the server address and the 4-hour session token, which is scoped to that learner and course.
4. When the token expires, the app asks them to open Grasp from the course again.

The token travels in the URL fragment, so it never reaches server logs. The app stores only the server's scheme, host and port, never the fragment.

## Develop

```bash
cd mobile
flutter pub get
flutter analyze
flutter test                      # widget tests against a fake Grasp server
flutter run -d chrome             # or an emulator / device
```

When running the web build against a local API, allow the app's origin:

```bash
GRASP_CORS_ORIGINS=http://localhost:8099 grasp serve
flutter build web && python -m http.server 8099 --directory build/web
```

## Build for release

```bash
flutter build apk --release       # Android
flutter build ipa                 # iOS (needs a Mac and signing)
flutter build web --release       # PWA
```

Point the app at an HTTPS Grasp server. iOS blocks plain HTTP by default, and LTI launches need HTTPS anyway.

## Layout

| Path | What |
|---|---|
| `lib/api.dart` | Session parsing and expiry, typed client for `/me`, `/tutor/*`, `/checks*`, `/consent`, `/privacy/notice`, `/learners/{id}/data` |
| `lib/main.dart` | App shell and session persistence |
| `lib/screens/` | Connect, home (Practice / Your data), tutor, check, privacy |
| `test/app_test.dart` | Link parsing, and full flows (tutor, check, consent, holdout, expired session) against a mocked server |
