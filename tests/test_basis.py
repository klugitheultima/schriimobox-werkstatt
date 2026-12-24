import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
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
