import 'dart:convert';
import 'jezik.dart';

/// Območna koda bele cone (311–318) za plačilo z EasyPark ali SMS; ograjena in druga parkirišča je nimajo.
String? obmocnaKoda(String parkirisceId) => RegExp(r'^c(\d{3})-').firstMatch(parkirisceId)?.group(1);

/// Sporočilo SMS za plačilo po navodilih Marproma, npr. »312 MBAB123 #2« za dve uri.
String smsZaPlacilo(String koda, String registrska, int ur) =>
    '$koda ${registrska.toUpperCase().replaceAll(RegExp(r'[^A-ZČŠŽĆĐ0-9]'), '')} #$ur';

double? _d(Object? v) => (v as num?)?.toDouble();

class Tocka {
  const Tocka(this.ime, this.lat, this.lon);
  final String ime;
  final double lat, lon;

  factory Tocka.izJson(Map<String, dynamic> j) =>
      Tocka(j['ime'] as String, _d(j['lat'])!, _d(j['lon'])!);

  /// Nominatim vrne dolg naslov; za prikaz zadoščata prva dva dela.
  String get kratko => ime.split(',').take(2).join(',').trim();
}

class Parkirisce {
  Parkirisce.izJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        ime = j['ime'] as String,
        tip = j['tip'] as String,
        vir = j['vir'] as String,
        lat = _d(j['lat'])!,
        lon = _d(j['lon'])!,
        mest = j['mest'] as int?,
        mestEv = (j['mest_ev'] as int?) ?? 0,
        cenaNaUro = _d(j['cena_na_uro']) ?? 0,
        cenaZnana = j['cena_znana'] != 0;

  final String id, ime, tip, vir;
  final double lat, lon, cenaNaUro;
  final int? mest;
  final int mestEv;
  final bool cenaZnana;

  bool get marprom => vir == 'marprom';
}

/// Ena predlagana možnost iz načrta (/api/nacrt).
class Moznost {
  Moznost.izJson(Map<String, dynamic> j)
      : id = j['parkirisce_id'] as String,
        ime = j['parkirisce'] as String,
        nacin = j['nacin'] as String,
        lat = _d(j['lat'])!,
        lon = _d(j['lon'])!,
        cena = _d(j['cena_eur']) ?? 0,
        cenaZnana = j['cena_znana'] == true,
        placljivihUr = _d(j['placljivih_ur']) ?? 0,
        minut = j['minut'] as int,
        mestEv = (j['mest_ev'] as int?) ?? 0,
        polnilnica = j[tr('polnilnica', 'charger')] != null,
        koraki = (j['koraki'] as List).cast<String>();

  final String id, ime, nacin;
  final double lat, lon, cena, placljivihUr;
  final bool cenaZnana, polnilnica;
  final int minut, mestEv;
  final List<String> koraki;

  bool get kolo => nacin == 'MBajk';
}

class Seja {
  Seja.izJson(Map<String, dynamic> j)
      : id = j['id'] as String,
        parkirisceId = j['parkirisce_id'] as String,
        parkirisce = j['parkirisce'] as String,
        registrska = j['registrska'] as String,
        stanje = j['stanje'] as String,
        zacetek = DateTime.parse(j['zacetek'] as String),
        konec = j['konec'] == null ? null : DateTime.parse(j['konec'] as String),
        cena = _d(j['cena_eur']),
        placljivihUr = _d(j['placljivih_ur']),
        trajanjeMin = j['trajanje_min'] as int?,
        cenaNaUro = _d(j['cena_na_uro']) ?? 0,
        placljivost = _pravila(j['placljivost']);

  final String id, parkirisceId, parkirisce, registrska, stanje;
  final DateTime zacetek;
  final DateTime? konec;
  final double? cena, placljivihUr;
  final int? trajanjeMin;
  final double cenaNaUro;
  final Map<String, dynamic>? placljivost;

  bool get aktivna => stanje == 'aktivna';
  bool get obracunana => stanje == 'obracunana';

  /// Sprotna cena; končno vedno izračuna strežnik (storitev obračuna).
  double sprotnaCena(DateTime zdaj) => placljiveUre(zacetek, zdaj, placljivost) * cenaNaUro;

  static Map<String, dynamic>? _pravila(Object? v) {
    final o = v is String && v.isNotEmpty ? jsonDecode(v) : v;
    return o is Map<String, dynamic> && o.isNotEmpty ? o : null;
  }
}

/// Kdaj se danes začne plačevanje, če zdaj še ni plačljivo; null, če danes ni več plačljivo.
DateTime? placljivoOd(DateTime zdaj, Map<String, dynamic>? pravila) {
  final okno = pravila?[zdaj.weekday <= 5 ? 'delavnik' : (zdaj.weekday == 6 ? 'sobota' : 'nedelja')];
  if (okno is! Map) return null;
  final od = DateTime(zdaj.year, zdaj.month, zdaj.day).add(Duration(minutes: ((okno['od'] as num) * 60).round()));
  return od.isAfter(zdaj) ? od : null;
}

/// Enaka pravila kot nacrt.placljive_ure na strežniku: okno plačljivosti za delavnik, soboto in nedeljo.
double placljiveUre(DateTime od, DateTime doo, Map<String, dynamic>? pravila) {
  if (!doo.isAfter(od)) return 0;
  if (pravila == null) return doo.difference(od).inSeconds / 3600;
  var skupaj = 0.0;
  for (var dan = DateTime(od.year, od.month, od.day); !dan.isAfter(doo); dan = DateTime(dan.year, dan.month, dan.day + 1)) {
    final kljuc = dan.weekday <= 5 ? 'delavnik' : (dan.weekday == 6 ? 'sobota' : 'nedelja');
    final okno = pravila[kljuc];
    if (okno is! Map) continue;
    DateTime ob(Object? ura) => dan.add(Duration(minutes: ((ura as num) * 60).round()));
    final a = ob(okno['od']), b = ob(okno['do']);
    final zacetek = od.isAfter(a) ? od : a, konec = doo.isBefore(b) ? doo : b;
    if (konec.isAfter(zacetek)) skupaj += konec.difference(zacetek).inSeconds / 3600;
  }
  return skupaj;
}
