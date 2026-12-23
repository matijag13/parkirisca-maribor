/// Slovenščina in angleščina. Prevod stoji ob izvirniku, zato nobeno besedilo ne more ostati brez prevoda.
enum Jezik { sl, en }

Jezik jezik = Jezik.sl;

String tr(String sl, String en) => jezik == Jezik.en ? en : sl;

/// Imena parkirišč pridejo s strežnika v slovenščini; prevede se samo opis v oklepaju.
String imeP(String ime) => jezik == Jezik.sl ? ime : ime.replaceFirst('(bela cona', '(white zone').replaceFirst('(pod Pohorjem)', '(below Pohorje)');
