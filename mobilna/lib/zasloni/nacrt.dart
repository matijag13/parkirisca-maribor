import 'package:flutter_map/flutter_map.dart';
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart' hide Path;
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../api.dart';
import '../modeli.dart';
import '../oblika.dart';
import '../stanje.dart';
import '../jezik.dart';

const _maribor = LatLng(46.5575, 15.6455);

class ZaslonNacrt extends StatefulWidget {
  const ZaslonNacrt(this.stanje, {super.key});
  final Stanje stanje;
  @override
  State<ZaslonNacrt> createState() => _ZaslonNacrtState();
}

class _ZaslonNacrtState extends State<ZaslonNacrt> {
  final _zemljevid = MapController();
  final _iskanje = TextEditingController();
  Tocka? _cilj;
  LatLng? _jaz;
  DateTime? _prihod; // null = zdaj
  double _ur = 2;
  bool _dela = false;
  List<Tocka> _zadetki = [];
  List<Moznost>? _moznosti;
  Moznost? _izbrana;
  List<LatLng> _pot = [];
  bool _potOcena = false;
  String? _vreme;

  Stanje get s => widget.stanje;

  @override
  void dispose() {
    _iskanje.dispose();
    _zemljevid.dispose();
    super.dispose();
  }

  Future<void> _varno(Future<void> Function() delo) async {
    setState(() => _dela = true);
    try {
      await delo();
    } on NapakaApi catch (e) {
      s.sporocila.add(e.sporocilo);
    } finally {
      if (mounted) setState(() => _dela = false);
    }
  }

  Future<void> _isci() => _varno(() async {
        final q = _iskanje.text.trim();
        if (q.length < 2) return;
        FocusScope.of(context).unfocus();
        final z = [for (final x in await s.api.dobi('/api/naslov', {'q': q}) as List) Tocka.izJson(x as Map<String, dynamic>)];
        if (z.isEmpty) throw NapakaApi(tr('Naslova »$q« v Mariboru ne najdem.', 'Can’t find “$q” in Maribor.'));
        if (z.length == 1) return _nastaviCilj(z.first);
        setState(() => _zadetki = z);
      });

  Future<void> _nastaviCilj(Tocka t) async {
    setState(() {
      _cilj = t;
      _zadetki = [];
      _iskanje.text = t.kratko;
    });
    _zemljevid.move(LatLng(t.lat, t.lon), 15);
    await _nacrtuj();
  }

  Future<void> _nacrtuj() async {
    final c = _cilj;
    if (c == null) return;
    await _varno(() async {
      final p = _prihod ?? DateTime.now();
      final iso = p.toIso8601String();
      final r = await s.api.objavi('/api/nacrt', {
        'lat': c.lat, 'lon': c.lon, 'datum': iso.substring(0, 10), 'ura': iso.substring(11, 16), 'trajanje_ur': _ur,
        'elektricni': s.elektricni, 'max_hoje_min': s.maxHoje, 'mbajk': s.mbajk, //
      }) as Map<String, dynamic>;
      final m = [for (final x in r['moznosti'] as List) Moznost.izJson(x as Map<String, dynamic>)];
      final v = r['vreme'] as Map<String, dynamic>?;
      if (!mounted) return;
      setState(() {
        _moznosti = m;
        _izbrana = null;
        _pot = [];
        _vreme = v == null ? null : '${(v['temperatura'] as num).round()} °C, ${tr('padavine', 'rain')} ${v['verjetnost_padavin'] ?? 0} %';
      });
      if (m.isNotEmpty) await _izberi(m.first);
    });
  }

  Future<void> _izberi(Moznost m) async {
    final c = _cilj!;
    setState(() {
      _izbrana = m;
      _pot = [];
    });
    // šele po izrisu: ko se pokaže seznam možnosti, se zemljevid zmanjša
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _zemljevid.fitCamera(CameraFit.coordinates(
        coordinates: [LatLng(m.lat, m.lon), LatLng(c.lat, c.lon)],
        padding: const EdgeInsets.fromLTRB(56, 60, 72, 44),
        maxZoom: 17,
      ));
    });
    if (m.kolo) return;
    try {
      final r = await s.api.dobi('/api/pot', {'od_lat': '${m.lat}', 'od_lon': '${m.lon}', 'do_lat': '${c.lat}', 'do_lon': '${c.lon}'}) as Map;
      if (!mounted || _izbrana != m) return;
      setState(() {
        _pot = [for (final t in r['tocke'] as List) LatLng(((t as List)[0] as num).toDouble(), (t[1] as num).toDouble())];
        _potOcena = r['ocena'] == true;
      });
    } on NapakaApi {
      // črta na zemljevidu ni bistvena; čas hoje je že v kartici
    }
  }

  Future<void> _mojaLokacija() async {
    try {
      var d = await Geolocator.checkPermission();
      if (d == LocationPermission.denied) d = await Geolocator.requestPermission();
      if (d == LocationPermission.denied || d == LocationPermission.deniedForever) {
        s.sporocila.add(tr('Za prikaz lokacije dovoli dostop v nastavitvah telefona.', 'To show your location, allow access in your phone settings.'));
        return;
      }
      final p = await Geolocator.getCurrentPosition(locationSettings: const LocationSettings(timeLimit: Duration(seconds: 12)));
      if (!mounted) return;
      setState(() => _jaz = LatLng(p.latitude, p.longitude));
      _zemljevid.move(_jaz!, 16);
    } on Exception {
      s.sporocila.add(tr('Lokacije trenutno ni mogoče določiti.', 'Your location can’t be determined right now.'));
    }
  }

  Future<void> _izberiCas() async {
    final z = _prihod ?? DateTime.now();
    final d = await showDatePicker(
        context: context, initialDate: z, firstDate: DateTime.now(), lastDate: DateTime.now().add(const Duration(days: 60)));
    if (d == null || !mounted) return;
    final u = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(z));
    if (u == null) return;
    setState(() => _prihod = DateTime(d.year, d.month, d.day, u.hour, u.minute));
    await _nacrtuj();
  }

  void _parkiraj(Moznost m) {
    for (final p in s.parkirisca) {
      if (p.id == m.id) return s.odpri(1, parkirisce: p);
    }
  }

  Future<void> _navigacija(Moznost m) async {
    final u = Uri.parse('https://www.google.com/maps/dir/?api=1&destination=${m.lat},${m.lon}&travelmode=driving');
    if (!await launchUrl(u, mode: LaunchMode.externalApplication)) s.sporocila.add(tr('Navigacije ni mogoče odpreti.', 'Navigation can’t be opened.'));
  }

  @override
  Widget build(BuildContext context) => Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
          child: TextField(
            controller: _iskanje,
            textInputAction: TextInputAction.search,
            onSubmitted: (_) => _isci(),
            decoration: InputDecoration(
              hintText: tr('Naslov ali kraj v Mariboru', 'Address or place in Maribor'),
              prefixIcon: const Icon(Icons.search),
              suffixIcon: IconButton(tooltip: tr('Išči', 'Search'), onPressed: _dela ? null : _isci, icon: Icon(Icons.arrow_forward)),
            ),
          ),
        ),
        _pogoji(context),
        if (_dela) const LinearProgressIndicator(minHeight: 2),
        Expanded(flex: 5, child: _zadetki.isNotEmpty ? _seznamZadetkov() : _karta(context)),
        if (_zadetki.isEmpty && _moznosti != null) Expanded(flex: 6, child: _rezultati(context)),
      ]);

  Widget _pogoji(BuildContext context) => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
        child: Row(spacing: 8, children: [
          InputChip(
            avatar: const Icon(Icons.schedule),
            label: Text(_prihod == null ? tr('Zdaj', 'Now') : tr('${dan(_prihod!)} ob ${ura(_prihod!)}', '${dan(_prihod!)} at ${ura(_prihod!)}')),
            onPressed: _izberiCas,
            onDeleted: _prihod == null ? null : () { setState(() => _prihod = null); _nacrtuj(); },
          ),
          PopupMenuButton<double>(
            tooltip: tr('Trajanje parkiranja', 'Parking duration'),
            initialValue: _ur,
            onSelected: (v) { setState(() => _ur = v); _nacrtuj(); },
            itemBuilder: (_) => [for (final u in const [0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0]) PopupMenuItem(value: u, child: Text(_ure(u)))],
            child: Chip(avatar: const Icon(Icons.hourglass_bottom), label: Text(_ure(_ur))),
          ),
          FilterChip(
            showCheckmark: false,
            avatar: const Icon(Icons.ev_station),
            label: Text(tr('Električni', 'Electric')),
            selected: s.elektricni,
            onSelected: (v) async { await s.shraniNacin(elektricni: v); await _nacrtuj(); },
          ),
          FilterChip(
            showCheckmark: false,
            avatar: const Icon(Icons.pedal_bike),
            label: const Text('MBajk'),
            selected: s.mbajk,
            onSelected: (v) async { await s.shraniNacin(mbajk: v); await _nacrtuj(); },
          ),
        ]),
      );

  static String _ure(double u) => u == 0.5 ? '30 min' : '${u.round()} h';

  Widget _seznamZadetkov() => ListView(children: [
        for (final z in _zadetki)
          ListTile(leading: const Icon(Icons.place_outlined), title: Text(z.kratko), subtitle: Text(z.ime, maxLines: 1, overflow: TextOverflow.ellipsis), onTap: () => _nastaviCilj(z)),
      ]);

  Widget _karta(BuildContext context) {
    final b = Theme.of(context).colorScheme;
    return Stack(children: [
      FlutterMap(
        mapController: _zemljevid,
        options: MapOptions(
          initialCenter: _maribor,
          initialZoom: 14,
          minZoom: 11,
          maxZoom: 19,
          onLongPress: (_, t) => _nastaviCilj(Tocka(tr('Izbrana točka na zemljevidu', 'Chosen point on the map'), t.latitude, t.longitude)),
        ),
        children: [
          TileLayer(urlTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', userAgentPackageName: 'si.parkiranjemb.app', maxNativeZoom: 19),
          if (_pot.length > 1)
            PolylineLayer(polylines: [
              Polyline(points: _pot, strokeWidth: 5, color: b.primary, pattern: _potOcena ? const StrokePattern.dotted() : const StrokePattern.solid()),
            ]),
          MarkerLayer(markers: [
            if (_moznosti == null)
              for (final p in s.parkirisca.where((p) => p.marprom))
                Marker(point: LatLng(p.lat, p.lon), width: 26, height: 26, child: _P(barva: b.primary, velikost: 13)),
            for (final m in _moznosti ?? const <Moznost>[])
              if (m != _izbrana)
                Marker(point: LatLng(m.lat, m.lon), width: 32, height: 32, child: GestureDetector(onTap: () => _izberi(m), child: _P(barva: b.outline, velikost: 15))),
            if (_izbrana case final m?) Marker(point: LatLng(m.lat, m.lon), width: 42, height: 42, child: _P(barva: b.primary, velikost: 21)),
            if (_cilj case final c?)
              Marker(point: LatLng(c.lat, c.lon), width: 44, height: 44, alignment: Alignment.topCenter, child: Icon(Icons.place, size: 44, color: b.error)),
            if (_jaz case final j?)
              Marker(
                  point: j, width: 20, height: 20,
                  child: DecoratedBox(decoration: BoxDecoration(color: Colors.blue, shape: BoxShape.circle, border: Border.all(color: Colors.white, width: 3)))),
          ]),
          SimpleAttributionLayer(
            backgroundColor: b.surface.withValues(alpha: .8),
            foregroundColor: b.onSurface,
            builder: (_) => GestureDetector(onTap: () => launchUrl(Uri.parse('https://www.openstreetmap.org/copyright')), child: const Text('© OpenStreetMap')),
          ),
        ],
      ),
      Positioned(right: 12, top: 12, child: FloatingActionButton.small(heroTag: 'lokacija', tooltip: tr('Moja lokacija', 'My location'), onPressed: _mojaLokacija, child: Icon(Icons.my_location))),
      if (_cilj == null)
        Positioned(
          left: 16, right: 16, bottom: 28,
          child: Card(child: Padding(padding: EdgeInsets.all(14), child: Text(tr('Vpiši cilj ali podrži prst na zemljevidu.', 'Enter a destination or press and hold the map.'), textAlign: TextAlign.center, style: Theme.of(context).textTheme.bodyMedium))),
        ),
    ]);
  }

  Widget _rezultati(BuildContext context) {
    final m = _moznosti!, t = Theme.of(context);
    if (m.isEmpty) {
      return Center(child: Padding(padding: EdgeInsets.all(24), child: Text(tr('V ${s.maxHoje} min hoje ni parkirišča. Največjo hojo povečaš v nastavitvah.', 'No parking within a ${s.maxHoje} min walk. You can raise the limit in Settings.'), textAlign: TextAlign.center)));
    }
    return Material(
      color: t.colorScheme.surfaceContainerLow,
      child: ListView(padding: const EdgeInsets.fromLTRB(12, 10, 12, 16), children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(4, 0, 4, 8),
          child: Text([tr('Najboljše možnosti za ${_ure(_ur)}', 'Best options for ${_ure(_ur)}'), ?_vreme].join('  ·  '), style: t.textTheme.labelLarge),
        ),
        for (final (i, x) in m.indexed) _kartica(context, i + 1, x),
      ]),
    );
  }

  Widget _kartica(BuildContext context, int rang, Moznost m) {
    final t = Theme.of(context), izbrana = m == _izbrana;
    return Card(
      elevation: 0,
      color: izbrana ? t.colorScheme.secondaryContainer : t.colorScheme.surface,
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => _izberi(m),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(child: Text('$rang. ${imeP(m.ime)}', style: t.textTheme.titleMedium)),
              const SizedBox(width: 12),
              Text(m.cenaZnana ? (m.cena == 0 ? tr('Brezplačno', 'Free') : eur(m.cena)) : tr('Cena ni znana', 'Price unknown'), style: t.textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
            ]),
            const SizedBox(height: 4),
            Row(spacing: 6, children: [
              Icon(m.kolo ? Icons.pedal_bike : Icons.directions_walk, size: 18),
              Text(tr('${m.minut} min do cilja', '${m.minut} min to destination')),
              if (m.mestEv > 0 || m.polnilnica) ...[SizedBox(width: 6), Icon(Icons.ev_station, size: 18), Text(tr('polnilnica', 'charger'))],
            ]),
            if (m.samoStranke) Padding(padding: const EdgeInsets.only(top: 4), child: Text(tr('Samo za stranke', 'Customers only'), style: t.textTheme.bodyMedium?.copyWith(color: t.colorScheme.error))),
            if (izbrana) ...[
              if (m.kolo) for (final k in m.koraki) Padding(padding: const EdgeInsets.only(top: 4), child: Text('· $k', style: t.textTheme.bodySmall)),
              const SizedBox(height: 10),
              Wrap(spacing: 8, runSpacing: 4, children: [
                FilledButton.icon(onPressed: () => _parkiraj(m), icon: Icon(Icons.local_parking), label: Text(tr('Parkiraj tukaj', 'Park here'))),
                OutlinedButton.icon(onPressed: () => _navigacija(m), icon: Icon(Icons.navigation_outlined), label: Text(tr('Navigacija', 'Navigate'))),
              ]),
            ],
          ]),
        ),
      ),
    );
  }
}

class _P extends StatelessWidget {
  const _P({required this.barva, required this.velikost});
  final Color barva;
  final double velikost;
  @override
  Widget build(BuildContext context) => DecoratedBox(
        decoration: BoxDecoration(color: barva, borderRadius: BorderRadius.circular(velikost / 2), border: Border.all(color: Colors.white, width: 2)),
        child: Center(child: Text('P', style: TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: velikost, height: 1))),
      );
}
