import 'dart:async';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'api.dart';
import 'modeli.dart';
import 'racun.dart';
import 'jezik.dart';

/// Skupno stanje aplikacije: nastavitve, parkirišča, seje in povezava za sprotne dogodke.
class Stanje extends ChangeNotifier {
  Stanje(this._shramba, this.racun, {Api? api, http.Client? odjemalec}) {
    this.api = api ?? Api(glave: _glave, odjemalec: odjemalec);
    this.api.streznik = _shramba.getString('streznik') ?? _privzetiStreznik;
    registrska = _shramba.getString('registrska') ?? '';
    elektricni = _shramba.getBool('elektricni') ?? false;
    maxHoje = _shramba.getInt('max_hoje') ?? 15;
    mbajk = _shramba.getBool('mbajk') ?? true;
    obvestila = _shramba.getBool('obvestila') ?? false;
    placane = (_shramba.getStringList('placane') ?? const []).toSet();
    final shranjen = _shramba.getString('jezik') ?? PlatformDispatcher.instance.locale.languageCode;
    jezik = shranjen == 'sl' ? Jezik.sl : Jezik.en;
    if (!_shramba.containsKey('naprava')) {
      final r = Random.secure();
      _shramba.setString('naprava', List.generate(32, (_) => r.nextInt(16).toRadixString(16)).join());
    }
    racun.addListener(_menjavaRacuna);
  }

  static const _izGradnje = String.fromEnvironment('STREZNIK');
  static String get _privzetiStreznik => _izGradnje.isNotEmpty ? _izGradnje : (kIsWeb ? Uri.base.origin : '');

  final SharedPreferences _shramba;
  final Racun racun;
  late final Api api;

  String registrska = '';
  bool elektricni = false, mbajk = true, obvestila = false;
  int maxHoje = 15;

  /// Seje, za katere je uporabnik potrdil, da je parkirnino plačal (EasyPark ali SMS).
  Set<String> placane = {};

  /// Ob menjavi jezika se na novo izriše cela aplikacija (tudi koledar in drugi sistemski gradniki).
  late final izbraniJezik = ValueNotifier<Jezik>(jezik);

  List<Parkirisce> parkirisca = [];
  List<Seja> seje = [];
  Map<String, int> zasedenost = {};
  bool pomocnik = false, vodilo = false;
  bool nalaga = false;
  String? napaka;

  int zavihek = 0;
  Parkirisce? izbrano;

  /// Kratka sporočila za uporabnika (zavrnjena seja, obračun), prikaže jih ogrodje aplikacije.
  final sporocila = StreamController<String>.broadcast();

  final Set<String> _cakajoce = {};
  StreamSubscription<Map<String, dynamic>>? _sse;
  Timer? _znova;
  int _zamik = 1;
  bool _vOspredju = false;

  bool get nastavljen => api.streznik.isNotEmpty;
  Iterable<Seja> get aktivne => seje.where((s) => s.aktivna);

  Future<Map<String, String>> _glave() async {
    final z = await racun.zeton();
    return {'Accept-Language': jezik.name, 'X-Naprava': _shramba.getString('naprava')!, if (z != null) 'Authorization': 'Bearer $z'};
  }

  // ---- nastavitve ----
  static String uredi(String naslov) {
    var n = naslov.trim().replaceAll(RegExp(r'/+$'), '');
    if (n.isNotEmpty && !n.contains('://')) {
      final domace = RegExp(r'^(localhost|10\.|127\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)').hasMatch(n);
      n = '${domace ? 'http' : 'https'}://$n';
    }
    return n;
  }

  /// Preveri, ali na naslovu res teče naš strežnik, in ga šele nato shrani.
  Future<void> nastaviStreznik(String naslov) async {
    final nov = uredi(naslov), prej = api.streznik;
    api.streznik = nov;
    try {
      final z = await api.dobi('/api/zdravje');
      if (z is! Map || z['aplikacija'] != 'parkiranje-maribor') {
        throw NapakaApi(tr('Na tem naslovu ni strežnika Parkiranje Maribor.', 'There is no Parkiranje Maribor server at this address.'));
      }
    } catch (_) {
      api.streznik = prej;
      rethrow;
    }
    await _shramba.setString('streznik', nov);
    seje = [];
    await osvezi();
    _povezi();
  }

  Future<void> nastaviJezik(Jezik j) async {
    jezik = j;
    izbraniJezik.value = j;
    notifyListeners();
    await _shramba.setString('jezik', j.name);
    if (obvestila) prijaviTelefon().ignore(); // strežnik pošilja obvestila v izbranem jeziku
  }

  Future<void> oznaciPlacano(String sejaId, bool placano) async {
    placane = {for (final s in seje) if (s.id != sejaId && placane.contains(s.id)) s.id, if (placano) sejaId};
    notifyListeners();
    await _shramba.setStringList('placane', placane.toList());
  }

  Future<void> shraniNacin({String? registrska, bool? elektricni, int? maxHoje, bool? mbajk}) async {
    this.registrska = registrska ?? this.registrska;
    this.elektricni = elektricni ?? this.elektricni;
    this.maxHoje = maxHoje ?? this.maxHoje;
    this.mbajk = mbajk ?? this.mbajk;
    notifyListeners();
    await _shramba.setString('registrska', this.registrska);
    await _shramba.setBool('elektricni', this.elektricni);
    await _shramba.setInt('max_hoje', this.maxHoje);
    await _shramba.setBool('mbajk', this.mbajk);
  }

  // ---- podatki ----
  Future<void> osvezi() async {
    if (!nastavljen) return;
    nalaga = true;
    notifyListeners();
    try {
      final zdravje = await api.dobi('/api/zdravje') as Map;
      pomocnik = zdravje['pomocnik'] == true;
      vodilo = zdravje['vodilo'] == true;
      final r = await Future.wait([api.dobi('/api/parkirisca'), api.dobi('/api/zasedenost')]);
      parkirisca = [for (final p in r[0] as List) Parkirisce.izJson(p as Map<String, dynamic>)];
      _zasedenost(r[1] as Map);
      await osveziSeje();
      napaka = null;
      unawaited(api.dobi('/api/obisk').then((_) {}, onError: (_) {})); // strežnik v ozadju osveži zastarele vire
    } on NapakaApi catch (e) {
      napaka = e.sporocilo;
    } finally {
      nalaga = false;
      notifyListeners();
    }
  }

  void _zasedenost(Map z) =>
      zasedenost = {for (final p in z['parkirisca'] as List) (p as Map)['parkirisce_id'] as String: p['n'] as int};

  Future<void> osveziSeje() async {
    final v = await api.dobi('/api/seje') as List;
    seje = [for (final s in v) Seja.izJson(s as Map<String, dynamic>)];
    notifyListeners();
  }

  // ---- parkiranje ----
  Future<void> zacni(String parkirisceId, String tablica) async {
    final o = await api.objavi('/api/seje', {'parkirisce_id': parkirisceId, 'registrska': tablica}) as Map;
    await shraniNacin(registrska: tablica);
    final id = o['seja_id'] as String;
    _cakajoce.add(id);
    await _pocakaj(() => seje.any((s) => s.id == id) || !_cakajoce.contains(id));
    if (!_cakajoce.remove(id)) return; // zavrnitev je že prišla kot dogodek
    if (!seje.any((s) => s.id == id)) {
      throw NapakaApi(tr('Parkiranje se ni začelo. Preveri, ali to vozilo že parkira.', 'Parking did not start. Check whether this vehicle is already parked.'));
    }
  }

  Future<void> koncaj(Seja s) async {
    await api.objavi('/api/seje/${s.id}/konec', <String, dynamic>{});
    await _pocakaj(() => seje.any((x) => x.id == s.id && x.obracunana));
  }

  /// Zahtevek gre na vodilo, rezultat pride kasneje: kot dogodek, za vsak primer pa še sami preverjamo.
  Future<void> _pocakaj(bool Function() pogoj) async {
    for (var i = 0; i < 12; i++) {
      await osveziSeje();
      if (pogoj()) return;
      await Future<void>.delayed(const Duration(milliseconds: 700));
      if (pogoj()) return;
    }
  }

  // ---- sprotni dogodki ----
  void vOspredju(bool v) {
    if (v == _vOspredju) return;
    _vOspredju = v;
    if (v) {
      unawaited(osvezi());
      _povezi();
    } else {
      _prekini();
    }
  }

  void _prekini() {
    _znova?.cancel();
    _sse?.cancel();
    _sse = null;
  }

  void _povezi() {
    _prekini();
    if (!nastavljen || !_vOspredju) return;
    _sse = api.dogodki().listen(_dogodek, onError: (_) => _kasneje(), onDone: _kasneje, cancelOnError: true);
  }

  void _kasneje() {
    _znova?.cancel();
    _znova = Timer(Duration(seconds: _zamik), _povezi);
    _zamik = min(_zamik * 2, 30);
  }

  void _dogodek(Map<String, dynamic> s) {
    _zamik = 1;
    final p = s['podatki'] as Map<String, dynamic>;
    switch (s['tip']) {
      case 'vodilo':
        vodilo = p['povezano'] == true;
        notifyListeners();
      case 'zasedenost':
        _zasedenost(p);
        notifyListeners();
      case 'seja' when seje.any((x) => x.id == p['id']):
        osveziSeje().ignore();
      case 'seja.zavrnjena' when _cakajoce.remove(p['seja_id']):
        sporocila.add(tr('Parkiranje zavrnjeno: ${p['razlog']}.', 'Parking was rejected: this vehicle is already parked.'));
        notifyListeners();
    }
  }

  // ---- račun in obvestila ----
  void _menjavaRacuna() {
    if (obvestila) prijaviTelefon().ignore();
    osveziSeje().ignore();
    notifyListeners();
  }

  Future<void> prijaviTelefon() async {
    await api.shrani('/api/telefon', {'fid': await racun.prijaviTelefon(), 'jezik': jezik.name});
  }

  Future<void> nastaviObvestila(bool v) async {
    if (v) {
      if (!await racun.dovoliObvestila()) throw NapakaApi(tr('Obvestila so onemogočena v nastavitvah telefona.', 'Notifications are turned off in your phone settings.'));
      await prijaviTelefon();
    } else {
      await api.brisi('/api/telefon', {'fid': await racun.prijaviTelefon()});
    }
    obvestila = v;
    await _shramba.setBool('obvestila', v);
    notifyListeners();
  }

  // ---- krmarjenje ----
  void odpri(int z, {Parkirisce? parkirisce}) {
    zavihek = z;
    if (parkirisce != null) izbrano = parkirisce;
    notifyListeners();
  }

  @override
  void dispose() {
    _prekini();
    sporocila.close();
    super.dispose();
  }
}
