import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../modeli.dart';
import '../oblika.dart';
import '../stanje.dart';
import '../jezik.dart';

class ZaslonPomocnik extends StatefulWidget {
  const ZaslonPomocnik(this.stanje, {super.key});
  final Stanje stanje;
  @override
  State<ZaslonPomocnik> createState() => _ZaslonPomocnikState();
}

class _Odgovor {
  _Odgovor(this.vprasanje);
  final String vprasanje;
  String? besedilo, opozorilo, napaka;
  List<(Moznost, String)> izbira = [];
  bool get caka => besedilo == null && napaka == null;
}

class _ZaslonPomocnikState extends State<ZaslonPomocnik> {
  final _vnos = TextEditingController();
  final _drsnik = ScrollController();
  final List<_Odgovor> _pogovor = [];
  Stanje get s => widget.stanje;

  static List<String> get _primeri => [
    tr('Jutri ob 9h grem na Glavni trg za 3 ure', 'Tomorrow at 9 I’m going to Glavni trg for 3 hours'),
    tr('Zdaj parkiram blizu UKC, imam električni avto', 'Parking near UKC now, I have an electric car'),
    tr('V soboto zvečer na Lent, največ 5 minut hoje', 'Saturday evening at Lent, max 5 min walk'),
  ];

  @override
  void dispose() {
    _vnos.dispose();
    _drsnik.dispose();
    super.dispose();
  }

  Future<void> _vprasaj(String b) async {
    b = b.trim();
    if (b.length < 3 || (_pogovor.isNotEmpty && _pogovor.last.caka)) return;
    final o = _Odgovor(b);
    _vnos.clear();
    setState(() => _pogovor.add(o));
    _naDno();
    try {
      final r = await s.api.objavi('/api/asistent', {'besedilo': b}, sekund: 60) as Map<String, dynamic>;
      final m = {for (final x in (r['moznosti'] as List).reversed) (x as Map<String, dynamic>)['parkirisce_id']: Moznost.izJson(x)};
      final z = r['razlaga'] as Map<String, dynamic>?;
      o.opozorilo = z?['opozorilo'] as String?;
      for (final i in (z?['izbira'] as List?) ?? const <dynamic>[]) {
        final x = m[(i as Map)['parkirisce_id']];
        if (x != null) o.izbira.add((x, i['razlog'] as String));
      }
      o.besedilo = z?['povzetek'] as String? ?? tr('Za ta cilj ne najdem parkirišča v izbrani razdalji.', 'I can’t find parking within the chosen distance.');
    } on NapakaApi catch (e) {
      o.napaka = e.sporocilo;
    }
    if (mounted) setState(() {});
    _naDno();
  }

  void _naDno() => WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_drsnik.hasClients) _drsnik.animateTo(_drsnik.position.maxScrollExtent, duration: const Duration(milliseconds: 250), curve: Curves.easeOut);
      });

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context);
    return Column(children: [
      Expanded(
        child: _pogovor.isEmpty
            ? ListView(padding: const EdgeInsets.all(24), children: [
                Text(tr('Povej, kam greš, kdaj in za koliko časa.', 'Say where you’re going, when and for how long.'), style: t.textTheme.headlineSmall),
                const SizedBox(height: 8),
                Text(s.pomocnik ? tr('Številke izračuna aplikacija, pomočnik jih samo razloži.', 'The app does the maths, the assistant only explains it.') : tr('Pomočnik na tem strežniku ni vklopljen (manjka ključ Groq).', 'The assistant is off on this server (no Groq key).'), style: t.textTheme.bodyMedium),
                const SizedBox(height: 20),
                for (final p in _primeri)
                  Padding(padding: const EdgeInsets.only(bottom: 8), child: Align(alignment: Alignment.centerLeft, child: ActionChip(label: Text(p), onPressed: s.pomocnik ? () => _vprasaj(p) : null))),
              ])
            : ListView(controller: _drsnik, padding: const EdgeInsets.all(16), children: [for (final o in _pogovor) _par(context, o)]),
      ),
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 12),
        child: TextField(
          controller: _vnos,
          enabled: s.pomocnik,
          maxLength: 500,
          textInputAction: TextInputAction.send,
          onSubmitted: _vprasaj,
          decoration: InputDecoration(hintText: tr('Npr. jutri ob 9h v službo za 3 ure', 'E.g. tomorrow at 9 to work for 3 hours'), counterText: '', suffixIcon: IconButton(tooltip: tr('Pošlji', 'Send'), icon: Icon(Icons.send), onPressed: () => _vprasaj(_vnos.text))),
        ),
      ),
    ]);
  }

  Widget _par(BuildContext context, _Odgovor o) {
    final t = Theme.of(context), b = t.colorScheme;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Align(
        alignment: Alignment.centerRight,
        child: Container(
          margin: const EdgeInsets.only(left: 48, bottom: 12),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          decoration: BoxDecoration(color: b.secondaryContainer, borderRadius: BorderRadius.circular(18)),
          child: Text(o.vprasanje, style: TextStyle(color: b.onSecondaryContainer)),
        ),
      ),
      if (o.caka) const Align(alignment: Alignment.centerLeft, child: Padding(padding: EdgeInsets.all(8), child: SizedBox.square(dimension: 22, child: CircularProgressIndicator(strokeWidth: 2.5)))),
      if (o.napaka case final n?) Text(n, style: TextStyle(color: b.error)),
      if (o.besedilo case final x?) Text(x, style: t.textTheme.bodyLarge),
      for (final (m, razlog) in o.izbira)
        Card(
          margin: const EdgeInsets.only(top: 10),
          elevation: 0,
          color: b.surfaceContainerHigh,
          clipBehavior: Clip.antiAlias,
          child: ListTile(
            title: Text(imeP(m.ime)),
            subtitle: Text('${m.minut} min${m.kolo ? tr(' z MBajkom', ' by MBajk') : tr(' peš', ' walk')}\n$razlog'),
            isThreeLine: true,
            trailing: Text(m.cenaZnana ? (m.cena == 0 ? tr('Brezplačno', 'Free') : eur(m.cena)) : tr('Cena ni znana', 'Price unknown'), style: t.textTheme.titleSmall),
            onTap: () {
              for (final p in s.parkirisca) {
                if (p.id == m.id) return s.odpri(1, parkirisce: p);
              }
            },
          ),
        ),
      if (o.opozorilo case final x?) Padding(padding: const EdgeInsets.only(top: 10), child: Text(x, style: t.textTheme.bodySmall)),
      const SizedBox(height: 24),
    ]);
  }
}
