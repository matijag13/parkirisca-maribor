import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'jezik.dart';

class NapakaApi implements Exception {
  NapakaApi(this.sporocilo, [this.koda]);
  final String sporocilo;
  final int? koda;
  @override
  String toString() => sporocilo;
}

/// Odjemalec javnega API-ja aplikacije Parkiranje Maribor (FastAPI na strežniku).
class Api {
  Api({http.Client? odjemalec, required this.glave}) : _http = odjemalec ?? http.Client();

  final http.Client _http;

  /// Glave, ki povedo, čigave seje sme zahtevek videti (ID naprave, Firebase ID token).
  final Future<Map<String, String>> Function() glave;
  String streznik = '';

  Uri _uri(String pot, [Map<String, String>? p]) => Uri.parse('$streznik$pot').replace(queryParameters: p);

  Future<dynamic> _poslji(String metoda, String pot, {Map<String, String>? p, Object? telo, int sekund = 20}) async {
    if (streznik.isEmpty) throw NapakaApi(tr('Naslov strežnika ni nastavljen (Nastavitve).', 'The server address is not set (Settings).'));
    final z = http.Request(metoda, _uri(pot, p))..headers.addAll(await glave());
    if (telo != null) {
      z.headers['Content-Type'] = 'application/json';
      z.body = jsonEncode(telo);
    }
    final http.Response o;
    try {
      o = await http.Response.fromStream(await _http.send(z)).timeout(Duration(seconds: sekund));
    } on TimeoutException {
      throw NapakaApi(tr('Strežnik ne odgovarja.', 'The server is not responding.'));
    } on Exception {
      throw NapakaApi(tr('Ni povezave s strežnikom.', 'No connection to the server.'));
    }
    if (o.statusCode == 204) return null;
    Object? json;
    try {
      json = jsonDecode(utf8.decode(o.bodyBytes));
    } on FormatException {
      json = null;
    }
    if (o.statusCode >= 400) {
      final d = json is Map ? json['detail'] : null;
      throw NapakaApi(d is String ? d : (d is List ? tr('Neveljaven vnos.', 'Invalid input.') : tr('Napaka strežnika (${o.statusCode}).', 'Server error (${o.statusCode}).')), o.statusCode);
    }
    if (json == null) throw NapakaApi(tr('Na tem naslovu ni strežnika Parkiranje Maribor.', 'There is no Parkiranje Maribor server at this address.'));
    return json;
  }

  Future<dynamic> dobi(String pot, [Map<String, String>? p]) => _poslji('GET', pot, p: p);
  Future<dynamic> objavi(String pot, Object telo, {int sekund = 20}) => _poslji('POST', pot, telo: telo, sekund: sekund);
  Future<dynamic> shrani(String pot, Object telo) => _poslji('PUT', pot, telo: telo);
  Future<dynamic> brisi(String pot, Object telo) => _poslji('DELETE', pot, telo: telo);

  /// Sprotni dogodki strežnika (SSE): vsaka vrstica »data: {...}« je en dogodek z vodila RabbitMQ.
  Stream<Map<String, dynamic>> dogodki() async* {
    final o = await _http.send(http.Request('GET', _uri('/api/dogodki')));
    if (o.statusCode != 200) throw NapakaApi(tr('Sprotna obvestila niso na voljo.', 'Live updates are not available.'), o.statusCode);
    await for (final v in o.stream.transform(utf8.decoder).transform(const LineSplitter()).timeout(const Duration(seconds: 40))) {
      if (v.startsWith('data: ')) yield jsonDecode(v.substring(6)) as Map<String, dynamic>;
    }
  }
}
