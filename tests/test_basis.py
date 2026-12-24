import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--no-sandbox")
import pytest
from schriimobox_werkstatt import config


@pytest.fixture
def konfig(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHRIIMOBOX_WERKSTATT_KONFIG", str(tmp_path / "e.json"))
    config._AKTUELL = None
    yield tmp_path
    config._AKTUELL = None


def test_konfig_speichern_laden(konfig):
    e = config.laden()
    assert e.projekt == "" and e.pfad_platine is None
    e.projekt = str(konfig / "p"); e.widmung = "Hallo"; e.audio["lufs"] = -20.0
    config.speichern(e)
    e2 = config.laden()
    assert e2.widmung == "Hallo" and e2.audio["lufs"] == -20.0
    assert e2.audio["bitrate_k"] == 128
    assert e2.pfad_platine == konfig / "p" / "platine"


def test_abgeleitet_und_ueberschrieben(konfig):
    e = config.Einstellungen(projekt="/x", cover="/y/c")
    assert str(e.pfad_cover) == "/y/c" and str(e.pfad_firmware) == "/x/firmware"


def test_anleitung_suche():
    from schriimobox_werkstatt.seiten import anleitung as a
    k = a.lade_kapitel()
    ids = {x["id"] for x in k}
    assert {"uebersicht", "w-sdkarte", "hilfe-werkstatt"} <= ids
    t = a.suche(k, "dialout")
    assert t and t[0]["id"] == "hilfe-werkstatt"
    assert a.suche(k, "Kopfhörer")
    assert a.suche(k, "qqqxyz") == []
    # alle internen Links zeigen auf vorhandene Kapitel/Seiten
    import re
    from schriimobox_werkstatt.seiten import REIHENFOLGE
    for x in k:
        for z in re.findall(r'href="kapitel:([^"#]+)', x["html"]):
            assert z in ids, (x["id"], z)
        for z in re.findall(r'href="werkstatt:([^"]+)', x["html"]):
            assert z in REIHENFOLGE, (x["id"], z)


def test_hauptfenster(konfig):
    from PySide6.QtWidgets import QApplication
    from schriimobox_werkstatt.app import Hauptfenster, Fehlerseite
    app = QApplication.instance() or QApplication([])
    f = Hauptfenster()
    for n in ("uebersicht", "einstellungen", "anleitung"):
        assert not isinstance(f.seiten[n], Fehlerseite), n
    f.seiten["uebersicht"].betreten()
    f.gehe_zu("anleitung")
    assert f.stapel.currentWidget() is f.seiten["anleitung"]
    a = f.seiten["anleitung"]
    a._link(__import__("PySide6.QtCore", fromlist=["QUrl"]).QUrl("werkstatt:einstellungen"))
    assert f.stapel.currentWidget() is f.seiten["einstellungen"]
    f.close()


def test_anleitung_gestaltung():
    """Jedes Kapitel wird als ganze Seite gebaut; Bilder und Links stimmen."""
    import re
    from schriimobox_werkstatt.seiten import anleitung as a
    from schriimobox_werkstatt.webansicht import daten_pfad
    k = a.lade_kapitel()
    assert k[0]["id"] == "start"
    basis = daten_pfad("anleitung")
    ids = {x["id"] for x in k}
    for x in k:
        h = a.kapitel_html(x["id"], k)
        assert h.startswith("<!doctype html>") and "<!--kacheln-->" not in h, x["id"]
        assert "class='kopf'" in h or x["id"] == "start"
        for src in re.findall(r"src=['\"]([^'\"]+)['\"]", h):
            assert (basis / src).resolve().is_file(), (x["id"], src)
        for z in re.findall(r"href=['\"]kapitel:([^'\"#]+)", h):
            assert z in ids, (x["id"], z)
        e = a.kapitel_ersatz_html(x["id"], k)
        assert "<!--" not in e
    start = a.kapitel_html("start", k)
    assert all(f"kapitel:{x['id']}'" in start for x in k if x["ebene"] == 1)
    # Tasten wie an der Box
    assert "taste gruen" in a.kapitel_html("uebersicht", k)


def _anleitung_seite(monkeypatch, ohne_web: bool):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QUrl
    if ohne_web:
        monkeypatch.setenv("SCHRIIMOBOX_OHNE_WEBENGINE", "1")
    app = QApplication.instance() or QApplication([])
    from schriimobox_werkstatt.seiten.anleitung import Seite
    from schriimobox_werkstatt.webansicht import warte_geladen

    class F:
        ziel = None
        def status(self, t): pass
        def gehe_zu(self, n): F.ziel = n
    s = Seite(F())
    assert s.browser.ist_web is (not ohne_web)
    assert warte_geladen(s.browser)
    s.browser.link.emit(QUrl("kapitel:anlernen"))
    assert s.aktuell_id == "anlernen" and warte_geladen(s.browser)
    assert "Schritt für Schritt" in s.browser.text()
    s.browser.link.emit(QUrl("werkstatt:firmware"))
    assert F.ziel == "firmware"
    s._gehe_verlauf(-1)
    assert s.aktuell_id == "start"
    s._suchen("dialout")
    s._treffer_klick(s.treffer.item(0))
    assert s.aktuell_id == "hilfe-werkstatt"
    return s, app


def test_anleitung_web(konfig, monkeypatch):
    from schriimobox_werkstatt import webansicht
    if not webansicht.verfuegbar():
        pytest.skip("Qt WebEngine fehlt")
    s, app = _anleitung_seite(monkeypatch, ohne_web=False)
    # Klick auf einen Link in der Seite kommt über die Konsole an
    erg = []
    s.browser.link.connect(lambda u: erg.append(u.toString()))
    s.browser.js("document.querySelector(\"a[href^='kapitel:']\").click()")
    from PySide6.QtCore import QElapsedTimer
    t = QElapsedTimer(); t.start()
    while not erg and t.elapsed() < 5000:
        app.processEvents()
    assert erg and erg[0].startswith("kapitel:")


def test_anleitung_ersatzbrowser(konfig, monkeypatch):
    s, _ = _anleitung_seite(monkeypatch, ohne_web=True)
    assert "Probleme mit der Werkstatt" in s.browser.text()
