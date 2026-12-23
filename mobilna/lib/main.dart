import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'racun.dart';
import 'stanje.dart';
import 'zasloni/mesta.dart';
import 'zasloni/nacrt.dart';
import 'zasloni/nastavitve.dart';
import 'zasloni/parkiram.dart';
import 'zasloni/pomocnik.dart';
import 'jezik.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final racun = Racun();
  await racun.zazeni();
  runApp(Aplikacija(Stanje(await SharedPreferences.getInstance(), racun)));
}

ThemeData tema(Brightness b) {
  final barve = ColorScheme.fromSeed(seedColor: const Color(0xFF0B57D0), brightness: b, dynamicSchemeVariant: DynamicSchemeVariant.fidelity);
  return ThemeData(
    colorScheme: barve,
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: barve.surfaceContainerHigh,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none),
    ),
    snackBarTheme: const SnackBarThemeData(behavior: SnackBarBehavior.floating),
  );
}

class Aplikacija extends StatelessWidget {
  const Aplikacija(this.stanje, {super.key});
  final Stanje stanje;

  @override
  Widget build(BuildContext context) => ValueListenableBuilder(valueListenable: stanje.izbraniJezik, builder: (_, _, _) => _aplikacija());

  Widget _aplikacija() => MaterialApp(
        title: 'Parkiranje Maribor',
        debugShowCheckedModeBanner: false,
        theme: tema(Brightness.light),
        darkTheme: tema(Brightness.dark),
        locale: Locale(jezik.name),
        supportedLocales: const [Locale('sl'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: Ogrodje(stanje),
      );
}

class Ogrodje extends StatefulWidget {
  const Ogrodje(this.stanje, {super.key});
  final Stanje stanje;
  @override
  State<Ogrodje> createState() => _OgrodjeState();
}

class _OgrodjeState extends State<Ogrodje> {
  late final AppLifecycleListener _cikel;
  late final StreamSubscription<String> _sporocila;
  Stanje get s => widget.stanje;

  @override
  void initState() {
    super.initState();
    _cikel = AppLifecycleListener(onResume: () => s.vOspredju(true), onPause: () => s.vOspredju(false));
    _sporocila = s.sporocila.stream.listen((b) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(b)));
    });
    s.vOspredju(true);
    if (s.racun.naVoljo) {
      s.racun.obDotiku(() => s.odpri(1));
      s.racun.novFid.listen((_) {
        if (s.obvestila) s.prijaviTelefon().ignore();
      });
    }
    if (!s.nastavljen) WidgetsBinding.instance.addPostFrameCallback((_) => _nastavitve());
  }

  @override
  void dispose() {
    _cikel.dispose();
    _sporocila.cancel();
    super.dispose();
  }

  void _nastavitve() => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => ZaslonNastavitve(s)));

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: s,
        builder: (context, _) {
          final slika = s.racun.uporabnik?.photoURL;
          return Scaffold(
            appBar: AppBar(
              title: Text([tr('Kam greš?', 'Where to?'), tr('Parkiram', 'Parking'), tr('Pomočnik', 'Assistant'), tr('Mesta', 'Places')][s.zavihek]),
              actions: [
                IconButton(
                  tooltip: tr('Nastavitve in račun', 'Settings and account'),
                  onPressed: _nastavitve,
                  icon: slika == null
                      ? const Icon(Icons.account_circle_outlined)
                      : CircleAvatar(radius: 14, foregroundImage: NetworkImage(slika)),
                ),
              ],
              bottom: s.nalaga
                  ? const PreferredSize(preferredSize: Size.fromHeight(2), child: LinearProgressIndicator(minHeight: 2))
                  : null,
            ),
            body: Column(children: [
              if (s.napaka != null || !s.nastavljen) _Pas(s, _nastavitve),
              Expanded(
                child: IndexedStack(index: s.zavihek, children: [
                  ZaslonNacrt(s),
                  ZaslonParkiram(s),
                  ZaslonPomocnik(s),
                  ZaslonMesta(s),
                ]),
              ),
            ]),
            bottomNavigationBar: NavigationBar(
              selectedIndex: s.zavihek,
              onDestinationSelected: s.odpri,
              destinations: [
                NavigationDestination(icon: Icon(Icons.map_outlined), selectedIcon: Icon(Icons.map), label: tr('Načrt', 'Plan')),
                NavigationDestination(
                  icon: Badge(isLabelVisible: s.aktivne.isNotEmpty, child: const Icon(Icons.timer_outlined)),
                  selectedIcon: const Icon(Icons.timer),
                  label: tr('Parkiram', 'Parking'),
                ),
                NavigationDestination(icon: Icon(Icons.chat_outlined), selectedIcon: Icon(Icons.chat), label: tr('Pomočnik', 'Assistant')),
                NavigationDestination(icon: Icon(Icons.local_parking), label: tr('Mesta', 'Places')),
              ],
            ),
          );
        },
      );
}

class _Pas extends StatelessWidget {
  const _Pas(this.s, this.nastavitve);
  final Stanje s;
  final VoidCallback nastavitve;

  @override
  Widget build(BuildContext context) => MaterialBanner(
        leading: const Icon(Icons.cloud_off),
        content: Text(s.napaka ?? tr('Naslov strežnika še ni nastavljen.', 'The server address is not set yet.')),
        actions: [
          if (s.nastavljen) TextButton(onPressed: s.osvezi, child: Text(tr('Poskusi znova', 'Try again'))),
          TextButton(onPressed: nastavitve, child: Text(tr('Nastavitve', 'Settings'))),
        ],
      );
}
