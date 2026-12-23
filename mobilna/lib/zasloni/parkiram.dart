import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../modeli.dart';
import '../oblika.dart';
import '../stanje.dart';
import 'placilo.dart';
import '../jezik.dart';

class ZaslonParkiram extends StatefulWidget {
  const ZaslonParkiram(this.stanje, {super.key});
  final Stanje stanje;
  @override
  State<ZaslonParkiram> createState() => _ZaslonParkiramState();
}

class _ZaslonParkiramState extends State<ZaslonParkiram> {
  late final _tablica = TextEditingController(text: s.registrska);
  late final Timer _ura;
  bool _dela = false;
  String? _koncuje;
  Stanje get s => widget.stanje;

  @override
  void initState() {
    super.initState();
    _ura = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && s.zavihek == 1 && s.aktivne.isNotEmpty) setState(() {});
    });
  }

  @override
  void dispose() {
    _ura.cancel();
    _tablica.dispose();
    super.dispose();
  }

  Future<void> _zacni() async {
    final p = s.izbrano, t = _tablica.text.trim();
    if (p == null) return s.sporocila.add(tr('Najprej izberi parkirišče.', 'Choose a parking place first.'));
    if (t.length < 3) return s.sporocila.add(tr('Vpiši registrsko številko.', 'Enter the licence plate.'));
    FocusScope.of(context).unfocus();
    setState(() => _dela = true);
    try {
      await s.zacni(p.id, t);
      s.izbrano = null;
    } on NapakaApi catch (e) {
      s.sporocila.add(e.sporocilo);
    } finally {
      if (mounted) setState(() => _dela = false);
    }
  }

  Future<void> _koncaj(Seja x) async {
    final da = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(tr('Končam parkiranje?', 'End parking?')),
        content: Text([
          '${imeP(x.parkirisce)}\n${x.registrska}, ${tr('od', 'since')} ${ura(x.zacetek)}',
          if (obmocnaKoda(x.parkirisceId) != null) tr('Če si plačal v aplikaciji EasyPark, parkiranje ustavi tudi tam.', 'If you paid in the EasyPark app, stop parking there too.'),
        ].join('\n\n')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: Text(tr('Še parkiram', 'Keep parking'))),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(tr('Končaj', 'End'))),
        ],
      ),
    );
    if (da != true || !mounted) return;
    setState(() => _koncuje = x.id);
    try {
      await s.koncaj(x);
      final k = s.seje.where((y) => y.id == x.id && y.obracunana).firstOrNull;
      if (!mounted) return;
      k == null ? s.sporocila.add(tr('Obračun še poteka; potrdilo se bo pojavilo v zgodovini.', 'Still calculating; the summary will appear in History.')) : prikaziPotrdilo(context, k);
    } on NapakaApi catch (e) {
      s.sporocila.add(e.sporocilo);
    } finally {
      if (mounted) setState(() => _koncuje = null);
    }
  }

  Future<void> _izberi() async {
    final p = await showSearch<Parkirisce?>(context: context, delegate: _Iskanje(s.parkirisca));
    if (p != null) s.odpri(1, parkirisce: p);
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context), koncane = s.seje.where((x) => !x.aktivna).toList();
    return RefreshIndicator(
      onRefresh: s.osvezi,
      child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: [
        for (final x in s.aktivne) ...[_aktivna(context, x), Placilo(s, x)],
        _nova(context),
        if (koncane.isNotEmpty) ...[
          Padding(padding: EdgeInsets.fromLTRB(4, 24, 4, 4), child: Text(tr('Zgodovina', 'History'), style: t.textTheme.titleMedium)),
          for (final x in koncane)
            ListTile(
              contentPadding: const EdgeInsets.symmetric(horizontal: 4),
              leading: Icon(x.obracunana ? Icons.receipt_long_outlined : Icons.hourglass_empty),
              title: Text(imeP(x.parkirisce)),
              subtitle: Text(tr('${x.registrska}  ·  ${dan(x.zacetek)} ob ${ura(x.zacetek)}', '${x.registrska}  ·  ${dan(x.zacetek)} at ${ura(x.zacetek)}')),
              trailing: Text(x.obracunana ? _cena(x) : tr('v obračunu', 'calculating'), style: t.textTheme.titleMedium),
              onTap: x.obracunana ? () => prikaziPotrdilo(context, x) : null,
            ),
        ],
      ]),
    );
  }

  Widget _aktivna(BuildContext context, Seja x) {
    final t = Theme.of(context), b = t.colorScheme, zdaj = DateTime.now();
    final d = zdaj.isAfter(x.zacetek) ? zdaj.difference(x.zacetek) : Duration.zero;
    String dve(int v) => v.toString().padLeft(2, '0');
    final barva = b.onPrimary;
    return Card(
      color: b.primary,
      margin: const EdgeInsets.only(bottom: 8),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(imeP(x.parkirisce), style: t.textTheme.titleLarge?.copyWith(color: barva)),
          Text(tr('${x.registrska}, od ${ura(x.zacetek)}', '${x.registrska}, since ${ura(x.zacetek)}'), style: t.textTheme.bodyMedium?.copyWith(color: barva)),
          const SizedBox(height: 14),
          Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Expanded(
              child: FittedBox(
                alignment: Alignment.centerLeft,
                fit: BoxFit.scaleDown,
                child: Text('${dve(d.inHours)}:${dve(d.inMinutes % 60)}:${dve(d.inSeconds % 60)}',
                    style: t.textTheme.displayMedium?.copyWith(color: barva, fontFeatures: const [FontFeature.tabularFigures()])),
              ),
            ),
            const SizedBox(width: 12),
            Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
              Text(x.cenaZnana ? eur(x.sprotnaCena(zdaj)) : '?', style: t.textTheme.headlineSmall?.copyWith(color: barva, fontWeight: FontWeight.w700)),
              Text(x.cenaZnana ? tr('do zdaj', 'so far') : tr('cena ni znana', 'price unknown'), style: t.textTheme.bodySmall?.copyWith(color: barva)),
            ]),
          ]),
          const SizedBox(height: 16),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              style: FilledButton.styleFrom(backgroundColor: b.onPrimary, foregroundColor: b.primary, minimumSize: const Size.fromHeight(48)),
              onPressed: _koncuje != null ? null : () => _koncaj(x),
              child: Text(_koncuje == x.id ? tr('Obračunavam …', 'Calculating …') : tr('Končaj parkiranje', 'End parking')),
            ),
          ),
        ]),
      ),
    );
  }

  Widget _nova(BuildContext context) {
    final p = s.izbrano, t = Theme.of(context);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, spacing: 12, children: [
      Text(s.aktivne.isEmpty ? tr('Začni parkiranje', 'Start parking') : tr('Še eno vozilo', 'Another vehicle'), style: t.textTheme.titleMedium),
      Material(
        color: t.colorScheme.surfaceContainerHigh,
        borderRadius: BorderRadius.circular(14),
        clipBehavior: Clip.antiAlias,
        child: ListTile(
          leading: const Icon(Icons.local_parking),
          title: Text(p != null ? imeP(p.ime) : tr('Izberi parkirišče', 'Choose a parking place')),
          subtitle: p == null ? null : Text(cenaNaUro(p.cenaNaUro, p.cenaZnana)),
          trailing: const Icon(Icons.chevron_right),
          onTap: _izberi,
        ),
      ),
      TextField(
        controller: _tablica,
        textCapitalization: TextCapitalization.characters,
        maxLength: 12,
        decoration: InputDecoration(labelText: tr('Registrska številka', 'Licence plate'), hintText: 'MB AB 123', prefixIcon: Icon(Icons.directions_car_outlined), counterText: ''),
      ),
      FilledButton(
        style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(50)),
        onPressed: _dela ? null : _zacni,
        child: Text(_dela ? tr('Začenjam …', 'Starting …') : tr('Začni parkiranje', 'Start parking')),
      ),
      Text(tr('Aplikacija meri čas in ceno ter te pripelje do plačila. Plačaš v EasyPark, s SMS ali na parkirišču.', 'The app tracks time and cost and takes you to payment. You pay in EasyPark, by SMS or at the car park.'), style: t.textTheme.bodySmall, textAlign: TextAlign.center),
    ]);
  }
}

String _cena(Seja x) => x.cenaZnana ? eur(x.cena!) : tr('Cena ni znana', 'Price unknown');

void prikaziPotrdilo(BuildContext context, Seja x) => showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (c) {
        final t = Theme.of(c);
        Widget v(String a, String b) => Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Expanded(child: Text(a, style: t.textTheme.bodyMedium)),
              Expanded(flex: 2, child: Text(b, textAlign: TextAlign.end, style: t.textTheme.bodyLarge)),
            ]));
        return SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(24, 0, 24, 24),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Text(tr('Obračun parkiranja', 'Parking summary'), style: t.textTheme.titleLarge, textAlign: TextAlign.center),
              const SizedBox(height: 8),
              Text(_cena(x), style: t.textTheme.displaySmall?.copyWith(fontWeight: FontWeight.w700), textAlign: TextAlign.center),
              const Divider(height: 32),
              v(tr('Parkirišče', 'Place'), imeP(x.parkirisce)),
              v(tr('Vozilo', 'Vehicle'), x.registrska),
              v(tr('Začetek', 'Start'), tr('${dan(x.zacetek)} ob ${ura(x.zacetek)}', '${dan(x.zacetek)} at ${ura(x.zacetek)}')),
              if (x.konec case final k?) v(tr('Konec', 'End'), tr('${dan(k)} ob ${ura(k)}', '${dan(k)} at ${ura(k)}')),
              v(tr('Trajanje', 'Duration'), trajanje(Duration(minutes: x.trajanjeMin ?? 0))),
              if (x.cenaZnana) v(tr('Plačljivo', 'Payable'), trajanje(Duration(minutes: ((x.placljivihUr ?? 0) * 60).round()))),
              if (x.cenaZnana) v(tr('Cena na uro', 'Price per hour'), eur(x.cenaNaUro)),
              const SizedBox(height: 8),
              Text(tr('Informativni izračun, ni račun.', 'Estimate for information, not a receipt.'), style: t.textTheme.bodySmall, textAlign: TextAlign.center),
            ]),
          ),
        );
      },
    );

class _Iskanje extends SearchDelegate<Parkirisce?> {
  _Iskanje(this.vsa) : super(searchFieldLabel: tr('Ime parkirišča', 'Parking place name'));
  final List<Parkirisce> vsa;

  @override
  List<Widget> buildActions(BuildContext context) => [if (query.isNotEmpty) IconButton(tooltip: tr('Počisti', 'Clear'), onPressed: () => query = '', icon: Icon(Icons.clear))];
  @override
  Widget buildLeading(BuildContext context) => BackButton(onPressed: () => close(context, null));
  @override
  Widget buildResults(BuildContext context) => buildSuggestions(context);
  @override
  Widget buildSuggestions(BuildContext context) {
    final q = query.toLowerCase();
    final z = vsa.where((p) => p.ime.toLowerCase().contains(q)).toList();
    return ListView.builder(
      itemCount: z.length,
      itemBuilder: (_, i) => ListTile(leading: const Icon(Icons.local_parking), title: Text(imeP(z[i].ime)), subtitle: Text(cenaNaUro(z[i].cenaNaUro, z[i].cenaZnana)), onTap: () => close(context, z[i])),
    );
  }
}
