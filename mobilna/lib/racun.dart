import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:google_sign_in/google_sign_in.dart';

/// Firebase: prijava z Googlom (Auth) in potisna obvestila (Cloud Messaging).
/// Brez nastavitev Firebase (android/app/google-services.json) aplikacija deluje naprej brez obojega.
class Racun extends ChangeNotifier {
  bool naVoljo = false;
  User? uporabnik;
  bool _google = false;

  /// Firebase Installation ID: naslov tega telefona za potisna obvestila.
  String? fid;
  final _prijave = StreamController<String>.broadcast();

  Future<void> zazeni() async {
    if (kIsWeb) return;
    try {
      await Firebase.initializeApp();
    } on Exception {
      return;
    }
    naVoljo = true;
    FirebaseMessaging.instance.onRegistered.listen((f) {
      fid = f;
      _prijave.add(f);
    });
    uporabnik = FirebaseAuth.instance.currentUser;
    FirebaseAuth.instance.authStateChanges().listen((u) {
      if (u?.uid == uporabnik?.uid) return;
      uporabnik = u;
      notifyListeners();
    });
  }

  /// Vrne false, če uporabnik prijavo prekliče.
  Future<bool> prijava() async {
    if (!_google) {
      await GoogleSignIn.instance.initialize();
      _google = true;
    }
    try {
      final g = await GoogleSignIn.instance.authenticate();
      await FirebaseAuth.instance.signInWithCredential(GoogleAuthProvider.credential(idToken: g.authentication.idToken));
      return true;
    } on GoogleSignInException catch (e) {
      if (e.code == GoogleSignInExceptionCode.canceled) return false;
      rethrow;
    }
  }

  Future<void> odjava() async {
    await FirebaseAuth.instance.signOut();
    if (_google) await GoogleSignIn.instance.signOut();
  }

  /// ID token velja eno uro; knjižnica ga sama obnovi.
  Future<String?> zeton() async {
    try {
      return await uporabnik?.getIdToken();
    } on Exception {
      return null;
    }
  }

  // ---- potisna obvestila ----
  Future<bool> dovoliObvestila() async {
    final d = await FirebaseMessaging.instance.requestPermission();
    return d.authorizationStatus == AuthorizationStatus.authorized;
  }

  Stream<String> get novFid => _prijave.stream;

  /// register() samo sproži prijavo, FID pride prek onRegistered.
  Future<String> prijaviTelefon() async {
    final caka = novFid.first.timeout(const Duration(seconds: 15));
    caka.ignore();
    await FirebaseMessaging.instance.register();
    return fid ?? await caka;
  }

  /// Uporabnik se je dotaknil obvestila (aplikacija je bila zaprta ali v ozadju).
  Future<void> obDotiku(void Function() odpri) async {
    if (await FirebaseMessaging.instance.getInitialMessage() != null) odpri();
    FirebaseMessaging.onMessageOpenedApp.listen((_) => odpri());
  }
}
