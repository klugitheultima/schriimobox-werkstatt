"""Tests für Karten & Aufkleber (laufen ohne Bildschirm: QT_QPA_PLATFORM=offscreen)."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication

from schriimobox_werkstatt import config
from schriimobox_werkstatt.aufkleber import modell, zeichnen

PLAN = [
    {"nr": 1, "serie": "Die Mondbären", "teil": 1, "art": "serie", "episoden": [
        {"titel": "001 - Der Mondfahrer", "von": 1, "bis": 1, "cover": None, "auf_karte": True},
        {"titel": "002 - Kapitän Kurt", "von": 2, "bis": 2, "cover": None, "auf_karte": False}]},
    {"nr": 9, "serie": "Die Mondbären – Gute-Nacht-Geschichten", "teil": 1, "art": "serie", "episoden": [
        {"titel": "01 - Wo ist Willi Waschbär", "von": 1, "bis": 9, "cover": None, "auf_karte": True}]},
    {"nr": 16, "serie": "Im Kindergarten - 1990", "art": "album", "episoden": [
        {"titel": "Im Kindergarten - 1990", "von": 1, "bis": 12, "cover": None, "auf_karte": True}]},
    {"nr": 20, "serie": "Kinderlieder & Kinderkarneval", "art": "album", "episoden": [
        {"titel": "Kinderlieder & Kinderkarneval", "von": 1, "bis": 12, "cover": None, "auf_karte": True}]},
    {"nr": 24, "serie": "Musik 2 (Tauschordner)", "art": "tausch", "inhalt": "Mix", "slot": 2, "episoden": [
        {"titel": "Musik 2", "von": 1, "bis": 163, "cover": None, "auf_karte": True}]},
]


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def projekt(tmp_path, monkeypatch):
    """Projektordner unter /tmp mit plan.json und zwei Covern, eigene Einstellungsdatei."""
    wz = tmp_path / "sd-karte" / "werkzeug"; wz.mkdir(parents=True)
    (wz / "plan.json").write_text(json.dumps(PLAN, ensure_ascii=False), encoding="utf-8")
    cov = tmp_path / "sd-karte" / "cover"; cov.mkdir()
    for name, farbe in [("01-001 001 - Der Mondfahrer.jpg", "#d18b00"), ("09-001 01 - Wo ist Willi.jpg", "#3d5a9e")]:
        img = QImage(300, 300, QImage.Format_RGB32); img.fill(QColor(farbe)); img.save(str(cov / name))
    konf = tmp_path / "einstellungen.json"
    konf.write_text(json.dumps({"projekt": str(tmp_path), "widmung": "Für unsere Schriimobox"}), encoding="utf-8")
    monkeypatch.setenv("SCHRIIMOBOX_WERKSTATT_KONFIG", str(konf))
    config.laden()
    yield tmp_path
    monkeypatch.delenv("SCHRIIMOBOX_WERKSTATT_KONFIG")
    config._AKTUELL = None


def _seiten(pfad):
    d = QPdfDocument()
    d.load(str(pfad))
    return d.pageCount(), d


# ---------------------------------------------------------------- Modell
def test_vorschlaege(projekt):
    karten = modell.vorschlaege(PLAN, projekt / "sd-karte" / "cover")
    spezial = [k for k in karten if k.spezial]
    assert {k.spezial for k in spezial} == {"schlummer", "admin"}
    ordner = {k.ordner: k for k in karten if not k.spezial}
    assert set(ordner) == {1, 9, 16, 20, 24}              # Folge 002 ist nicht auf der Karte
    assert ordner[1].modus == 4 and ordner[1].cover.startswith("01-001 ")
    assert ordner[1].titel == "001 – Der Mondfahrer"
    assert ordner[9].modus == 8 and (ordner[9].von, ordner[9].bis) == (1, 9)
    assert ordner[16].modus == 2 and ordner[16].oberzeile == "Album · 1990" and ordner[16].titel == "Im Kindergarten"
    assert ordner[20].cover == "" and ordner[20].symbol == "kinderlieder"
    assert ordner[24].modus == 3 and ordner[24].symbol == "musik2"
    assert len({k.id for k in karten}) == len(karten)


def test_hinweise_und_tastenweg():
    assert modell.Karte(ordner=11, modus=4, von=2, bis=2).anlern_hinweis() == "Modus 4 Einzel · Ordner 11 · Datei 2"
    assert modell.Karte(ordner=9, modus=8, von=1, bis=9).anlern_hinweis() == "Modus 8 von–bis · Ordner 09 · Datei 1 – 9"
    assert modell.Karte(ordner=16, modus=2).anlern_hinweis() == "Modus 2 Album · Ordner 16"
    assert modell.Karte(ordner=23, modus=3).anlern_hinweis() == "Modus 3 Party (oder 2 Album) · Ordner 23"
    assert modell.Karte(spezial="admin").anlern_hinweis() == "Admin-Menü → Admin-Karte erstellen"
    assert modell.Karte(ordner=16, modus=2, hinweis="eigen").anlern_hinweis() == "eigen"
    assert modell.zaehlen(4) == "4× lauter"
    assert modell.zaehlen(20) == "2× lang"
    assert modell.zaehlen(23) == "2× lang + 3× kurz"
    w = modell.Karte(ordner=11, modus=4, von=2).tastenweg()
    assert "Modus 4: 4× lauter" in w and "Ordner 11: 1× lang + 1× kurz" in w and "Datei 2" in w
    # Umbruch nicht mitten in „Ordner 11“
    assert zeichnen.hinweis_zusammenhalten("Modus 4 Einzel · Ordner 11").count(" ") == 3


def test_speichern_laden(projekt):
    plan = projekt / "sd-karte" / "werkzeug" / "plan.json"
    b, neu = modell.bestand_fuer_plan(plan, projekt / "sd-karte" / "cover")
    assert neu and len(b.karten) == 7
    b.karten[0].gedruckt = True
    b.layout.spalten = 3
    kd = modell.kartendatei(plan)
    assert kd == plan.parent / "karten.json"
    modell.speichern(kd, b)
    b2, neu2 = modell.bestand_fuer_plan(plan, None)
    assert not neu2 and b2.karten == b.karten and b2.layout.spalten == 3
    # Ergänzen: nichts Neues; nach Löschen einer Karte kommt sie wieder
    assert modell.fehlende_vorschlaege(b2, PLAN, None) == []
    weg = b2.karten.pop(3)
    neu = modell.fehlende_vorschlaege(b2, PLAN, None)
    assert len(neu) == 1 and neu[0].ordner == weg.ordner and neu[0].id not in {k.id for k in b2.karten[:-1]}


def test_layout_und_verteilen():
    L = modell.Layout()
    assert L.pro_seite == 10
    x0, y0 = L.ursprung()
    assert x0 == pytest.approx(18.5) and y0 == pytest.approx(8.75)
    assert L.platz(3) == pytest.approx((18.5 + 88, 8.75 + 56.5))
    k = [modell.Karte(id=f"k{i}") for i in range(12)]
    assert [len(s) for s in zeichnen.verteilen(k, L)] == [10, 2]
    s = zeichnen.verteilen(k[:3], L, start=9)       # angebrochener Bogen
    assert [[i for i, _ in x] for x in s] == [[8, 9], [0]]


# ---------------------------------------------------------------- PDF
def test_pdf_aufkleber(app, projekt, tmp_path):
    karten = modell.vorschlaege(PLAN, projekt / "sd-karte" / "cover") * 2   # 14 Karten
    ziel = tmp_path / "aufkleber.pdf"
    n = zeichnen.pdf_aufkleber(ziel, karten, modell.Layout(), "Für uns", projekt / "sd-karte" / "cover")
    assert n == 2 and ziel.stat().st_size > 1000
    seiten, d = _seiten(ziel)
    assert seiten == 2
    gr = d.pagePointSize(0)
    assert gr.width() == pytest.approx(595.3, abs=1) and gr.height() == pytest.approx(841.9, abs=1)
    # Startplatz 10: 14 Karten -> 1 + 10 + 3 = 3 Seiten
    assert zeichnen.pdf_aufkleber(tmp_path / "b.pdf", karten, modell.Layout(), "", None, start=10) == 3
    assert _seiten(tmp_path / "b.pdf")[0] == 3
    # Cover wirklich gedruckt: Mitte des ersten Cover-Platzes (Platz 3) ist orange (#d18b00)
    img = d.render(0, QSize(1240, 1754))
    m = 1240 / 210
    x, y = modell.Layout().platz(2)
    c = QColor(img.pixel(int((x + 20) * m), int((y + 26) * m)))
    assert abs(c.red() - 0xd1) < 25 and abs(c.green() - 0x8b) < 25 and c.blue() < 40


def test_pdf_kartenliste(app, projekt, tmp_path):
    karten = modell.vorschlaege(PLAN, None) * 8
    ziel = tmp_path / "liste.pdf"
    zeichnen.pdf_kartenliste(ziel, karten)
    seiten, d = _seiten(ziel)
    assert seiten >= 2
    text = d.getAllText(0).text()
    assert "Kartenliste" in text and "Tastenweg" in text


def test_vorschau_bilder(app):
    k = modell.spezialkarten()[0]
    img = zeichnen.vorschau_aufkleber(k, modell.Layout(), "Widmung", None, dpi=100)
    assert img.width() == round(86 * 100 / 25.4)
    for name in ("musik1", "musik2", "schlummer"):
        assert not zeichnen.symbol_bild(name, 50).isNull()


# ---------------------------------------------------------------- Oberfläche
def test_seite_im_hauptfenster(app, projekt):
    from schriimobox_werkstatt.app import Hauptfenster
    from schriimobox_werkstatt.seiten import karten as karten_seite
    f = Hauptfenster()
    s = f.seiten["karten"]
    assert isinstance(s, karten_seite.Seite), getattr(s, "TITEL", s)
    f.gehe_zu("karten")
    assert s.tabelle.rowCount() == 7
    kd = projekt / "sd-karte" / "werkzeug" / "karten.json"
    assert kd.is_file()
    # bearbeiten -> gespeichert
    s.tabelle.selectRow(2)
    s.f_titel.setText("Wetter~elefant"); s.f_titel.textEdited.emit("Wetter~elefant")
    assert s.aktuell.titel == "Wetter­elefant"
    s._speicher_zeit.stop(); s._speichern()
    assert "Wetter\\u00adelefant" in kd.read_text(encoding="utf-8") or "Wetter­elefant" in kd.read_text(encoding="utf-8")
    # Bogen-Reiter zeigt Vorschau
    s.reiter.setCurrentIndex(1); s._vorschau_erneuern()
    assert s.vorschau_seite.pixmap() is not None and not s.vorschau_seite.pixmap().isNull()
    s._waehlen(lambda k: k.ordner == 1)
    assert len(s._druckliste()) == 1
    f.close()


# ---------------------------------------------------------------- kaputte Datei / sofort speichern
def test_kaputte_kartendatei_wird_gesichert_und_nicht_ueberschrieben(app, projekt, monkeypatch):
    from schriimobox_werkstatt.seiten import karten as karten_seite
    kd = projekt / "sd-karte" / "werkzeug" / "karten.json"
    kd.write_text('{"version": 1, "karten": [ {"titel": "halb', encoding="utf-8")
    alt = kd.read_bytes()
    with pytest.raises(modell.KartendateiKaputt) as fx:
        modell.bestand_fuer_plan(kd.parent / "plan.json", None)
    assert fx.value.sicherung and fx.value.sicherung.read_bytes() == alt
    assert fx.value.sicherung.name.startswith("karten.json.kaputt-")
    s = karten_seite.Seite(None)
    assert s.gesperrt and not s.b_neu_anfangen.isHidden() and not s.teiler.isEnabled()
    assert len(list(kd.parent.glob("karten.json.kaputt-*"))) >= 1
    s._geaendert(); s.speichern_jetzt(); s._speichern()
    assert kd.read_bytes() == alt                         # nicht überschrieben
    # nach Bestätigung neu anfangen
    monkeypatch.setattr(karten_seite, "frage", lambda *a: True)
    s._neu_anfangen()
    assert not s.gesperrt and len(modell.laden(kd).karten) == 7


def test_falscher_aufbau_gilt_als_kaputt(projekt):
    kd = projekt / "sd-karte" / "werkzeug" / "karten.json"
    kd.write_text('{"karten": [{"unbekannt": 1, "ordner": [1, 2]}], "layout": 5}', encoding="utf-8")
    with pytest.raises(modell.KartendateiKaputt):
        modell.bestand_fuer_plan(kd.parent / "plan.json", None)
    kd.write_text('[1, 2]', encoding="utf-8")
    with pytest.raises(modell.KartendateiKaputt):
        modell.bestand_fuer_plan(kd.parent / "plan.json", None)


def test_speichern_jetzt_und_atomar(app, projekt):
    from schriimobox_werkstatt.seiten import karten as karten_seite
    kd = projekt / "sd-karte" / "werkzeug" / "karten.json"
    s = karten_seite.Seite(None)
    s.tabelle.selectRow(0)
    s.f_zusatz.setText("Neu!"); s.f_zusatz.textEdited.emit("Neu!")
    assert s._speicher_zeit.isActive()
    s.verlassen()
    assert not s._speicher_zeit.isActive()
    assert "Neu!" in kd.read_text(encoding="utf-8")
    assert not list(kd.parent.glob("*.tmp"))


# ---------------------------------------------------------------- gedruckt/angelernt beim ersten Anlegen
def test_erstes_anlegen_gilt_als_fertig(projekt):
    plan = projekt / "sd-karte" / "werkzeug" / "plan.json"
    b, neu = modell.bestand_fuer_plan(plan, None)
    assert neu and all(k.gedruckt and k.angelernt for k in b.karten)
    b2, _ = modell.bestand_fuer_plan(plan, None, fertig=False)
    assert not any(k.gedruckt or k.angelernt for k in b2.karten)
    assert not any(k.gedruckt for k in modell.vorschlaege(PLAN))


def test_ergaenzen_neue_ungedruckt_bestehende_unveraendert(projekt):
    plan = projekt / "sd-karte" / "werkzeug" / "plan.json"
    b, _ = modell.bestand_fuer_plan(plan, None)            # alle fertig
    b.karten[2].angelernt = False                          # Nutzer hat eine zurückgesetzt
    vorher = [(k.id, k.gedruckt, k.angelernt) for k in b.karten]
    plan2 = PLAN + [{"nr": 26, "serie": "Neu", "art": "album", "episoden": [
        {"titel": "Neu", "von": 1, "bis": 5, "cover": None, "auf_karte": True}]}]
    neu = modell.fehlende_vorschlaege(b, plan2, None)
    assert len(neu) == 1 and not neu[0].gedruckt and not neu[0].angelernt
    assert [(k.id, k.gedruckt, k.angelernt) for k in b.karten[:-1]] == vorher


def test_seite_erstes_anlegen_und_mehrfach_markieren(app, projekt):
    from PySide6.QtCore import QItemSelectionModel
    from schriimobox_werkstatt.seiten import karten as karten_seite
    kd = projekt / "sd-karte" / "werkzeug" / "karten.json"
    s = karten_seite.Seite(None)                           # offscreen: ohne Rückfrage = fertig
    assert all(k.gedruckt and k.angelernt for k in modell.laden(kd).karten)
    assert s.auswahl == set()                              # nichts zum Drucken vorgewählt
    kd.unlink()
    s.laden(vorhandene_fertig=False)
    assert not any(k.gedruckt for k in modell.laden(kd).karten)
    # drei Zeilen markieren -> gedruckt, dann angelernt, dann Markierung entfernen
    sm = s.tabelle.selectionModel()
    s.tabelle.clearSelection()
    for r in (1, 3, 5):
        sm.select(s.tabelle.model().index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
    ids = {k.id for k in s._markierte_karten()}
    assert len(ids) == 3
    s._markieren(gedruckt=True)
    assert {k.id for k in s.bestand.karten if k.gedruckt} == ids
    s._markieren(angelernt=True)
    assert {k.id for k in s.bestand.karten if k.angelernt} == ids
    s.speichern_jetzt()
    assert sum(k.gedruckt for k in modell.laden(kd).karten) == 3
    s._markieren(gedruckt=False, angelernt=False)
    assert not any(k.gedruckt or k.angelernt for k in s.bestand.karten)
    assert len(s.tabelle.actions()) == 3                   # Kontextmenü


# ---------------------------------------------------------------- Widmung
@pytest.mark.parametrize("text,vorlage,name,box", [
    ("Für Mia’s SchriimoBox", "Für {name}’s {box}", "Mia", "SchriimoBox"),
    ("Für Bens Schriimobox", "Für {name}s {box}", "Ben", "Schriimobox"),
    ("Schriimobox von Lea", "{box} von {name}", "Lea", "Schriimobox"),
    ("Meine Schriimobox", "Meine {box}", "", "Schriimobox"),
])
def test_widmung_migration_erkennt_vorlagen(tmp_path, monkeypatch, text, vorlage, name, box):
    konf = tmp_path / "e.json"
    konf.write_text(json.dumps({"widmung": text}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("SCHRIIMOBOX_WERKSTATT_KONFIG", str(konf))
    e = config.laden()
    assert (e.widmung_vorlage, e.widmung_name, e.widmung_box) == (vorlage, name, box)
    assert e.widmung == text
    assert config.widmung_bilden(e.widmung_name, e.widmung_box, e.widmung_vorlage, e.widmung_eigen) == text
    config._AKTUELL = None


@pytest.mark.parametrize("text", ["Für unsere Schriimobox", "Hallo", "Für Mia's Box"])
def test_widmung_migration_sonst_eigener_text(text):
    e = config.Einstellungen(widmung=text)
    config.widmung_abgleichen(e)
    assert e.widmung_vorlage == "eigen" and e.widmung_eigen == text and e.widmung == text


def test_widmung_bilden():
    b = config.widmung_bilden
    assert b("Mia", "Schriimobox", "Für {name}s {box}") == "Für Mias Schriimobox"
    assert b("Mia", "Schriimobox", "Für {name}’s {box}") == "Für Mia’s Schriimobox"
    assert b("Mia", "", "{box} von {name}") == "Schriimobox von Mia"          # leere Box -> Standard
    assert b("", "Schriimobox", "Für {name}s {box}") == "Meine Schriimobox"   # ohne Namen
    assert b("Mia", "Schriimobox", "keine") == ""
    assert b("Mia", "Schriimobox", "eigen", "  Frei  ") == "Frei"
    e = config.Einstellungen()
    assert e.widmung == "" and e.widmung_vorlage == "keine" and e.widmung_box == "Schriimobox"
    assert config.widmung_setzen(e, "Ben", "Schriimobox", "{box} von {name}") == e.widmung == "Schriimobox von Ben"


def test_widmung_auf_der_seite(app, projekt):
    from schriimobox_werkstatt.seiten import karten as karten_seite
    s = karten_seite.Seite(None)
    e = config.aktuell()
    assert e.widmung == "Für unsere Schriimobox" and s.w_vorlage.currentData() == "eigen"
    assert not s.w_eigen.isHidden() and "Für unsere Schriimobox" in s.w_ergebnis.text()
    s.w_vorlage.setCurrentIndex(s.w_vorlage.findData("keine"))
    assert e.widmung == ""
    s.w_name.setText("Mia"); s.w_name.textEdited.emit("Mia")      # Name tippen -> Namens-Form
    assert e.widmung == "Für Mias Schriimobox" and "Mias" in s.w_ergebnis.text()
    s.w_vorlage.setCurrentIndex(s.w_vorlage.findData("Für {name}’s {box}"))
    assert e.widmung == "Für Mia’s Schriimobox"
    assert s._widmung_zeit.isActive()
    s.verlassen()                                                   # sofort in die Einstellungsdatei
    roh = json.loads(config.datei().read_text(encoding="utf-8"))
    assert roh["widmung"] == "Für Mia’s Schriimobox" and roh["widmung_name"] == "Mia"
    assert roh["widmung_vorlage"] == "Für {name}’s {box}"
    assert config.laden().widmung == "Für Mia’s Schriimobox"
