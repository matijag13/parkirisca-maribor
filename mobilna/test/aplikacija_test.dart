import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:parkiranje_mb/api.dart';
import 'package:parkiranje_mb/jezik.dart';
import 'package:parkiranje_mb/main.dart';
import 'package:parkiranje_mb/modeli.dart';
import 'package:parkiranje_mb/racun.dart';
import 'package:parkiranje_mb/stanje.dart';
import 'package:shared_preferences/shared_preferences.dart';

const pravila = {'delavnik': {'od': 6, 'do': 22}, 'sobota': {'od': 8, 'do': 13}};

/// Majhen nadomestek strežnika: seja gre skozi ista stanja kot prek vodila.
class LazniStreznik {
  Map<String, dynamic>? seja;
  final zahtevki = <http.Request>[];

  Future<http.StreamedResponse> odgovori(http.BaseRequest z, http.ByteStream telo) async {
    final b = await telo.bytesToString(), pot = z.url.path;
    zahtevki.add(http.Request(z.method, z.url)..headers.addAll(z.headers)..body = b);
    http.StreamedResponse json(Object o, [int k = 200]) => http.StreamedResponse(Stream.value(utf8.encode(jsonEncode(o))), k);
    if (pot == '/api/dogodki') return http.StreamedResponse(const Stream.empty(), 200);
    if (pot == '/api/zdravje') return json({'aplikacija': 'parkiranje-maribor', 'pomocnik': false, 'vodilo': true});
    if (pot == '/api/parkirisca') {
      return json([{'id': 'm1', 'ime': 'Rakušev trg', 'tip': 'ograjeno', 'vir': 'marprom', 'lat': 46.56, 'lon': 15.65, 'mest': 86, 'mest_ev': 0, 'cena_na_uro': 1.6, 'cena_znana': 1}]);
    }
    if (pot == '/api/zasedenost') return json({'parkirisca': <Object>[]});
    if (pot == '/api/obisk') return json({});
    if (pot == '/api/seje' && z.method == 'GET') return json([?seja]);
    if (pot == '/api/seje') {
      final v = jsonDecode(b) as Map;
      seja = {'id': 's1', 'parkirisce_id': v['parkirisce_id'], 'parkirisce': 'Rakušev trg', 'registrska': v['registrska'], 'stanje': 'aktivna', 'zacetek': DateTime.now().subtract(const Duration(hours: 1)).toIso8601String(), 'cena_na_uro': 1.6, 'placljivost': null};
      return json({'seja_id': 's1'}, 202);
    }
    if (pot == '/api/seje/s1/konec') {
      seja = {...seja!, 'stanje': 'obracunana', 'konec': DateTime.now().toIso8601String(), 'cena_eur': 1.6, 'placljivih_ur': 1.0, 'trajanje_min': 60};
      return json({'seja_id': 's1'}, 202);
    }
    return json({'detail': 'ni najdeno'}, 404);
  }
}

void main() {
  group('plačljive ure so enake kot na strežniku', () {
    double ure(String a, String b) => placljiveUre(DateTime.parse(a), DateTime.parse(b), pravila);
    test('delavnik v celoti', () => expect(ure('2026-11-30T10:00', '2026-11-30T12:30'), 2.5));
    test('čez večer', () => expect(ure('2026-11-30T21:00', '2026-12-01T07:00'), 2));
    test('sobota do 13h', () => expect(ure('2026-12-05T12:00', '2026-12-05T18:00'), 1));
    test('nedelja brezplačno', () => expect(ure('2026-12-06T10:00', '2026-12-06T18:00'), 0));
    test('praznik je kot nedelja', () {
      expect(ure('2026-12-25T10:00', '2026-12-25T12:00'), 0);
      expect(ure('2026-04-06T10:00', '2026-04-06T12:00'), 0);
      expect(vrstaDneva(DateTime(2027, 3, 29)), 'nedelja');
      expect(vrstaDneva(DateTime(2026, 12, 24)), 'delavnik');
      expect(placljivoZdaj(DateTime(2026, 12, 25, 10), pravila), isFalse);
    });
    test('prvih 10 minut v beli coni', () {
      const bela = {'delavnik': {'od': 8, 'do': 20}, 'brezplacno_min': 10};
      double u(int min) => placljiveUre(DateTime(2026, 11, 30, 10), DateTime(2026, 11, 30, 10, min), bela);
      expect(u(10), 0);
      expect(u(30), 0.5);
      expect(placljivoZdaj(DateTime(2026, 11, 30, 10), bela), isTrue);
    });
    test('polnilnica je vidna v obeh jezikih', () {
      final j = {'parkirisce_id': 'a', 'parkirisce': 'A', 'nacin': 'peš', 'lat': 1, 'lon': 1, 'minut': 1, 'koraki': <String>[], 'polnilnica': {'ime': 'x'}};
      jezik = Jezik.en;
      expect(Moznost.izJson(j).polnilnica, isTrue);
      jezik = Jezik.sl;
    });
    test('brez pravil vse', () => expect(placljiveUre(DateTime(2026, 12, 6, 10), DateTime(2026, 12, 6, 12), null), 2));
  });

  test('naslov strežnika: domače omrežje http, sicer https', () {
    expect(Stanje.uredi(' 192.168.1.20:8000/ '), 'http://192.168.1.20:8000');
    expect(Stanje.uredi('parkiranje.example.si'), 'https://parkiranje.example.si');
    expect(Stanje.uredi('http://10.0.2.2:8000'), 'http://10.0.2.2:8000');
  });

  test('napaka strežnika pride do uporabnika z njegovim besedilom', () async {
    final a = Api(glave: () async => {}, odjemalec: MockClient((_) async => http.Response.bytes(utf8.encode('{"detail":"parkirišče ne obstaja"}'), 404)))..streznik = 'http://x';
    await expectLater(a.dobi('/y'), throwsA(isA<NapakaApi>().having((e) => e.sporocilo, 'besedilo', 'parkirišče ne obstaja')));
  });

  group('plačilo', () {
    test('SMS v obliki, ki jo navaja Marprom', () {
      expect(smsZaPlacilo('312', 'mb ab-123', 2), '312 MBAB123 #2');
      expect(smsZaPlacilo('313', 'KP ČŠ 12', 1), '313 KPČŠ12 #1');
    });
    test('kodo ima samo bela cona', () {
      expect(obmocnaKoda('c312-4'), '312');
      expect(obmocnaKoda('m1'), isNull);
      expect(obmocnaKoda('osm-c312-4'), isNull);
    });
    test('od kdaj se danes plačuje', () {
      expect(placljivoOd(DateTime(2026, 11, 30, 5), pravila), DateTime(2026, 11, 30, 6));
      expect(placljivoOd(DateTime(2026, 11, 30, 23), pravila), isNull);
      expect(placljivoOd(DateTime(2026, 12, 6, 5), pravila), isNull);
    });
  });

  testWidgets('angleščina velja za vso aplikacijo in za strežnik', (t) async {
    SharedPreferences.setMockInitialValues({'streznik': 'http://test', 'jezik': 'sl'});
    final l = LazniStreznik();
    final s = Stanje(await SharedPreferences.getInstance(), Racun(), api: null, odjemalec: MockClient.streaming(l.odgovori));
    await t.pumpWidget(Aplikacija(s));
    await t.pump(const Duration(seconds: 1));
    expect(find.text('Načrt'), findsOneWidget);
    await t.tap(find.byTooltip('Nastavitve in račun'));
    await t.pump(const Duration(seconds: 1));
    await t.pump(const Duration(seconds: 1));
    await t.tap(find.text('English'));
    await t.pump(const Duration(seconds: 1));
    expect(find.text('Settings'), findsOneWidget);
    l.zahtevki.clear();
    await s.osvezi();
    expect(l.zahtevki.where((z) => z.url.path == '/api/seje').single.headers['Accept-Language'], 'en');
    s.dispose();
    await t.pumpWidget(const SizedBox());
    jezik = Jezik.sl;
  });

  testWidgets('parkiranje od začetka do obračuna', (t) async {
    SharedPreferences.setMockInitialValues({'streznik': 'http://test', 'registrska': 'MB AB 123', 'jezik': 'sl'});
    final l = LazniStreznik();
    final api = Api(glave: () async => {'X-Naprava': 'x' * 32}, odjemalec: MockClient.streaming(l.odgovori));
    final s = Stanje(await SharedPreferences.getInstance(), Racun(), api: api);
    await t.pumpWidget(Aplikacija(s));
    await t.pump(const Duration(seconds: 1));

    await t.tap(find.text('Mesta'));
    await t.pump(const Duration(milliseconds: 500));
    await t.tap(find.text('Rakušev trg'));
    await t.pump(const Duration(milliseconds: 500));
    await t.tap(find.widgetWithText(FilledButton, 'Začni parkiranje'));
    await t.pump(const Duration(seconds: 1));
    expect(find.text('Končaj parkiranje'), findsOneWidget);
    expect(find.text('1,60 €'), findsOneWidget);
    expect(l.zahtevki.every((z) => z.url.path == '/api/dogodki' || z.headers['X-Naprava'] == 'x' * 32), isTrue);

    await t.tap(find.text('Končaj parkiranje'));
    await t.pump(const Duration(milliseconds: 500));
    await t.tap(find.widgetWithText(FilledButton, 'Končaj'));
    await t.pump(const Duration(seconds: 1));
    await t.pump(const Duration(seconds: 1));
    expect(find.text('Obračun parkiranja'), findsOneWidget);
    s.dispose();
    await t.pumpWidget(const SizedBox());
  });
}
