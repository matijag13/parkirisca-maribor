import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../stanje.dart';
import '../jezik.dart';

class ZaslonNastavitve extends StatefulWidget {
  const ZaslonNastavitve(this.stanje, {super.key});
  final Stanje stanje;
  @override
  State<ZaslonNastavitve> createState() => _ZaslonNastavitveState();
}

class _ZaslonNastavitveState extends State<ZaslonNastavitve> {
  late final _naslov = TextEditingController(text: s.api.streznik);
  bool _dela = false;
  String? _napaka;
  Stanje get s => widget.stanje;

  @override
  void dispose() {
    _naslov.dispose();
    super.dispose();
  }

  Future<void> _delaj(Future<String?> Function() delo) async {
    setState(() => _dela = true);
    String? b;
    try {
      b = await delo();
    } on NapakaApi catch (e) {
      b = e.sporocilo;
    } on Exception {
      b = tr('Ni uspelo. Preveri povezavo in poskusi znova.', 'That didn’t work. Check your connection and try again.');
    }
    if (!mounted) return;
    setState(() => _dela = false);
    if (b != null) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(b)));
  }

  Future<void> _povezi() async {
    setState(() { _dela = true; _napaka = null; });
    try {
      await s.nastaviStreznik(_naslov.text);
      _naslov.text = s.api.streznik;
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tr('Povezano s strežnikom.', 'Connected to the server.'))));
    } on NapakaApi catch (e) {
      _napaka = e.sporocilo;
    }
    if (mounted) setState(() => _dela = false);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: Text(tr('Nastavitve', 'Settings'))),
        body: ListenableBuilder(
          listenable: s,
          builder: (context, _) {
            final t = Theme.of(context), u = s.racun.uporabnik;
            Widget naslov(String b) => Padding(padding: const EdgeInsets.fromLTRB(16, 24, 16, 8), child: Text(b, style: t.textTheme.titleSmall?.copyWith(color: t.colorScheme.primary)));
            return ListView(padding: const EdgeInsets.only(bottom: 32), children: [
              naslov(tr('Račun', 'Account')),
              if (!s.racun.naVoljo)
                ListTile(leading: Icon(Icons.person_off_outlined), title: Text(tr('Prijava ni na voljo', 'Sign-in is not available')), subtitle: Text(tr('Seje so shranjene pod to napravo.', 'Your parking history is tied to this device.')))
              else if (u == null)
                ListTile(
                  leading: const Icon(Icons.login),
                  title: Text(tr('Prijava z Googlom', 'Sign in with Google')),
                  subtitle: Text(tr('Svoje seje vidiš na vseh napravah.', 'See your parking history on all devices.')),
                  enabled: !_dela,
                  onTap: () => _delaj(() async => await s.racun.prijava() ? tr('Prijava je uspela.', 'You’re signed in.') : null),
                )
              else
                ListTile(
                  leading: CircleAvatar(foregroundImage: u.photoURL == null ? null : NetworkImage(u.photoURL!), child: const Icon(Icons.person)),
                  title: Text(u.displayName ?? tr('Prijavljen uporabnik', 'Signed-in user')),
                  subtitle: Text(u.email ?? ''),
                  trailing: TextButton(onPressed: _dela ? null : () => _delaj(() async { await s.racun.odjava(); return null; }), child: Text(tr('Odjava', 'Sign out'))),
                ),
              if (s.racun.naVoljo)
                SwitchListTile(
                  secondary: const Icon(Icons.notifications_outlined),
                  title: Text(tr('Obvestilo ob obračunu', 'Notify me when parking is calculated')),
                  subtitle: Text(tr('Tudi ko je aplikacija zaprta.', 'Even when the app is closed.')),
                  value: s.obvestila,
                  onChanged: _dela ? null : (v) => _delaj(() async { await s.nastaviObvestila(v); return null; }),
                ),
              naslov('Jezik / Language'),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: SegmentedButton<Jezik>(
                  segments: const [ButtonSegment(value: Jezik.sl, label: Text('Slovenščina')), ButtonSegment(value: Jezik.en, label: Text('English'))],
                  selected: {jezik},
                  onSelectionChanged: (v) => s.nastaviJezik(v.first),
                ),
              ),
              naslov(tr('Načrtovanje', 'Planning')),
              ListTile(
                leading: const Icon(Icons.directions_walk),
                title: Text(tr('Največ ${s.maxHoje} min hoje', 'At most ${s.maxHoje} min walk')),
                subtitle: Slider(min: 5, max: 30, divisions: 5, value: s.maxHoje.clamp(5, 30).toDouble(), label: '${s.maxHoje} min', onChanged: (v) => s.shraniNacin(maxHoje: v.round())),
              ),
              naslov(tr('Strežnik', 'Server')),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, spacing: 12, children: [
                  TextField(
                    controller: _naslov,
                    keyboardType: TextInputType.url,
                    autocorrect: false,
                    onSubmitted: (_) => _povezi(),
                    decoration: InputDecoration(labelText: tr('Naslov strežnika', 'Server address'), hintText: '192.168.1.20:8000', errorText: _napaka, errorMaxLines: 3),
                  ),
                  FilledButton.tonal(onPressed: _dela ? null : _povezi, child: Text(_dela ? tr('Preverjam …', 'Checking …') : tr('Poveži', 'Connect'))),
                  Text(tr('Za preizkus na računalniku zaženi  py zazeni.py --omrezje  in vpiši naslov, ki ga izpiše. Telefon mora biti v istem omrežju Wi-Fi.', 'To test with your computer, run  py zazeni.py --omrezje  and enter the address it prints. The phone must be on the same Wi-Fi.'), style: t.textTheme.bodySmall),
                ]),
              ),
            ]);
          },
        ),
      );
}
