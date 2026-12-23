import 'package:material_ui/material_ui.dart';

import '../oblika.dart';
import '../stanje.dart';
import '../jezik.dart';

enum _Filter { vsa, marprom, brezplacna, polnilnica }

class ZaslonMesta extends StatefulWidget {
  const ZaslonMesta(this.stanje, {super.key});
  final Stanje stanje;
  @override
  State<ZaslonMesta> createState() => _ZaslonMestaState();
}

class _ZaslonMestaState extends State<ZaslonMesta> {
  String _q = '';
  _Filter _f = _Filter.marprom;
  Stanje get s => widget.stanje;

  static Map<_Filter, String> get _imena => {_Filter.marprom: 'Marprom', _Filter.vsa: tr('Vsa', 'All'), _Filter.brezplacna: tr('Brezplačna', 'Free'), _Filter.polnilnica: tr('S polnilnico', 'With charger')};

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context), q = _q.toLowerCase();
    final z = s.parkirisca.where((p) => p.ime.toLowerCase().contains(q)).where((p) => switch (_f) {
          _Filter.vsa => true,
          _Filter.marprom => p.marprom,
          _Filter.brezplacna => p.cenaZnana && p.cenaNaUro == 0,
          _Filter.polnilnica => p.mestEv > 0,
        }).toList();
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
        child: TextField(onChanged: (v) => setState(() => _q = v), decoration: InputDecoration(hintText: tr('Išči po imenu', 'Search by name'), prefixIcon: Icon(Icons.search))),
      ),
      SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
        child: Row(spacing: 8, children: [for (final e in _imena.entries) ChoiceChip(label: Text(e.value), selected: _f == e.key, onSelected: (_) => setState(() => _f = e.key))]),
      ),
      Expanded(
        child: RefreshIndicator(
          onRefresh: s.osvezi,
          child: z.isEmpty
              ? ListView(padding: EdgeInsets.all(32), children: [Text(s.parkirisca.isEmpty ? tr('Parkirišča se še niso naložila.', 'Parking places have not loaded yet.') : tr('Ni parkirišč s tem filtrom.', 'No places match this filter.'), textAlign: TextAlign.center)])
              : ListView.builder(
                  itemCount: z.length,
                  itemBuilder: (context, i) {
                    final p = z[i], n = s.zasedenost[p.id] ?? 0;
                    return ListTile(
                      title: Text(imeP(p.ime)),
                      subtitle: Text([
                        if (p.mest != null) tr('${p.mest} mest', '${p.mest} spaces'),
                        if (p.mestEv > 0) tr('${p.mestEv} za električna vozila', '${p.mestEv} for electric cars'),
                        if (n > 0) tr('zdaj parkira $n iz aplikacije', '$n parked now with this app'),
                        if (p.mest == null && p.mestEv == 0 && n == 0) p.marprom ? tr('ob cesti', 'on street') : tr('vir: OpenStreetMap', 'source: OpenStreetMap'),
                      ].join('  ·  ')),
                      trailing: Text(cenaNaUro(p.cenaNaUro, p.cenaZnana), style: t.textTheme.titleSmall),
                      onTap: () => s.odpri(1, parkirisce: p),
                    );
                  },
                ),
        ),
      ),
    ]);
  }
}
