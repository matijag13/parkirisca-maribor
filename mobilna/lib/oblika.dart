import 'package:intl/intl.dart';
import 'jezik.dart';

String eur(double v) => '${v.toStringAsFixed(2).replaceAll('.', ',')} €';

String trajanje(Duration d) {
  final h = d.inHours, m = d.inMinutes % 60;
  return h > 0 ? '$h h $m min' : '$m min';
}

String ura(DateTime t) => DateFormat('HH:mm').format(t);

String dan(DateTime t) {
  final z = DateTime.now();
  final razlika = DateTime(t.year, t.month, t.day).difference(DateTime(z.year, z.month, z.day)).inHours;
  if (razlika == 0) return tr('danes', 'today');
  if (razlika >= 23 && razlika <= 25) return tr('jutri', 'tomorrow');
  return DateFormat('d. M.').format(t);
}

String cenaNaUro(double cena, bool znana) => !znana ? tr('cena ni znana', 'price unknown') : (cena == 0 ? tr('brezplačno', 'free') : '${eur(cena)}/h');
