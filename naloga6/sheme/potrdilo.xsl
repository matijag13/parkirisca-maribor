<?xml version="1.0" encoding="UTF-8"?>
<!-- Pretvorba XML potrdila o parkiranju v natisljivo HTML stran (XSLT 1.0, izvede jo strežnik z lxml). -->
<xsl:stylesheet version="1.0"
                xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
                xmlns:p="urn:tids:parkiranje-maribor"
                exclude-result-prefixes="p">
  <xsl:output method="html" encoding="UTF-8" indent="yes"/>

  <xsl:template match="/p:potrdilo">
    <html lang="sl">
      <head>
        <meta charset="utf-8"/>
        <title>Potrdilo o parkiranju <xsl:value-of select="@stevilka"/></title>
        <style>
          body { font: 15px/1.5 Georgia, serif; max-width: 520px; margin: 32px auto; padding: 0 16px; color: #111; }
          h1 { font-size: 22px; border-bottom: 2px solid #111; padding-bottom: 6px; }
          table { width: 100%; border-collapse: collapse; }
          td { padding: 6px 0; border-bottom: 1px dotted #999; }
          td:last-child { text-align: right; }
          .znesek td { font-size: 20px; font-weight: bold; border-bottom: 2px solid #111; }
          .opomba { color: #555; font-size: 13px; }
          @media print { button { display: none; } }
        </style>
      </head>
      <body>
        <h1>Potrdilo o parkiranju</h1>
        <p class="opomba">Št. <xsl:value-of select="@stevilka"/> · izdano <xsl:value-of select="translate(substring(@izdano, 1, 16), 'T', ' ')"/></p>
        <table>
          <tr><td>Vozilo</td><td><xsl:value-of select="p:vozilo/@registrska"/></td></tr>
          <tr><td>Parkirišče</td><td><xsl:value-of select="p:parkirisce"/></td></tr>
          <tr><td>Začetek</td><td><xsl:value-of select="translate(p:zacetek, 'T', ' ')"/></td></tr>
          <tr><td>Konec</td><td><xsl:value-of select="translate(p:konec, 'T', ' ')"/></td></tr>
          <tr><td>Trajanje</td>
              <td><xsl:value-of select="floor(p:trajanjeMinut div 60)"/> h <xsl:value-of select="p:trajanjeMinut mod 60"/> min</td></tr>
          <tr><td>Plačljivih ur</td><td><xsl:value-of select="format-number(p:obracun/@placljivihUr, '0.00')"/></td></tr>
          <tr><td>Cena na uro</td><td><xsl:value-of select="format-number(p:obracun/@cenaNaUro, '0.00')"/> €</td></tr>
          <tr class="znesek"><td>Za plačilo</td><td><xsl:value-of select="format-number(p:obracun/@znesek, '0.00')"/> €</td></tr>
        </table>
        <xsl:if test="p:obracun/@znesek = 0 and p:trajanjeMinut &gt; 0">
          <p>Parkiranje je bilo v brezplačnem času.</p>
        </xsl:if>
        <p class="opomba">Obračunal: <xsl:value-of select="p:obracun/@obracunal"/>. Izračun po ceniku parkirišča in času plačljivosti;
          to ni uradni račun upravljavca.</p>
        <button onclick="window.print()">Natisni</button>
      </body>
    </html>
  </xsl:template>
</xsl:stylesheet>
