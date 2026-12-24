"""Aufkleber mit QPainter zeichnen: Vorschau (QImage), PDF (QPdfWriter), Drucker (QPrinter).

Kein Chromium nötig, läuft genauso unter Windows. Alle Maße in mm; Schriftgrößen in pt.
Gezeichnet wird in Gerätepixeln (mm * dpi / 25,4), Schriften in pt werden vom Gerät
(PDF, Drucker, QImage mit gesetzter Auflösung) richtig umgerechnet.
"""
from __future__ import annotations
import html
import re
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QImageReader, QPageLayout, QPageSize,
                           QPainter, QPainterPath, QPdfWriter, QPen, QTextDocument)
from PySide6.QtSvg import QSvgRenderer

from .grafiken import BILDER
from .modell import Karte, Layout

A4_B, A4_H = 210.0, 297.0
SCHRIFTEN = ["Noto Sans", "DejaVu Sans", "Segoe UI", "Arial", "Helvetica"]
NBSP = "\u00a0"
SHY = "\u00ad"     # weiche Trennstelle


# ---------------------------------------------------------------- Hilfen
def _font(pt: float, gewicht=QFont.Normal, kursiv=False) -> QFont:
    f = QFont()
    f.setFamilies(SCHRIFTEN)
    f.setPointSizeF(pt)
    f.setWeight(gewicht)
    f.setItalic(kursiv)
    f.setHintingPreference(QFont.PreferNoHinting)   # gleiche Umbrüche in Vorschau und PDF
    return f


def hinweis_zusammenhalten(t: str) -> str:
    """Umbruch nur zwischen den Angaben (·) und vor „(oder …)“, nie mitten in „Ordner 11“."""
    if not t.startswith("Modus"):
        return t
    teile = [x.replace(" ", NBSP) for x in t.replace(" (", " · (").split(" · ")]
    return " · ".join(teile).replace(" · (", " (")


def cover_pfad(karte: Karte, cover_ordner: Path | None) -> Path | None:
    if not karte.cover:
        return None
    p = Path(karte.cover).expanduser()
    if not p.is_absolute() and cover_ordner:
        p = Path(cover_ordner) / karte.cover
    return p if p.is_file() else None


@lru_cache(maxsize=256)
def _bild_laden(pfad: str, mtime: float, kante: int) -> QImage:
    """Bild laden und auf höchstens `kante` Pixel (kürzere Seite) verkleinern."""
    r = QImageReader(pfad)
    r.setAutoTransform(True)
    g = r.size()
    if g.isValid() and min(g.width(), g.height()) > kante:
        f = kante / min(g.width(), g.height())
        r.setScaledSize(g * f)
    return r.read()


def bild(pfad: Path, kante: int = 700) -> QImage:
    try:
        return _bild_laden(str(pfad), pfad.stat().st_mtime, kante)
    except OSError:
        return QImage()


def _svg_fuer_qt(text: str) -> str:
    """Qt-SVG kennt keine 8-stelligen Farben (#rrggbbaa) -> Farbe + *-opacity."""
    def ersetzen(m):
        a = int(m.group(3), 16) / 255
        return f'{m.group(1)}="#{m.group(2)}" {m.group(1)}-opacity="{a:.2f}"'
    return re.sub(r'(fill|stroke)="#([0-9a-fA-F]{6})([0-9a-fA-F]{2})"', ersetzen, text)


@lru_cache(maxsize=32)
def _svg(name: str) -> QSvgRenderer | None:
    f = BILDER.get(name)
    if not f:
        return None
    r = QSvgRenderer(QByteArray(_svg_fuer_qt(f()).encode("utf-8")))
    return r if r.isValid() else None


@lru_cache(maxsize=64)
def symbol_bild(name: str, px: int = 64) -> QImage:
    """Symbol als Bild. Auch fürs PDF als Bild (900 px ≈ 430 dpi), weil das PDF von Qt
    halbtransparente Verläufe nicht sauber wiedergibt."""
    img = QImage(px, px, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    r = _svg(name)
    if r:
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        r.render(p, QRectF(0, 0, px, px)); p.end()
    return img


def _wort_teile(text: str) -> list[str]:
    """Stücke, die nicht weiter umbrochen werden können (Wörter, an weichen Trennstellen geteilt)."""
    teile = []
    for wort in text.split():
        stuecke = wort.split(SHY)
        teile += [x + "-" for x in stuecke[:-1]] + [stuecke[-1]]
    return [t for t in teile if t]


def titel_schrift(p: QPainter, text: str, breite: float, max_hoehe: float,
                  gross: float = 11.5, klein: float = 7.0) -> QFont:
    """Größte Titelschrift (pt), bei der kein Wort übersteht und der Titel in max_hoehe passt."""
    pt = gross
    while True:
        f = _font(pt, QFont.ExtraBold)
        fm = QFontMetricsF(f, p.device())
        passt = all(fm.horizontalAdvance(w) <= breite for w in _wort_teile(text))
        if (passt and _hoehe(p, breite, text, f) <= max_hoehe) or pt <= klein:
            return f
        pt -= 0.5


def _cover_rechteck(img_b: float, img_h: float, ziel: QRectF) -> QRectF:
    """Quell-Ausschnitt wie CSS background-size: cover, mittig."""
    s = max(ziel.width() / img_b, ziel.height() / img_h)
    qw, qh = ziel.width() / s, ziel.height() / s
    return QRectF((img_b - qw) / 2, (img_h - qh) / 2, qw, qh)


def _text(p: QPainter, rect: QRectF, text: str, font: QFont, farbe, flags=Qt.AlignLeft | Qt.AlignTop) -> float:
    """Text mit Umbruch zeichnen, gibt die benutzte Höhe (px) zurück."""
    if not text:
        return 0.0
    p.setFont(font)
    p.setPen(QColor(farbe))
    fl = int(flags) | int(Qt.TextWordWrap)
    br = p.boundingRect(rect, fl, text)
    p.drawText(rect, fl, text)
    return br.height()


def _hoehe(p: QPainter, breite: float, text: str, font: QFont) -> float:
    if not text:
        return 0.0
    p.setFont(font)
    return p.boundingRect(QRectF(0, 0, breite, 1e6), int(Qt.AlignLeft | Qt.TextWordWrap), text).height()


# ---------------------------------------------------------------- ein Aufkleber
def zeichne_aufkleber(p: QPainter, x_mm: float, y_mm: float, karte: Karte, layout: Layout,
                      widmung: str, cover_ordner: Path | None, dpi: float) -> None:
    """Einen Aufkleber mit linker oberer Ecke (x_mm, y_mm) zeichnen."""
    def mm(v):
        return v * dpi / 25.4

    B, H = layout.breite, layout.hoehe
    farbe = QColor(karte.farbe or "#1f6fb2")
    aussen = QRectF(mm(x_mm), mm(y_mm), mm(B), mm(H))
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    form = QPainterPath()
    form.addRoundedRect(aussen, mm(layout.ecken), mm(layout.ecken))
    p.fillPath(form, QColor("white"))
    p.setClipPath(form)

    # links: quadratisches Bild (Cover, sonst Symbol)
    kante = min(H, B * 0.65)
    bildrect = QRectF(aussen.left(), aussen.top(), mm(kante), mm(H))
    cp = cover_pfad(karte, cover_ordner)
    gezeichnet = False
    if cp:
        img = bild(cp)
        if not img.isNull():
            p.drawImage(bildrect, img, _cover_rechteck(img.width(), img.height(), bildrect))
            gezeichnet = True
    if not gezeichnet:
        sym = symbol_bild(karte.symbol, 900) if karte.symbol in BILDER else None
        if sym is not None:
            p.drawImage(bildrect, sym, _cover_rechteck(sym.width(), sym.height(), bildrect))
        else:
            p.fillRect(bildrect, farbe.lighter(170))
            _text(p, bildrect, karte.titel.replace("\u00ad", "")[:1].upper(), _font(40, QFont.Black), farbe,
                  Qt.AlignCenter)

    # Farbbalken
    balken = mm(1.6)
    p.fillRect(QRectF(bildrect.right(), aussen.top(), balken, aussen.height()), farbe)

    # rechte Spalte
    links = bildrect.right() + balken + mm(2.8)
    sp = QRectF(links, aussen.top() + mm(3.0), aussen.right() - mm(2.6) - links,
                aussen.height() - mm(3.0) - mm(2.4))
    # unten zuerst messen: Widmung + Anlern-Hinweis
    hinweis = hinweis_zusammenhalten(karte.anlern_hinweis())
    f_h = _font(5.9)
    hh = _hoehe(p, sp.width(), hinweis, f_h)
    f_w = _font(7.6, QFont.Bold, kursiv=True)
    wtext = widmung if (widmung and layout.widmung_zeigen) else ""
    wh = _hoehe(p, sp.width(), wtext, f_w)
    unten_h = hh + wh + (mm(0.8) if hh and wh else 0)

    # oben: Oberzeile, Titel (Größe passt sich an), Zusatz
    y = sp.top()
    f_oben = _font(6.2, QFont.Bold)
    f_oben.setLetterSpacing(QFont.PercentageSpacing, 103)
    f_oben.setCapitalization(QFont.AllUppercase)
    y += _text(p, QRectF(sp.left(), y, sp.width(), sp.bottom() - y), karte.oberzeile, f_oben, farbe)
    f_z = _font(7.0)
    zh = _hoehe(p, sp.width(), karte.zusatz, f_z)
    if karte.titel:
        y += mm(1.6) if karte.oberzeile else 0
        platz = sp.bottom() - unten_h - mm(1.6) - y - (zh + mm(1.6) if zh else 0)
        f_t = titel_schrift(p, karte.titel, sp.width(), platz)
        y += _text(p, QRectF(sp.left(), y, sp.width(), sp.bottom() - y), karte.titel, f_t, "#1d1d1d")
    if karte.zusatz:
        y += mm(1.6)
        _text(p, QRectF(sp.left(), y, sp.width(), sp.bottom() - y), karte.zusatz, f_z, "#444444")

    _text(p, QRectF(sp.left(), sp.bottom() - hh, sp.width(), hh + 2), hinweis, f_h, "#999999")
    if wtext:
        u = sp.bottom() - hh - (mm(0.8) if hh else 0)
        _text(p, QRectF(sp.left(), u - wh, sp.width(), wh + 2), wtext, f_w, farbe)

    p.setClipping(False)
    if layout.schnittlinie:
        stift = QPen(QColor("#999999"), mm(0.2))
        stift.setStyle(Qt.DashLine)
        p.setPen(stift); p.setBrush(Qt.NoBrush)
        p.drawPath(form)
    p.restore()


# ---------------------------------------------------------------- Seiten
def verteilen(karten: list[Karte], layout: Layout, start: int = 1) -> list[list[tuple[int, Karte]]]:
    """Karten auf Seiten verteilen. start = erster freier Platz (1-basiert) auf der ersten Seite.
    Ergebnis: pro Seite eine Liste (Platz 0-basiert, Karte)."""
    n = layout.pro_seite
    start = min(max(1, start), n)
    seiten: list[list[tuple[int, Karte]]] = []
    platz = start - 1
    aktuell: list[tuple[int, Karte]] = []
    for k in karten:
        aktuell.append((platz, k))
        platz += 1
        if platz >= n:
            seiten.append(aktuell); aktuell = []; platz = 0
    if aktuell:
        seiten.append(aktuell)
    return seiten


def zeichne_seite(p: QPainter, belegung: list[tuple[int, Karte]], layout: Layout, widmung: str,
                  cover_ordner: Path | None, dpi: float, leere_plaetze: bool = False) -> None:
    if leere_plaetze:   # nur für die Vorschau: freie Plätze andeuten
        stift = QPen(QColor("#cccccc"), dpi / 25.4 * 0.3); stift.setStyle(Qt.DotLine)
        p.save(); p.setPen(stift); p.setBrush(Qt.NoBrush); p.setRenderHint(QPainter.Antialiasing)
        belegt = {i for i, _ in belegung}
        for i in range(layout.pro_seite):
            if i not in belegt:
                x, y = layout.platz(i); m = dpi / 25.4
                p.drawRoundedRect(QRectF(x * m, y * m, layout.breite * m, layout.hoehe * m),
                                  layout.ecken * m, layout.ecken * m)
        p.restore()
    for i, k in belegung:
        x, y = layout.platz(i)
        zeichne_aufkleber(p, x, y, k, layout, widmung, cover_ordner, dpi)


def _bild_geraet(b_mm: float, h_mm: float, dpi: float) -> QImage:
    img = QImage(max(1, round(b_mm * dpi / 25.4)), max(1, round(h_mm * dpi / 25.4)), QImage.Format_ARGB32_Premultiplied)
    dpm = round(dpi / 0.0254)
    img.setDotsPerMeterX(dpm); img.setDotsPerMeterY(dpm)
    return img


def vorschau_aufkleber(karte: Karte, layout: Layout, widmung: str, cover_ordner: Path | None,
                       dpi: float = 300) -> QImage:
    rand = 0.5
    img = _bild_geraet(layout.breite + 2 * rand, layout.hoehe + 2 * rand, dpi)
    img.fill(Qt.transparent)
    p = QPainter(img)
    zeichne_aufkleber(p, rand, rand, karte, layout, widmung, cover_ordner, dpi)
    p.end()
    return img


def vorschau_seite(belegung: list[tuple[int, Karte]], layout: Layout, widmung: str,
                   cover_ordner: Path | None, dpi: float = 72) -> QImage:
    img = _bild_geraet(A4_B, A4_H, dpi)
    img.fill(QColor("white"))
    p = QPainter(img)
    zeichne_seite(p, belegung, layout, widmung, cover_ordner, dpi, leere_plaetze=True)
    p.end()
    return img


def _seiten_zeichnen(geraet, seiten, layout, widmung, cover_ordner) -> None:
    """Auf ein QPagedPaintDevice (QPdfWriter oder QPrinter) zeichnen; Ursprung = Blattecke."""
    p = QPainter(geraet)
    dpi = geraet.resolution()
    # Ursprung auf die Papierecke legen (Drucker kann Ränder haben, auch bei fullPage)
    try:
        lay = geraet.pageLayout()
        voll = lay.fullRectPixels(dpi); inhalt = lay.paintRectPixels(dpi)
        p.translate(-(inhalt.left() - voll.left()), -(inhalt.top() - voll.top()))
    except Exception:
        pass
    for n, belegung in enumerate(seiten):
        if n:
            geraet.newPage()
        zeichne_seite(p, belegung, layout, widmung, cover_ordner, dpi)
    p.end()


def pdf_aufkleber(ziel: Path, karten: list[Karte], layout: Layout, widmung: str = "",
                  cover_ordner: Path | None = None, start: int = 1) -> int:
    """PDF mit allen Aufklebern schreiben, gibt die Seitenzahl zurück."""
    seiten = verteilen(karten, layout, start) or [[]]
    w = QPdfWriter(str(ziel))
    w.setTitle("Kartenaufkleber Schriimobox")
    w.setCreator("Schriimobox-Werkstatt")
    w.setResolution(600)
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(0, 0, 0, 0),
                                QPageLayout.Millimeter))
    _seiten_zeichnen(w, seiten, layout, widmung, cover_ordner)
    return len(seiten)


def drucken(drucker, karten: list[Karte], layout: Layout, widmung: str = "",
            cover_ordner: Path | None = None, start: int = 1) -> int:
    """Auf einen eingerichteten QPrinter drucken (vorher QPrintDialog)."""
    seiten = verteilen(karten, layout, start) or [[]]
    drucker.setFullPage(True)
    _seiten_zeichnen(drucker, seiten, layout, widmung, cover_ordner)
    return len(seiten)


# ---------------------------------------------------------------- Kartenliste
ANLERNEN = ("<b>Karte anlernen:</b> neue Karte auflegen → „Oh, eine neue Karte!“ → mit den "
            "<b>Lautstärke-Tasten</b> den <b>Modus</b> wählen (so oft „lauter“ drücken wie die Modus-Nummer, "
            "die Box sagt den Modus jeweils an) → <b>Pause</b> → <b>Ordner</b> wählen → Pause → bei <b>Einzel</b> "
            "die Datei wählen, bei <b>von–bis</b> erst Start-, dann Enddatei → Pause. "
            "<b>Lange drücken</b> springt 10 weiter. Schon benutzte Karte: Admin-Menü (alle drei Tasten lange "
            "drücken) → „Karte neu konfigurieren“. Abhaken ☐, wenn die Karte fertig ist.")


def kartenliste_html(karten: list[Karte], titel: str = "Kartenliste Schriimobox") -> str:
    def e(t):
        return html.escape(str(t).replace("\u00ad", ""))
    zeilen = []
    for k in sorted(karten, key=lambda k: (0 if k.spezial else 1, k.ordner, k.von)):
        haken = "☑" if k.angelernt else "☐"
        zeilen.append(
            f"<tr><td>{haken}</td><td><span style='color:{e(k.farbe)};font-size:6.5pt'>{e(k.oberzeile.upper())}</span>"
            f"<br/><b>{e(k.titel)}</b></td>"
            f"<td align=right>{'' if k.spezial else f'{k.ordner:02d}'}</td>"
            f"<td>{'' if k.spezial else f'{k.modus} · '}{e(k.modus_name)}</td>"
            f"<td align=right>{e(k.dateien_text())}</td><td style='color:#444'>{e(k.tastenweg())}</td></tr>")
    return f"""<html><body style="font-family:'Noto Sans','DejaVu Sans',Arial,sans-serif;font-size:8pt">
<h2 style="font-size:14pt;margin:0">{e(titel)}</h2>
<p>{len(karten)} Karten</p>
<table width="100%" cellspacing=0 cellpadding=3 style="background:#f4f4f4;border:1px solid #999"><tr><td>{ANLERNEN}</td></tr></table>
<p></p>
<table width="100%" cellspacing=0 cellpadding=3 border=0>
<thead><tr style="background:#dde6f0"><th></th><th align=left width="30%">Karte</th><th align=right>Ordner</th>
<th align=left>Modus</th><th align=right>Datei</th><th align=left width="42%">Tastenweg zum Anlernen</th></tr></thead>
{''.join(zeilen)}
</table></body></html>"""


def pdf_kartenliste(ziel: Path, karten: list[Karte], titel: str = "Kartenliste Schriimobox") -> None:
    w = QPdfWriter(str(ziel))
    w.setTitle(titel)
    w.setCreator("Schriimobox-Werkstatt")
    w.setResolution(300)
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(0, 0, 0, 0),
                                QPageLayout.Millimeter))
    doc = QTextDocument()
    # Seitengröße selbst setzen, sonst legt Qt beim Drucken eigene 2 cm Rand dazu.
    # QTextDocument rechnet in Bildschirm-Pixeln (wie Qt intern: logische DPI des Bildschirms).
    from PySide6.QtGui import QGuiApplication
    bs = QGuiApplication.primaryScreen()
    dpi = bs.logicalDotsPerInchY() if bs else 96.0
    doc.setPageSize(QSizeF(A4_B / 25.4 * dpi, A4_H / 25.4 * dpi))
    doc.setDocumentMargin(12 / 25.4 * dpi)
    doc.setHtml(kartenliste_html(karten, titel))
    doc.print_(w)
