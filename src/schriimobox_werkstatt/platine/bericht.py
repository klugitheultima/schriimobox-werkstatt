"""HTML-Texte für die Detailansichten (Bauteil, Netz) – ohne Qt.

Links: bauteil:REF, pin:REF:PIN, netz:NAME (siehe doku.href / doku.link_ziel).
"""
from __future__ import annotations
import html

from .bestueckung import MONTAGE_TEXT, montage
from .doku import href
from .modell import PINTYP, Platine, ist_frei, lesbarer_pinname, natuerlich

e = html.escape
MAX_PARTNER = 12

STIL = """
<style>
 table { border-collapse: collapse; }
 th { background: #e8eee0; text-align: left; padding: 3px 6px; }
 td { padding: 3px 6px; border-bottom: 1px solid #ddd; vertical-align: top; }
 .grau { color: #888; }
 .wahl { background: #fff3b0; }
 a { color: #2b6cb0; text-decoration: none; }
</style>
"""


def _zahl(x: float, stellen: int = 1) -> str:
    return f"{x:.{stellen}f}".replace(".", ",")


def pin_link(pl: Platine, ref: str, pin: str) -> str:
    return f'<a href="{href("pin", ref, pin)}">{e(pl.pin_text(ref, pin))}</a>'


def netz_link(netz: str) -> str:
    if ist_frei(netz):
        return '<span class="grau">nicht angeschlossen</span>'
    return f'<a href="{href("netz", netz)}">{e(netz)}</a>'


def bauteil_html(pl: Platine, ref: str, pin: str | None = None) -> str:
    b = pl.bauteile.get(ref)
    if b is None:
        return f"<p>Bauteil {e(ref)} gibt es auf dieser Platine nicht.</p>"
    z = [STIL, f"<h2>{e(ref)} – {e(b.wert)}</h2>"]
    if b.beschreibung:
        z.append(f"<p><i>{e(b.beschreibung)}</i></p>")
    m = montage(b)
    info = [f"<b>Footprint:</b> {e(b.footprint)}",
            f"<b>Seite:</b> {e(b.seite)}",
            f"<b>Montage:</b> {e(MONTAGE_TEXT.get(m, m) or '—')}"]
    if b.lcsc:
        info.append(f"<b>LCSC:</b> {e(b.lcsc)}")
    if b.gruppe:
        info.append(f"<b>Funktionsblock:</b> {e(b.gruppe)}")
    info.append(f"<b>Lage:</b> x {_zahl(b.x)} mm, y {_zahl(b.y)} mm" + (f", gedreht {_zahl(b.winkel, 0)}°" if b.winkel else ""))
    for k, v in b.felder.items():
        if k not in ("Sheetname", "Sheetfile"):
            info.append(f"<b>{e(k)}:</b> {e(v)}")
    z.append("<p>" + "<br>".join(info) + "</p>")
    pins = b.pins()
    if not pins:
        z.append("<p class='grau'>Keine elektrischen Anschlüsse (z. B. Befestigungsloch).</p>")
        return "\n".join(z)
    z.append("<table width='100%'><tr><th>Pin</th><th>Name</th><th>Art</th><th>Netz</th><th>verbunden mit</th></tr>")
    for p in pins:
        klasse = " class='wahl'" if pin and p.nummer == pin else ""
        name = lesbarer_pinname(p.name)
        partner = pl.verbunden_mit(ref, p.nummer)
        if partner:
            teile = [pin_link(pl, r, n) for r, n in partner[:MAX_PARTNER]]
            if len(partner) > MAX_PARTNER:
                teile.append(f'<a href="{href("netz", p.netz)}">… und {len(partner) - MAX_PARTNER} weitere</a>')
            verb = "<br>".join(teile)
        elif p.frei:
            verb = "<span class='grau'>—</span>"
        else:
            verb = "<span class='grau'>nur Leiterbahn/Fläche, kein weiterer Pin</span>"
        z.append(f"<tr{klasse}><td><a name='pin-{e(p.nummer)}'></a><b>{e(p.nummer)}</b></td><td>{e(name)}</td>"
                 f"<td>{e(PINTYP.get(p.typ, p.typ))}</td><td>{netz_link(p.netz)}</td><td>{verb}</td></tr>")
    z.append("</table>")
    if pl.pin_quelle == "":
        z.append("<p class='grau'>Pin-Namen unbekannt (kein Schaltplan lesbar), nur Pad-Nummern.</p>")
    return "\n".join(z)


def netz_html(pl: Platine, netz: str) -> str:
    knoten = pl.pins(netz)
    if not knoten:
        return f"<p>Netz {e(netz)} gibt es auf dieser Platine nicht.</p>"
    z = [STIL]
    if ist_frei(netz):
        z.append("<h2>Nicht angeschlossener Pin</h2>")
    else:
        z.append(f"<h2>Netz {e(netz)}</h2>")
    erkl = pl.netz_erklaerung.get(netz)
    if erkl:
        z.append(f"<p><b>Abschnitt im Schaltplan-Skript:</b> {e(erkl)}</p>")
    lang = {"F.Cu": 0.0, "B.Cu": 0.0}
    for b in pl.bahnen:
        if b.netz == netz and b.lage in lang:
            lang[b.lage] += b.laenge
    vias = sum(1 for v in pl.vias if v.netz == netz)
    flaechen = sorted({f.lage for f in pl.flaechen if f.netz == netz})
    info = [f"<b>{len(knoten)} Anschlüsse</b> an {len({r for r, _ in knoten})} Bauteilen"]
    if lang["F.Cu"] or lang["B.Cu"]:
        info.append(f"Leiterbahnen: {_zahl(lang['F.Cu'] + lang['B.Cu'], 0)} mm "
                    f"(oben {_zahl(lang['F.Cu'], 0)} mm, unten {_zahl(lang['B.Cu'], 0)} mm)")
    if vias:
        info.append(f"Durchkontaktierungen (Vias): {vias}")
    if flaechen:
        info.append("Massefläche: " + " und ".join({"F.Cu": "oben", "B.Cu": "unten"}.get(l, l) for l in flaechen))
    z.append("<p>" + "<br>".join(info) + "</p>")
    z.append("<table width='100%'><tr><th>Bauteil</th><th>Wert</th><th>Pin</th><th>Name</th><th>Art</th></tr>")
    for r, n in sorted(knoten, key=lambda rp: (natuerlich(rp[0]), natuerlich(rp[1]))):
        b = pl.bauteile[r]
        p = b.pad(n)
        z.append(f"<tr><td><a href='{href('bauteil', r)}'><b>{e(r)}</b></a></td><td>{e(b.wert)}</td>"
                 f"<td><a href='{href('pin', r, n)}'>{e(n)}</a></td><td>{e(lesbarer_pinname(p.name) if p else '')}</td>"
                 f"<td>{e(PINTYP.get(p.typ, p.typ) if p else '')}</td></tr>")
    z.append("</table>")
    if pl.sch_netze is not None and not ist_frei(netz):
        soll = {tuple(x) for x in pl.sch_netze.get(netz, [])}
        if soll and soll != set(knoten):
            z.append("<p style='color:#b03030'><b>Achtung:</b> Im Schaltplan hat dieses Netz andere Anschlüsse "
                     "als auf der Platine.</p>")
    return "\n".join(z)


def uebersicht_html(pl: Platine) -> str:
    """Startext für die Detailspalte, solange nichts gewählt ist."""
    w, h = pl.masse
    n_netze = len(pl.netznamen())
    smd = sum(1 for b in pl.bauteile.values() if montage(b) == "SMD")
    tht = sum(1 for b in pl.bauteile.values() if montage(b) == "THT")
    z = [STIL, f"<h2>{e(pl.pcb_datei.stem)}</h2>",
         f"<p>Platine {_zahl(w, 0)} × {_zahl(h, 0)} mm, {len(pl.bauteile)} Bauteile "
         f"({smd} SMD, {tht} bedrahtet), {n_netze} Netze, {len(pl.bahnen)} Leiterbahnstücke, {len(pl.vias)} Vias.</p>",
         "<p>Ein Bauteil links anklicken, um seine Anschlüsse zu sehen. Jeder blaue Eintrag ist anklickbar.</p>"]
    if pl.pin_quelle:
        z.append(f"<p class='grau'>Pin-Namen aus: {e(pl.pin_quelle)}</p>")
    return "\n".join(z)
