import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import '../jezik.dart';
import '../modeli.dart';
import '../oblika.dart';
import '../stanje.dart';

/// Pot do plačila za aktivno parkiranje. EasyPark svoj vmesnik API ponuja samo pogodbenim partnerjem, zato aplikacija
/// pripravi podatke (območna koda, registrska) in odpre EasyPark ali sporočilo SMS; plačilo vedno potrdi uporabnik.
class Placilo extends StatefulWidget {
  const Placilo(this.stanje, this.seja, {super.key});
  final Stanje stanje;
  final Seja seja;
  @override
  State<Placilo> createState() => _PlaciloState();
}

class _PlaciloState extends State<Placilo> {
  static const _kanal = MethodChannel('parkiranje/easypark');
  static const _stevilka = '+38631209020';
  int _ur = 1;
  Stanje get s => widget.stanje;
  Seja get x => widget.seja;

  Future<void> _easypark(String koda) async {
    await Clipboard.setData(ClipboardData(text: koda));
    var odprto = false;
    try {
      odprto = await _kanal.invokeMethod<bool>('odpri') ?? false;
    } on Exception {
      odprto = false;
    }
    if (odprto) return;
    final u = Uri.parse('https://play.google.com/store/apps/details?id=net.easypark.android');
    if (!await launchUrl(u, mode: LaunchMode.externalApplication)) s.sporocila.add(tr('Aplikacije EasyPark ni mogoče odpreti.', 'EasyPark can’t be opened.'));
  }

  Future<void> _sms(String besedilo) async {
    final u = Uri.parse('sms:$_stevilka?body=${Uri.encodeComponent(besedilo)}');
    try {
      if (await launchUrl(u)) return;
    } on PlatformException {
      // pade na sporočilo spodaj
    }
    s.sporocila.add(tr('Sporočila SMS na tej napravi ni mogoče odpreti.', 'SMS can’t be opened on this device.'));
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context), b = t.colorScheme, koda = obmocnaKoda(x.parkirisceId), zdaj = DateTime.now();
    Widget okvir(List<Widget> otroci) => Card(
          elevation: 0,
          margin: const EdgeInsets.only(bottom: 20),
          color: b.surfaceContainerHigh,
          child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, spacing: 12, children: otroci)),
        );
    Widget vrstica(IconData i, String v) => Row(spacing: 12, children: [Icon(i), Expanded(child: Text(v))]);

    if (x.cenaNaUro == 0) return okvir([vrstica(Icons.info_outline, tr('Po podatkih OpenStreetMap je parkiranje brezplačno. Preveri oznake na kraju.', 'OpenStreetMap lists this place as free. Check the signs there.'))]);
    if (!x.cenaZnana) return okvir([vrstica(Icons.help_outline, tr('Cene tega parkirišča ne poznamo, zato je ne računamo. Preveri oznake na kraju.', 'We don’t know the price here, so we don’t calculate it. Check the signs there.'))]);
    if (koda == null) return okvir([vrstica(Icons.payments_outlined, tr('Parkirnino plačaš na samem parkirišču.', 'You pay at the car park itself.'))]);
    if (s.placane.contains(x.id)) {
      return okvir([
        Row(spacing: 12, children: [
          Icon(Icons.check_circle, color: b.primary),
          Expanded(child: Text(tr('Označeno kot plačano', 'Marked as paid'), style: t.textTheme.titleSmall)),
          TextButton(onPressed: () => s.oznaciPlacano(x.id, false), child: Text(tr('Podaljšaj', 'Extend'))),
        ]),
      ]);
    }
    if (!placljivoZdaj(zdaj, x.placljivost)) {
      final od = placljivoOd(zdaj, x.placljivost);
      return okvir([
        vrstica(Icons.money_off, od == null ? tr('Danes ni več treba plačati.', 'Nothing more to pay today.') : tr('Zdaj je brezplačno. Plačaš od ${ura(od)}.', 'Free right now. You pay from ${ura(od)}.')),
      ]);
    }
    final brezplacnoDo = x.zacetek.add(Duration(minutes: brezplacnoMin(x.placljivost)));
    final sms = smsZaPlacilo(koda, x.registrska, _ur);
    final cena = placljiveUre(zdaj, zdaj.add(Duration(hours: _ur)), x.placljivost) * x.cenaNaUro;
    return okvir([
      Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(tr('Plačaj parkirnino', 'Pay for parking'), style: t.textTheme.titleMedium),
            Text(tr('Območna koda', 'Area code'), style: t.textTheme.bodySmall),
          ]),
        ),
        Text(koda, style: t.textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w700)),
      ]),
      if (zdaj.isBefore(brezplacnoDo))
        vrstica(Icons.timer_outlined, tr('Do ${ura(brezplacnoDo)} je brezplačno. Če ostaneš dlje, plačaj prej.', 'Free until ${ura(brezplacnoDo)}. If you stay longer, pay before then.')),
      FilledButton.icon(onPressed: () => _easypark(koda), icon: const Icon(Icons.open_in_new), label: Text(tr('Odpri EasyPark', 'Open EasyPark'))),
      Row(children: [
        Expanded(child: Text(tr('Ali s sporočilom SMS', 'Or by SMS'), style: t.textTheme.titleSmall)),
        IconButton(tooltip: tr('Ura manj', 'One hour less'), onPressed: _ur > 1 ? () => setState(() => _ur--) : null, icon: const Icon(Icons.remove)),
        Text('$_ur h', style: t.textTheme.titleMedium),
        IconButton(tooltip: tr('Ura več', 'One hour more'), onPressed: _ur < 12 ? () => setState(() => _ur++) : null, icon: const Icon(Icons.add)),
      ]),
      OutlinedButton.icon(onPressed: () => _sms(sms), icon: const Icon(Icons.sms_outlined), label: Text('$sms  ·  ${tr('okoli', 'about')} ${eur(cena)}')),
      Text(
        tr('Kodo preveri na tabli ob cesti. SMS pošlješ sam; plačilo velja šele, ko dobiš potrditveni SMS.',
            'Check the code on the street sign. You send the SMS yourself; payment is valid only once you get the confirmation SMS.'),
        style: t.textTheme.bodySmall,
      ),
      TextButton(onPressed: () => s.oznaciPlacano(x.id, true), child: Text(tr('Plačal sem', 'I’ve paid'))),
    ]);
  }
}
