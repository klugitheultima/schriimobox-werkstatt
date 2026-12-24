"""Tests für die Platinen-Seite und die Leser in schriimobox_werkstatt.platine.

Nutzt die echte Platine (nur lesend). Pfad über SCHRIIMOBOX_TEST_PLATINE änderbar;
fehlt sie, werden die Tests übersprungen.
"""
from __future__ import annotations
import csv
import io
import json
import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox")

from schriimobox_werkstatt.platine import bestueckung, bericht, doku, modell, sexp  # noqa: E402
from schriimobox_werkstatt.werkzeuge import finden  # noqa: E402

PLATINE = Path(os.environ.get("SCHRIIMOBOX_TEST_PLATINE", "/nicht/vorhanden"))
PCB = PLATINE / "Tonuino-v2.kicad_pcb"
SCH = PLATINE / "Tonuino-v2.kicad_sch"
KICAD = finden("kicad-cli")

braucht_platine = pytest.mark.skipif(not PCB.exists(), reason="Testplatine nicht vorhanden")
braucht_kicad = pytest.mark.skipif(not KICAD, reason="kicad-cli nicht installiert")


@pytest.fixture(scope="module")
def roh():
    return modell.lies_pcb(PCB)


@pytest.fixture(scope="module")
def pl_ohne_kicad():
    return modell.laden(PLATINE, kicad_cli=False)


@pytest.fixture(scope="module")
def pl_kicad(tmp_path_factory):
    return modell.laden(PLATINE, cache=tmp_path_factory.mktemp("cache"), kicad_cli=KICAD)


# --------------------------------------------------------------------------- S-Ausdrücke
def test_sexp_grundlagen():
    b = sexp.parse('(a (b 1 2) (c "x \\"y\\"" z) (b 3))')
    assert b[0] == "a"
    assert [k[1] for k in sexp.kinder(b, "b")] == ["1", "3"]
    assert sexp.wert(b, "c") == 'x "y"'
    assert isinstance(sexp.wert(b, "c"), sexp.Text)
    assert sexp.xy(sexp.parse("(p (at 1 2 90))")) == (1.0, 2.0, 90.0)


def test_hilfen():
    assert modell.lesbarer_pinname("~{RESET}") == "RESET (low)"
    assert modell.lesbarer_pinname("D1{slash}TX") == "D1/TX"
    assert modell.lesbarer_pinname("~") == ""
    assert modell.lesbarer_pinname("Pin_1") == ""
    assert sorted(["R10", "R2", "R1"], key=modell.natuerlich) == ["R1", "R2", "R10"]
    assert modell.ist_frei("unconnected-(A1-AREF-Pad18)") and not modell.ist_frei("GND")


# --------------------------------------------------------------------------- PCB-Leser (ohne KiCad)
@braucht_platine
def test_pcb_grunddaten(roh):
    assert len(roh["bauteile"]) == 110
    assert len(roh["bahnen"]) > 500
    assert len(roh["vias"]) > 10
    assert roh["flaechen"], "Masseflächen fehlen"
    pts = [p for linie in roh["umriss"] for p in linie]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    assert (max(xs) - min(xs), max(ys) - min(ys)) == pytest.approx((110, 100))


@braucht_platine
def test_pcb_pads_und_drehung(roh):
    r43 = roh["bauteile"]["R43"]          # 90° gedreht
    p1 = r43.pad("1")
    assert (p1.x, p1.y) == pytest.approx((88.0, 46.9125))
    assert p1.netz == "VSYS_SW"
    a1 = roh["bauteile"]["A1"]
    assert a1.art == "THT" and len(a1.pins()) == 30
    assert a1.pad("17").netz == "+3V3"
    assert roh["bauteile"]["C19"].art == "SMD"
    assert roh["bauteile"]["H1"].im_bom is False
    # Rahmen umschließt alle Pads
    for b in roh["bauteile"].values():
        x0, y0, x1, y1 = b.rahmen
        for p in b.pads:
            assert x0 - 0.01 <= p.x <= x1 + 0.01 and y0 - 0.01 <= p.y <= y1 + 0.01, b.ref


@braucht_platine
def test_netze_ohne_kicad(pl_ohne_kicad):
    pl = pl_ohne_kicad
    assert pl.pin_quelle == "Schaltplan"
    assert ("P1", "8") in pl.pins(pl.netz_von("A1", "17"))
    assert pl.pad("A1", "17").name == "3V3"
    assert pl.pin_text("P1", "8") == "P1 Pin 8 (3V3)"
    assert ("C13", "1") in pl.verbunden_mit("A1", "17")
    assert ("A1", "17") not in pl.verbunden_mit("A1", "17")
    assert pl.verbunden_mit("A1", "18") == []          # AREF frei
    assert pl.bauteile["A1"].footprint == "Module:Arduino_Nano"   # aus dem Schaltplan
    assert pl.bauteile["C19"].lcsc == "C15850"
    assert pl.bauteile["U3"].gruppe.startswith("Laden")
    assert "VSYS" in pl.netz_erklaerung
    assert "LED1_PIN" in pl.netz_erklaerung            # aus 'LED%d_PIN' aufgelöst
    assert len(pl.netznamen()) > 60
    assert pl.bahnlaenge("GND") > 0


@braucht_platine
def test_nur_platinendatei(tmp_path):
    """Ohne Schaltplan (z. B. nur .kicad_pcb kopiert): geht trotzdem, nur ohne Pin-Namen."""
    shutil.copy(PCB, tmp_path / PCB.name)
    pl = modell.laden(tmp_path, kicad_cli=False)
    assert pl.pin_quelle == ""
    assert len(pl.bauteile) == 110
    assert ("P1", "8") in pl.verbunden_mit("A1", "17")
    assert pl.pin_text("A1", "17") == "A1 Pin 17"


def test_kein_pcb(tmp_path):
    with pytest.raises(FileNotFoundError):
        modell.laden(tmp_path, kicad_cli=False)


# --------------------------------------------------------------------------- kicad-cli
@braucht_platine
@braucht_kicad
def test_kicad_netzliste_stimmt_mit_platine(pl_kicad, pl_ohne_kicad):
    pl = pl_kicad
    assert pl.pin_quelle == "kicad-cli"
    assert pl.sch_netze and "+3V3" in pl.sch_netze
    assert ("P1", "8") in pl.sch_netze["+3V3"]
    # Jedes Schaltplan-Netz hat auf der Platine genau dieselben Pins
    assert modell.vergleiche_netze(pl) == []
    for n, knoten in pl.sch_netze.items():
        if not modell.ist_frei(n):
            assert set(knoten) == set(pl.pins(n)), n
    assert not pl.hinweise
    # Pin-Namen/-Arten aus kicad-cli und aus dem eigenen Schaltplanleser gleich
    for ref, b in pl.bauteile.items():
        for p in b.pins():
            q = pl_ohne_kicad.pad(ref, p.nummer)
            assert modell.lesbarer_pinname(p.name) == modell.lesbarer_pinname(q.name), (ref, p.nummer)
            assert p.typ == q.typ, (ref, p.nummer)


@braucht_platine
@braucht_kicad
def test_kicad_cache(tmp_path, monkeypatch):
    d1 = modell.netzliste_kicad(SCH, KICAD, tmp_path)
    dateien = list(tmp_path.glob("*-netzliste.json"))
    assert len(dateien) == 1
    # Zweiter Aufruf darf kicad-cli nicht mehr starten
    def verboten(*a, **k):
        raise AssertionError("kicad-cli trotz Cache aufgerufen")
    monkeypatch.setattr(modell.subprocess, "run", verboten)
    assert modell.netzliste_kicad(SCH, KICAD, tmp_path) == d1
    # Andere Marke (z. B. geänderte Datei) -> neu erzeugen
    roh = json.loads(dateien[0].read_text())
    roh["marke"]["mtime_ns"] = 1
    dateien[0].write_text(json.dumps(roh))
    with pytest.raises(AssertionError):
        modell.netzliste_kicad(SCH, KICAD, tmp_path)


# --------------------------------------------------------------------------- Bestückung
@braucht_platine
def test_bestueckung_gleich_stueckliste(pl_ohne_kicad):
    pl = pl_ohne_kicad
    pos = bestueckung.positionen(pl)
    assert sum(p.menge for p in pos) == 110
    with open(PLATINE / "Stueckliste.csv", newline="", encoding="utf-8") as f:
        datei = [(z["Referenz"], z["Wert"], z["Footprint"]) for z in csv.DictReader(f)]
    assert [(p.refs_text, p.wert, p.footprint) for p in pos] == datei
    v = bestueckung.vergleiche_stueckliste(pl, PLATINE / "Stueckliste.csv")
    assert v.unterschiede == 0 and not v.nur_platine


@braucht_platine
def test_bestueckung_jlcpcb(pl_ohne_kicad):
    pl = pl_ohne_kicad
    smd = bestueckung.filtern(bestueckung.positionen(pl), "smd")
    assert len(smd) == 22 and sum(p.menge for p in smd) == 37     # wie im README
    hand = bestueckung.filtern(bestueckung.positionen(pl), "hand")
    assert all(p.montage in ("THT", "Lötbrücke") for p in hand)
    assert bestueckung.vergleiche_jlcpcb_bom(pl, PLATINE / "jlcpcb" / "BOM_JLCPCB.csv").unterschiede == 0
    assert bestueckung.vergleiche_jlcpcb_cpl(pl, PLATINE / "jlcpcb" / "CPL_JLCPCB.csv").unterschiede == 0


@braucht_platine
def test_vergleich_findet_unterschiede(pl_ohne_kicad, tmp_path):
    f = tmp_path / "s.csv"
    f.write_text('"Referenz","Wert","Footprint"\n"R33","1k2","Resistor_SMD:R_0805_2012Metric"\n'
                 '"X99","1","x"\n', encoding="utf-8")
    v = bestueckung.vergleiche_stueckliste(pl_ohne_kicad, f)
    assert [z.status for z in v.zeilen] == ["anders", "fehlt"]
    assert "2k4" in v.zeilen[0].hinweis
    assert "A1" in v.nur_platine


def test_refs_bereiche():
    assert bestueckung.refs_zusammenfassen(["C18", "C1", "C2", "C16", "C17"]) == "C1,C2,C16-C18"
    assert bestueckung.refs_aufloesen("R30,R40-R42,R44") == ["R30", "R40", "R41", "R42", "R44"]
    assert bestueckung.refs_aufloesen("JP2-JP4") == ["JP2", "JP3", "JP4"]


def test_loetliste(tmp_path):
    d = tmp_path / "loetliste.json"
    l = bestueckung.Loetliste(d, "/a/b.kicad_pcb")
    l.setzen(["R1", "R2"], True)
    l.setzen(["R2"], False)
    bestueckung.Loetliste(d, "/andere.kicad_pcb").setzen(["C1"], True)
    assert bestueckung.Loetliste(d, "/a/b.kicad_pcb").geloetet == {"R1"}
    assert bestueckung.Loetliste(d, "/andere.kicad_pcb").geloetet == {"C1"}


@braucht_platine
def test_export_csv_html(pl_ohne_kicad):
    pos = bestueckung.positionen(pl_ohne_kicad)
    text = bestueckung.als_csv(pos, {"A1"})
    zeilen = list(csv.reader(io.StringIO(text)))
    assert zeilen[0][:6] == bestueckung.SPALTEN and zeilen[0][-1] == "Gelötet"
    assert zeilen[1][1] == "A1" and zeilen[1][-1] == "ja"
    h = bestueckung.als_html(pos, "Test", {"A1"})
    assert "☑" in h and "Arduino_Nano" in h


# --------------------------------------------------------------------------- Doku / Berichte
@braucht_platine
def test_doku_links(pl_ohne_kicad):
    pl = pl_ohne_kicad
    md = doku.markdown(pl)
    assert "[J1](bauteil:J1)" in md
    assert "[C7.2](pin:C7:2)" in md
    assert "[JP3](bauteil:JP3)" in md                # nach '/'
    assert "(Next, A1)" in md                         # Arduino-Pin A1, kein Link
    assert "Bauteile nach Funktionsblock" in md
    # In Codeblöcken nichts verlinken
    assert "bauteil:" not in md.split("```")[1]


def test_href_rundweg():
    for art, a, b in (("netz", "+5V", ""), ("netz", "unconnected-(A1-D1/TX-Pad1)", ""), ("pin", "A1", "17"),
                      ("bauteil", "R33", "")):
        assert doku.link_ziel(doku.href(art, a, b)) == (art, a, b)


@braucht_platine
def test_berichte(pl_ohne_kicad):
    pl = pl_ohne_kicad
    h = bericht.bauteil_html(pl, "A1", "17")
    assert "P1 Pin 8 (3V3)" in h and "class='wahl'" in h
    h = bericht.netz_html(pl, "+3V3")
    assert "4 Anschlüsse" in h and "bauteil:P1" in h
    assert "110" in bericht.uebersicht_html(pl)


# --------------------------------------------------------------------------- Oberfläche
@pytest.fixture
def app(tmp_path, monkeypatch):
    k = tmp_path / "einstellungen.json"
    k.write_text(json.dumps({"platine": str(PLATINE), "zuletzt_seite": "platine"}), encoding="utf-8")
    monkeypatch.setenv("SCHRIIMOBOX_WERKSTATT_KONFIG", str(k))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "daten"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "daten"))
    from PySide6.QtWidgets import QApplication
    from schriimobox_werkstatt import config
    a = QApplication.instance() or QApplication([])
    config.laden()
    yield a
    config._AKTUELL = None


@braucht_platine
def test_seite_im_hauptfenster(app, tmp_path):
    from schriimobox_werkstatt import config
    from schriimobox_werkstatt.app import Hauptfenster
    from schriimobox_werkstatt.seiten.platine import Seite
    f = Hauptfenster()
    f.resize(1400, 900)
    f.show()
    s = f.seiten["platine"]
    assert isinstance(s, Seite), getattr(s, "TITEL", s)
    s.warte()
    app.processEvents()
    assert s.pl is not None and len(s.pl.bauteile) == 110
    assert s.bt_liste.modell.rowCount() == 110
    # Navigation mit Verlauf
    s.gehe(("pin", "A1", "17"))
    assert "P1 Pin 8" in s.bt_detail.toPlainText()
    s.gehe(("netz", "+3V3", ""))
    assert s.tabs.currentIndex() == s.T_NETZE
    s._springe(-1)
    assert s.tabs.currentIndex() == s.T_BAUTEILE and s._pos == 0
    s._springe(1)
    assert s._pos == 1
    # Link aus der Detailansicht
    from PySide6.QtCore import QUrl
    s._link(QUrl(doku.href("bauteil", "R33")))
    assert "R33" in s.bt_detail.toPlainText()
    # Platinenansicht: Klick auf ein Pad zeigt das Netz
    s.tabs.setCurrentIndex(s.T_PLATINE)
    p = s.pl.pad("A1", "17")
    s.ansicht._klick(__import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(p.x, p.y))
    assert "A1" in s.pl_detail.toPlainText() and "+3V3" in s.pl_detail.toPlainText()
    for i in range(3):
        s.seiten_gruppe.button(i).click()
        app.processEvents()
        s.ansicht.grab().save(str(Path("/tmp") / f"platine_ansicht_{('oben', 'unten', 'beide')[i]}.png"))
    assert s.ansicht.seite == "beide"
    # Lötliste: Häkchen wird gespeichert
    from PySide6.QtCore import Qt
    s.bom_tabelle.item(0, 0).setCheckState(Qt.Checked)
    roh = json.loads((config.daten_ordner() / "loetliste.json").read_text(encoding="utf-8"))
    assert list(roh.values())[0]["geloetet"] == s._positionen[0].refs
    # Export
    s._bom_csv(str(tmp_path / "liste.csv"))
    s._bom_pdf(str(tmp_path / "liste.pdf"))
    assert (tmp_path / "liste.csv").read_text(encoding="utf-8").startswith('"Menge"')
    assert (tmp_path / "liste.pdf").read_bytes()[:4] == b"%PDF"
    # Vergleiche ohne Unterschiede
    assert "stimmt" in s.vgl["stueckliste"][0].text()
    assert "Bauteile nach Funktionsblock" in s.doku.text()
    f.close()


def test_seite_ohne_platine(app, tmp_path, monkeypatch):
    from schriimobox_werkstatt import config
    from schriimobox_werkstatt.seiten.platine import Seite
    e = config.aktuell()
    e.platine = str(tmp_path / "gibtsnicht")

    class F:
        def status(self, t): pass
        def gehe_zu(self, n): pass
    s = Seite(F())
    s.lade()
    assert s.stapel.currentIndex() == 0 and "gibt es nicht" in s.leer_text.text()


# --------------------------------------------------------------------------- Erklärseite
from schriimobox_werkstatt.platine import erklaerung  # noqa: E402


def test_markdown_umsetzer():
    h = erklaerung.md_html("## Titel\n\nText mit **fett** und `code`.\n\n- a\n  - b\n- c\n\n"
                           "| A | B |\n|---|---|\n| 1 | 2 |\n\n```\nx < y\n```\n\n**Achtung:** heiß")
    assert "<h3 id='r-titel'>Titel</h3>" in h and "<b>fett</b>" in h and "<code>code</code>" in h
    assert "<ul><li>a<ul><li>b</li></ul></li><li>c</li></ul>" in h
    assert "<th>A</th>" in h and "<td>2</td>" in h and "x &lt; y" in h
    assert "class=\"achtung\"" in h
    t = erklaerung.anschluss_tabelle("| **J1** | 2 | 1 = +5 V ein, 2 = GND | Netzteil |\n| **J14** | 3 | A3, A4, A6 | Reserve |")
    assert t["J1"]["belegung"] == {"1": "+5 V ein", "2": "GND"} and t["J1"]["wofuer"] == "Netzteil"
    assert t["J14"]["belegung"]["3"] == "A6"


def test_erklaerung_rueckfall(tmp_path):
    """Passt das Projekt nicht zur Vorlage, kommt die README schön gestaltet."""
    (tmp_path / "README.md").write_text("# Meine Platine\n\nEinleitung.\n\n## Teile\n\n| a | b |\n|---|---|\n| 1 | 2 |\n",
                                        encoding="utf-8")
    pl = modell.Platine(ordner=tmp_path, pcb_datei=tmp_path / "x.kicad_pcb", sch_datei=None, bauteile={},
                        bahnen=[], vias=[], flaechen=[], umriss=[], netze={})
    dd = erklaerung.daten(pl)
    assert not dd["erkannt"]
    h = erklaerung.seite_html(pl, "", "")
    assert "rueckfall" in h and "Meine Platine" in h and "<h2 id='r-teile'>Teile</h2>" in h and "<td>1</td>" in h
    assert "Meine Platine" in erklaerung.ersatz_html(pl)


@braucht_platine
def test_erklaerung_zuordnung(pl_ohne_kicad):
    pl = pl_ohne_kicad
    dd = erklaerung.daten(pl)
    assert dd["erkannt"]
    b = {x.id: x for x in dd["bloecke"]}
    assert {"U3", "U4", "U5", "J15"} <= set(b["laden"].refs)
    assert {"U6", "L1"} <= set(b["wandler"].refs) and "U6" not in b["umschalt"].refs
    assert "A1" in b["nano"].refs and "U1" in b["dfplayer"].refs and "P1" in b["rfid"].refs
    assert "J10" in b["kopfhoerer"].refs and {"J11", "J12"} <= set(b["lautsprecher"].refs)
    # jedes Bauteil (außer Bohrlöchern) gehört zu genau einem Block
    alle = [r for x in dd["bloecke"] for r in x.refs]
    assert len(alle) == len(set(alle))
    assert {r for r in pl.bauteile if r not in alle} <= {"H1", "H2", "H3", "H4"}
    assert ("D8", "HP_ERK") in dd["pins"]["erkennung"]
    j1 = next(a for a in dd["anschluesse"] if a["ref"] == "J1")
    assert j1["pins"][0]["text"].startswith("+5 V") and j1["pins"][1]["art"] == "masse"
    h = erklaerung.seite_html(pl, "", "")
    assert h.count("class='block") == 12 and "id='d-laden'" in h and "bauteil:U3" in h and "zeigen:laden" in h
    e = erklaerung.ersatz_html(pl, "laden")
    assert "zeigen:laden" in e and "Laderegler" in e and "Bauteile nach Funktionsblock" in e


@braucht_platine
def test_erklaerung_seite(app, monkeypatch):
    from PySide6.QtCore import QUrl
    from schriimobox_werkstatt import webansicht
    from schriimobox_werkstatt.seiten.platine import Seite

    class F:
        def status(self, t): pass
        def gehe_zu(self, n): pass
    for ohne_web in (False, True):
        if ohne_web:
            monkeypatch.setenv("SCHRIIMOBOX_OHNE_WEBENGINE", "1")
        elif not webansicht.verfuegbar():
            continue
        s = Seite(F())
        s.lade(synchron=True)
        assert s.doku.ist_web is (not ohne_web)
        assert webansicht.warte_geladen(s.doku)
        assert "Arduino Nano" in s.doku.text()
        if not ohne_web:
            # Klick auf einen Baustein im Bild meldet sich über die Konsole
            from PySide6.QtCore import QElapsedTimer
            s.doku.js("document.getElementById('b-wandler').dispatchEvent(new MouseEvent('click', {bubbles: true}))")
            t = QElapsedTimer(); t.start()
            while s._doku_block != "wandler" and t.elapsed() < 5000:
                app.processEvents()
            assert s._doku_block == "wandler"
        s._doku_link(QUrl("block:einaus"))
        assert s._doku_block == "einaus"
        if ohne_web:
            assert "Q10" in s.doku.text()
        s._doku_link(QUrl("zeigen:laden"))
        assert s.tabs.currentIndex() == s.T_PLATINE and "U3" in s.pl_detail.toPlainText()
        s.tabs.setCurrentIndex(s.T_DOKU)
        s._doku_link(QUrl(doku.href("bauteil", "U3")))
        assert s.tabs.currentIndex() == s.T_BAUTEILE and "TP4056" in s.bt_detail.toPlainText()
