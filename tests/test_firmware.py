"""Tests für die Firmware-Logik und -Seite (ohne Nano, ohne Flashen)."""
from __future__ import annotations
import difflib
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from schriimobox_werkstatt import config
from schriimobox_werkstatt.firmware import geraete, optionen, quelle, varianten

# Optional: SCHRIIMOBOX_TEST_FIRMWARE = Ordner mit TonUINO-TNG/ (Klon) und schriimobox.patch
_FW = Path(os.environ.get("SCHRIIMOBOX_TEST_FIRMWARE", "/nicht/vorhanden"))
KLON = _FW / "TonUINO-TNG"
PATCH_KANDIDATEN = [_FW / "schriimobox.patch"]
PATCH = next((p for p in PATCH_KANDIDATEN if p.is_file()), None)
HAT_GIT = shutil.which("git") is not None
HAT_KLON = HAT_GIT and quelle.ist_klon(KLON) and subprocess.run(
    ["git", "-C", str(KLON), "cat-file", "-e", quelle.TNG_COMMIT + "^{commit}"], capture_output=True).returncode == 0


@pytest.fixture(autouse=True)
def eigene_konfig(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHRIIMOBOX_WERKSTATT_KONFIG", str(tmp_path / "konfig.json"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "daten"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    config._AKTUELL = None
    config.laden()
    yield
    config._AKTUELL = None


# --------------------------------------------------------------------------
# Optionen auf einer kleinen, nachgebauten constants.hpp
# --------------------------------------------------------------------------
MINI_CONSTANTS = """\
//#define THREEBUTTONS
//#define HPJACKDETECT

#ifdef HPJACKDETECT
inline constexpr uint8_t       dfPlayer_noHeadphoneJackDetect     = D8;
inline constexpr levelType     dfPlayer_noHeadphoneJackDetectType = levelType::activeLow;
#endif
//#define DFMiniMp3_T_CHIP_GD3200B
//#define DFMiniMp3_T_CHIP_LISP3
#define DFMiniMp3_T_CHIP_Mp3ChipIncongruousNoAck
//#define MRFC522_RX_GAIN RxGain_18dB
//#define MRFC522_RX_GAIN RxGain_43dB
//#define ROTARY_ENCODER
//#define ROTARY_ENCODER_LONGPRESS
//#define BAT_VOLTAGE_MEASUREMENT
inline constexpr uint8_t voltageMeasurementPin         = A5;
#ifdef TonUINO_Classic
inline constexpr float   voltageMeasurementCorrection  = 1.960; // Spannungsteiler 100k/100k
#endif
// for Li-Ion
inline constexpr float   batVoltageLow                 = 2.95;
// for Li-PO
//inline constexpr float   batVoltageLow                 = 3.40;
inline constexpr uint8_t       shutdownPin      = 7;
inline constexpr uint8_t       openAnalogPin    = A7;
inline constexpr uint8_t       openAnalogPin    = A7; // zweites Vorkommen (AiO) bleibt
"""
MINI_SETTINGS = "  spkMaxVolume         = 25;\n  standbyTimer         =  0;\n"
MINI_LOGGER = "DEFINE_LOGGER(tonuino_log   , s_debug  , void);\n"


@pytest.fixture
def mini(tmp_path):
    d = tmp_path / "mini"
    (d / "src").mkdir(parents=True)
    (d / "src/constants.hpp").write_text(MINI_CONSTANTS, encoding="utf-8")
    (d / "src/settings.cpp").write_text(MINI_SETTINGS, encoding="utf-8")
    (d / "src/logger.hpp").write_text(MINI_LOGGER, encoding="utf-8")
    return d


def test_mini_lesen(mini):
    w = optionen.lesen(mini)
    assert w["HPJACKDETECT"] is False
    assert w["HPJACK_PEGEL"] == "levelType::activeLow"
    assert w["MP3_CHIP"] == "DFMiniMp3_T_CHIP_Mp3ChipIncongruousNoAck"
    assert w["RFID_GAIN"] == ""
    assert w["BAT_LOW"] == 2.95           # auskommentierte LiPo-Zeile zählt nicht
    assert w["BAT_KORREKTUR"] == 1.96
    assert w["PIN_AUS"] == "D7"           # "7" wird als D7 gelesen
    assert w["LAUT_MAX"] == 25 and w["STANDBY"] == 0
    assert w["LOG"] == "s_debug"


def test_mini_anwenden(mini):
    geaendert = optionen.anwenden(mini, {
        "HPJACKDETECT": True, "HPJACK_PEGEL": "levelType::activeHigh", "MP3_CHIP": "DFMiniMp3_T_CHIP_LISP3",
        "RFID_GAIN": "MRFC522_RX_GAIN RxGain_43dB", "ROTARY_ENCODER": True, "BAT_LOW": 3.4,
        "BAT_KORREKTUR": 2.0, "PIN_ZUFALL": "A6", "PIN_AUS": "D7", "LAUT_MAX": 20, "STANDBY": 15, "LOG": "s_warning",
    })
    t = (mini / "src/constants.hpp").read_text(encoding="utf-8")
    assert "\n#define HPJACKDETECT\n" in t
    assert "dfPlayer_noHeadphoneJackDetectType = levelType::activeHigh;" in t
    assert "\n#define DFMiniMp3_T_CHIP_LISP3\n" in t
    assert "\n//#define DFMiniMp3_T_CHIP_Mp3ChipIncongruousNoAck\n" in t
    assert "\n#define MRFC522_RX_GAIN RxGain_43dB\n" in t and "//#define MRFC522_RX_GAIN RxGain_18dB" in t
    assert "\n#define ROTARY_ENCODER\n" in t and "//#define ROTARY_ENCODER_LONGPRESS" in t
    assert "batVoltageLow                 = 3.4;" in t
    assert "//inline constexpr float   batVoltageLow                 = 3.40;" in t
    assert "voltageMeasurementCorrection  = 2.0; // Spannungsteiler" in t
    assert t.count("openAnalogPin    = A6;") == 1 and t.count("openAnalogPin    = A7;") == 1
    assert "shutdownPin      = 7;" in t        # gleicher Pin -> Zeile unverändert
    assert "PIN_AUS" not in geaendert
    assert "spkMaxVolume         = 20;" in (mini / "src/settings.cpp").read_text()
    assert "standbyTimer         =  15;" in (mini / "src/settings.cpp").read_text() or \
           "standbyTimer         = 15;" in (mini / "src/settings.cpp").read_text()
    assert "s_warning" in (mini / "src/logger.hpp").read_text()
    # zweites Anwenden ändert nichts mehr
    assert optionen.anwenden(mini, optionen.lesen(mini)) == []
    # zurückschalten
    optionen.anwenden(mini, {"HPJACKDETECT": False, "MP3_CHIP": ""})
    t = (mini / "src/constants.hpp").read_text(encoding="utf-8")
    assert "\n//#define HPJACKDETECT\n" in t and "#define DFMiniMp3_T_CHIP_LISP3" in t
    assert optionen.lesen(mini)["MP3_CHIP"] == ""


def test_ungueltige_werte(mini):
    with pytest.raises(optionen.OptionFehler):
        optionen.anwenden(mini, {"LAUT_MAX": 99})
    with pytest.raises(optionen.OptionFehler):
        optionen.anwenden(mini, {"PIN_ZUFALL": "B9"})
    with pytest.raises(optionen.OptionFehler):
        optionen.anwenden(mini, {"MP3_CHIP": "QUATSCH"})
    (mini / "src/constants.hpp").write_text("// leer\n")
    with pytest.raises(optionen.OptionFehler):
        optionen.anwenden(mini, {"HPJACKDETECT": True})


def test_umgebung():
    assert optionen.umgebung("TonUINO_Classic", "3") == "TonUINO_Classic_3"
    assert optionen.umgebung("TonUINO_Every_4808", "5") == "TonUINO_Every4808_5"
    with pytest.raises(optionen.OptionFehler):
        optionen.umgebung("Esp32", "3")
    assert optionen.umgebungen_in("[env]\n[env:A_3]\nx=1\n[env:B_5]\n") == ["A_3", "B_5"]


def test_pruefen_warnt():
    w = optionen.pruefen(dict(optionen.VORLAGE_SCHRIIMOBOX, LAUT_MIN=30, PIN_ZUFALL="A7", QUIZ_GAME=True))
    assert any("kleinste" in x for x in w)
    assert any("A7" in x and "doppelt" in x for x in w)
    assert any("Spiele" in x for x in w)
    assert optionen.pruefen(optionen.VORLAGE_SCHRIIMOBOX) == []


# --------------------------------------------------------------------------
# Echte constants.hpp (Kopie aus dem Klon)
# --------------------------------------------------------------------------
@pytest.mark.skipif(not HAT_KLON, reason="kein TonUINO-TNG-Klon mit Commit d527ca5")
def test_vorlage_tng_entspricht_original(tmp_path):
    v = quelle.arbeitskopie_bereiten(KLON, quelle.TNG_COMMIT, {}, None, tmp_path / "a", tmp_path / "o")
    assert optionen.lesen(v.ordner) == {k: optionen.VORLAGE_TNG[k] for k in optionen.NACH_KEY}
    v = quelle.arbeitskopie_bereiten(KLON, quelle.TNG_COMMIT, optionen.VORLAGE_TNG, None, tmp_path / "a", tmp_path / "o")
    assert v.geaendert == [] and quelle.unterschiede(tmp_path / "o", tmp_path / "a") == ""
    assert not (tmp_path / "a/sd-card").exists()     # MP3s werden nicht mitkopiert
    assert v.umgebung == "TonUINO_Classic_3"


@pytest.mark.skipif(not (HAT_KLON and PATCH), reason="Klon oder schriimobox.patch fehlt")
def test_vorlage_schriimobox_entspricht_patch(tmp_path):
    v = quelle.arbeitskopie_bereiten(KLON, quelle.TNG_COMMIT, optionen.VORLAGE_SCHRIIMOBOX, PATCH,
                                     tmp_path / "a", tmp_path / "o")
    assert v.patch == quelle.EINSPIELBAR
    assert v.geaendert == []
    assert optionen.lesen(v.ordner) == {k: optionen.VORLAGE_SCHRIIMOBOX[k] for k in optionen.NACH_KEY}
    diff = quelle.unterschiede(tmp_path / "o", tmp_path / "a")
    assert "+#define HPJACKDETECT // Schriimobox" in diff
    # Klon selbst bleibt unangetastet: nur in der Arbeitskopie geändert
    assert quelle.patch_zustand(v.ordner, PATCH) == quelle.EINGESPIELT


@pytest.mark.skipif(not HAT_KLON, reason="kein TonUINO-TNG-Klon")
def test_arbeitskopie_behaelt_pio_und_erneuert_rest(tmp_path):
    a = tmp_path / "a"
    quelle.arbeitskopie_bereiten(KLON, quelle.TNG_COMMIT, {}, None, a, tmp_path / "o")
    (a / ".pio").mkdir(); (a / ".pio/merker").write_text("x")
    (a / "src/fremd.cpp").write_text("x")
    quelle.arbeitskopie_bereiten(KLON, quelle.TNG_COMMIT, {"HPJACKDETECT": True}, None, a, tmp_path / "o")
    assert (a / ".pio/merker").exists() and not (a / "src/fremd.cpp").exists()
    assert "+#define HPJACKDETECT" in quelle.unterschiede(tmp_path / "o", a)


@pytest.mark.skipif(not HAT_KLON, reason="kein TonUINO-TNG-Klon")
def test_unbekannter_commit(tmp_path):
    with pytest.raises(quelle.QuellFehler, match="unbekannt"):
        quelle.arbeitskopie_bereiten(KLON, "0000000deadbeef", {}, None, tmp_path / "a", tmp_path / "o")


# --------------------------------------------------------------------------
# Patch-Erkennung (kleiner künstlicher Patch)
# --------------------------------------------------------------------------
@pytest.mark.skipif(not HAT_GIT, reason="git fehlt")
def test_patch_erkennung(tmp_path):
    d = tmp_path / "quelle"; (d / "src").mkdir(parents=True)
    alt = "zeile 1\n//#define HPJACKDETECT\nzeile 3\n"
    neu = "zeile 1\n#define HPJACKDETECT // Schriimobox\nzeile 3\n"
    (d / "src/constants.hpp").write_text(alt)
    p = tmp_path / "test.patch"
    p.write_text("diff --git a/src/constants.hpp b/src/constants.hpp\n" + "".join(difflib.unified_diff(
        alt.splitlines(True), neu.splitlines(True), "a/src/constants.hpp", "b/src/constants.hpp")))
    assert quelle.patch_dateien(p) == ["src/constants.hpp"]
    assert quelle.patch_zustand(d, p) == quelle.EINSPIELBAR
    assert quelle.patch_einspielen(d, p) == quelle.EINSPIELBAR
    assert (d / "src/constants.hpp").read_text() == neu
    assert quelle.patch_zustand(d, p) == quelle.EINGESPIELT
    assert quelle.patch_einspielen(d, p) == quelle.EINGESPIELT     # zweimal schadet nicht
    (d / "src/constants.hpp").write_text("ganz anders\n")
    assert quelle.patch_zustand(d, p) == quelle.PASST_NICHT
    with pytest.raises(quelle.QuellFehler):
        quelle.patch_einspielen(d, p)


@pytest.mark.skipif(not (HAT_KLON and PATCH), reason="Klon oder Patch fehlt")
def test_patch_im_klon_erkannt():
    # Der Klon des Nutzers hat den Patch (über flash.sh) schon im Arbeitsbaum – oder noch nicht.
    assert quelle.patch_zustand(KLON, PATCH) in (quelle.EINGESPIELT, quelle.EINSPIELBAR)


def test_patch_pfad_aus_projekt(tmp_path):
    e = config.aktuell()
    (tmp_path / "proj/firmware").mkdir(parents=True)
    e.projekt = str(tmp_path / "proj")
    assert quelle.patch_pfad() is None
    (tmp_path / "proj/firmware/schriimobox.patch").write_text("x")
    assert quelle.patch_pfad() == tmp_path / "proj/firmware/schriimobox.patch"
    e.firmware_optionen["patch_datei"] = str(tmp_path / "anders.patch")
    assert quelle.patch_pfad() == tmp_path / "anders.patch"


def test_eeprom_projekt_wird_bereitgestellt():
    p = quelle.eeprom_projekt()
    assert (p / "platformio.ini").read_text().startswith("[env:nano]")
    assert "EEPROM.update" in (p / "src/main.cpp").read_text()
    assert quelle.eeprom_hex(p) == p / ".pio/build/nano/firmware.hex"
    assert str(p).startswith(str(config.daten_ordner()))


# --------------------------------------------------------------------------
# Ports, Rechte, avrdude, PlatformIO-Ausgabe
# --------------------------------------------------------------------------
def _port(device, description, vid=None, pid=None, hwid=""):
    return SimpleNamespace(device=device, description=description, vid=vid, pid=pid, hwid=hwid, product=None)


def test_port_liste_mock():
    roh = [_port("/dev/ttyS0", "n/a"),
           _port("/dev/ttyACM0", "Irgendwas", 0x1234, 0x0001),
           _port("/dev/ttyUSB0", "USB2.0-Serial", 0x1A86, 0x7523),
           _port("COM7", "USB-SERIAL CH340 (COM7)")]
    ps = geraete.ports(lambda: roh)
    namen = [p.geraet for p in ps]
    if os.name != "nt":
        assert "/dev/ttyS0" not in namen
    assert namen[:2] == ["/dev/ttyUSB0", "COM7"]        # Nanos zuerst
    assert ps[0].wandler == "CH340" and ps[1].wandler == "CH340"
    assert ps[0].wahrscheinlich_nano and "wahrscheinlich der Nano" in ps[0].anzeige()
    acm = next(p for p in ps if p.geraet == "/dev/ttyACM0")
    assert not acm.wahrscheinlich_nano and "Irgendwas" in acm.anzeige()
    assert geraete.ports(lambda: []) == []


def test_zugriff_fehlender_port():
    z = geraete.zugriff_pruefen("/dev/ttyGIBTSNICHT99")
    if os.name != "nt":
        assert not z.ok and "nicht" in z.text


def test_avrdude_befehl():
    b = geraete.avrdude_befehl("avrdude", "/dev/ttyUSB0", 57600, "/x/firmware.hex")
    assert b == ["avrdude", "-p", "atmega328p", "-c", "arduino", "-P", "/dev/ttyUSB0", "-b", "57600", "-D",
                 "-U", "flash:w:/x/firmware.hex:i"]
    b = geraete.avrdude_befehl("avrdude", "COM3", 115200, Path("/y/f.hex"), conf="/etc/avrdude.conf")
    assert b[1:3] == ["-C", "/etc/avrdude.conf"] and "115200" in b and b[-1] == "flash:w:/y/f.hex:i"


def test_bauds():
    assert geraete.bauds("auto") == [115200, 57600]          # wie flash.sh
    assert geraete.bauds("auto", 57600) == [57600, 115200]   # zuletzt geklappte zuerst
    assert geraete.bauds(57600) == [57600]
    assert geraete.bauds("115200") == [115200]


def test_avrdude_deuten():
    ok, t = geraete.avrdude_deuten("avrdude: verifying ...\navrdude: 30022 bytes of flash verified\n")
    assert ok and "30.022" in t
    ok, t = geraete.avrdude_deuten("avrdude: stk500_recv(): programmer is not responding")
    assert not ok and "Bootloader" in t
    ok, t = geraete.avrdude_deuten("avrdude: ser_open(): can't open device \"/dev/ttyUSB0\": Permission denied")
    assert not ok and "Zugriff" in t


def test_groesse_lesen():
    gut = ("RAM:   [=======   ]  71.1% (used 1456 bytes from 2048 bytes)\n"
           "Flash: [==========]  97.7% (used 30022 bytes from 30720 bytes)\n")
    g = geraete.groesse_lesen(gut)
    assert (g.flash_benutzt, g.flash_max, g.ram_benutzt, g.ram_max) == (30022, 30720, 1456, 2048)
    assert not g.zu_gross and "97.7 %" in g.text()
    zu = "Flash: [==========]  108.7% (used 33390 bytes from 30720 bytes)\n"
    assert geraete.groesse_lesen(zu).zu_gross
    linker = "ld: region `text' overflowed by 810 bytes\n"
    g = geraete.groesse_lesen(linker)
    assert g.zu_gross and g.zu_gross_um == 810


def test_pio_befehl():
    assert geraete.pio_bau_befehl("pio", Path("/b"), "TonUINO_Classic_3") == \
        ["pio", "run", "-d", "/b", "-e", "TonUINO_Classic_3"]
    assert geraete.pio_bau_befehl("pio", Path("/e")) == ["pio", "run", "-d", "/e"]


# --------------------------------------------------------------------------
# Seite im Hauptfenster (offscreen)
# --------------------------------------------------------------------------
@pytest.fixture
def qapp(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_seite_im_hauptfenster(qapp, monkeypatch):
    monkeypatch.setattr(geraete, "ports", lambda quelle=None: [geraete.Port("/dev/ttyFAKE0", "USB2.0-Serial", "CH340")])
    from schriimobox_werkstatt.app import Hauptfenster
    from schriimobox_werkstatt.seiten import firmware
    f = Hauptfenster()
    s = f.seiten["firmware"]
    assert isinstance(s, firmware.Seite), getattr(s, "TITEL", s)
    f.gehe_zu("firmware"); qapp.processEvents()
    assert s.port_wahl.currentData() == "/dev/ttyFAKE0"
    # Eingebaute Varianten, Schriimobox zuerst
    namen = [s.var_wahl.itemData(i) for i in range(s.var_wahl.count())]
    assert namen == ["Schriimobox", "TNG-Standard"] and s.v.eingebaut == varianten.SCHRIIMOBOX
    assert s.werte() == {k: optionen.VORLAGE_SCHRIIMOBOX[k] for k in s.werte()}
    assert not s.b_del.isEnabled()                       # eingebaut -> nicht löschbar
    # Variante wechseln -> Formular zeigt deren Werte, Änderungen gehören zur Variante
    s.var_wahl.setCurrentIndex(1); s._variante_gewaehlt()
    assert s.v.eingebaut == varianten.TNG and s.werte()["HPJACKDETECT"] is False
    s._felder["LAUT_MAX"].setValue(20)
    assert varianten.laden(s.v.ordner).werte["LAUT_MAX"] == 20
    s.var_wahl.setCurrentIndex(0); s._variante_gewaehlt()
    assert s.werte()["LAUT_MAX"] == 25
    assert config.aktuell().firmware_optionen["variante"] == "Schriimobox"
    # Port-Abfrage läuft nur, solange die Seite angezeigt wird
    assert s.zeitgeber.isActive()
    f.gehe_zu("einstellungen"); qapp.processEvents()
    assert not s.zeitgeber.isActive()
    s._monitor_beim_verlassen = True
    monkeypatch.setattr(s, "monitor_start", lambda: setattr(s, "_gestartet", True))
    f.gehe_zu("firmware"); qapp.processEvents()
    assert s.zeitgeber.isActive() and getattr(s, "_gestartet", False) and not s._monitor_beim_verlassen
    # abhängige Felder werden gesperrt
    s._felder["BAT_VOLTAGE_MEASUREMENT"].setChecked(False)
    assert not s._felder["BAT_LOW"].isEnabled()
    s.abbrechen_fuer_ende()
    f.close()


def test_kopfhoerer_lautstaerke_alle_treffer(tmp_path):
    # hpMax/Min/InitVolume stehen in settings.cpp zweimal (resetSettings + Migrationszweig)
    d = tmp_path / "s"; (d / "src").mkdir(parents=True)
    (d / "src/settings.cpp").write_text(
        "void reset() {\n  hpMaxVolume          = 25;\n  hpMinVolume          =  5;\n  hpInitVolume         = 15;\n}\n"
        "  if (hpMaxVolume == 255 || hpMaxVolume == 0) {\n    hpMaxVolume          = 25;\n"
        "    hpMinVolume          =  5;\n    hpInitVolume         = 15;\n  }\n", encoding="utf-8")
    assert optionen.anwenden(d, {"KH_MAX": 20, "KH_MIN": 3, "KH_START": 10}) == ["KH_MAX", "KH_MIN", "KH_START"]
    t = (d / "src/settings.cpp").read_text()
    assert t.count("hpMaxVolume          = 20;") == 2 and "= 25;" not in t
    assert t.count("hpMinVolume          =  3;") == 2 and t.count("hpInitVolume         = 10;") == 2
    assert "hpMaxVolume == 255 || hpMaxVolume == 0" in t        # Bedingung unangetastet
    assert optionen.anwenden(d, {"KH_MAX": 20}) == []


@pytest.mark.skipif(not HAT_KLON, reason="kein TonUINO-TNG-Klon")
def test_kopfhoerer_lautstaerke_echt(tmp_path):
    v = quelle.arbeitskopie_bereiten(KLON, quelle.TNG_COMMIT, dict(optionen.VORLAGE_TNG, KH_MAX=22), None,
                                     tmp_path / "a", tmp_path / "o")
    t = (v.ordner / "src/settings.cpp").read_text()
    assert t.count("hpMaxVolume          = 22;") == 2


def _seite(qapp, monkeypatch, projekt=None):
    monkeypatch.setattr(geraete, "ports", lambda quelle=None: [geraete.Port("/dev/ttyFAKE0", "USB2.0-Serial", "CH340")])
    if projekt:
        config.aktuell().projekt = str(projekt)
    from schriimobox_werkstatt.seiten import firmware
    return firmware.Seite(SimpleNamespace(status=lambda *a, **k: None))


def test_patch_aus_wird_nicht_ungefragt_gespeichert(qapp, monkeypatch, tmp_path):
    proj = tmp_path / "proj"; (proj / "firmware").mkdir(parents=True)
    s = _seite(qapp, monkeypatch, proj)          # erster Start: noch kein Patch da
    assert s.v.eingebaut == varianten.SCHRIIMOBOX and not s.patch_an.isChecked()
    assert varianten.laden(s.v.ordner).patch_nutzen is None      # nichts entschieden, nichts gespeichert
    (proj / "firmware/schriimobox.patch").write_text("x")
    s.betreten()                                  # Patch taucht auf -> automatisch an
    assert s.patch_an.isChecked()
    assert varianten.laden(s.v.ordner).patch_nutzen is None
    s.patch_an.click()                            # Nutzer schaltet bewusst ab -> wird gespeichert + Warnung
    assert varianten.laden(s.v.ordner).patch_nutzen is False
    assert s.PATCH_AUS_WARNUNG in s.warn_lab.text()
    s.betreten()
    assert not s.patch_an.isChecked()


def test_eeprom_reihenfolge_erst_bauen(qapp, monkeypatch):
    s = _seite(qapp, monkeypatch)
    folge = []

    def schritt(name):
        return lambda *a, **k: (folge.append(name), s._weiter(True))
    monkeypatch.setattr(s, "_s_vorbereiten", schritt("vorbereiten"))
    monkeypatch.setattr(s, "_s_bauen_firmware", schritt("firmware bauen"))
    monkeypatch.setattr(s, "_s_bauen_eeprom", schritt("löscher bauen"))
    monkeypatch.setattr(s, "_s_warten", schritt("warten"))
    monkeypatch.setattr(s, "_s_aufspielen", lambda hex_fn, was="Firmware": (folge.append(f"aufspielen {was}"),
                                                                           s._weiter(True)))
    s._starte(s._eeprom_schritte(), "EEPROM löschen")
    assert folge == ["vorbereiten", "firmware bauen", "löscher bauen", "aufspielen EEPROM-Löscher",
                     "warten", "aufspielen Firmware"]
    assert s.beschaeftigt() == ""


def test_eeprom_baufehler_fasst_nano_nicht_an(qapp, monkeypatch):
    s = _seite(qapp, monkeypatch)
    folge = []
    monkeypatch.setattr(s, "_s_vorbereiten", lambda: (folge.append("vorbereiten"), s._weiter(True)))
    monkeypatch.setattr(s, "_s_bauen_firmware", lambda: (folge.append("bauen"), s._weiter(False)))
    monkeypatch.setattr(s, "_s_aufspielen", lambda *a, **k: folge.append("aufspielen"))
    s._starte(s._eeprom_schritte(), "EEPROM löschen")
    assert folge == ["vorbereiten", "bauen"]


def test_beschaeftigt_und_ende(qapp, monkeypatch):
    s = _seite(qapp, monkeypatch)
    assert s.beschaeftigt() == "" and s.b_diff.isEnabled()
    s._starte([lambda: None], "Bauen")            # Schritt startet, endet aber nicht
    assert s.beschaeftigt() and not s.b_diff.isEnabled() and not s.b_eeprom.isEnabled()
    s._taetigkeit = "Firmware wird auf den Nano aufgespielt"
    assert s.beschaeftigt() == "Firmware wird auf den Nano aufgespielt"
    s._monitor_wieder = True
    s.abbrechen_fuer_ende()
    assert s.beschaeftigt() == "" and s.b_diff.isEnabled()
    assert not s.zeitgeber.isActive() and not s.monitor_laeuft() and not s._monitor_beim_verlassen



# --------------------------------------------------------------------------
# Varianten
# --------------------------------------------------------------------------
def _mini_patch(tmp_path, alt="//#define HPJACKDETECT\n", neu="#define HPJACKDETECT\n", name="mein.patch"):
    p = tmp_path / name
    p.write_text("diff --git a/src/constants.hpp b/src/constants.hpp\n" + "".join(difflib.unified_diff(
        ("zeile\n" + alt).splitlines(True), ("zeile\n" + neu).splitlines(True),
        "a/src/constants.hpp", "b/src/constants.hpp")))
    return p


def test_eingebaute_varianten_und_migration(tmp_path):
    fo = config.aktuell().firmware_optionen
    fo.update(werte={"LAUT_MAX": 21, "platine": "TonUINO_Classic", "unsinn": 1}, patch_nutzen=False,
              patch_datei=str(tmp_path / "alt.patch"), commit="abc1234")
    vs = varianten.alle()
    assert [v.eingebaut for v in vs] == [varianten.SCHRIIMOBOX, varianten.TNG]
    sb = vs[0]
    assert sb.werte["LAUT_MAX"] == 21 and sb.werte["HPJACKDETECT"] is True and "unsinn" not in sb.werte
    assert sb.patch_nutzen is False and sb.patch_extern == str(tmp_path / "alt.patch") and sb.commit == "abc1234"
    assert fo["varianten_migriert"] and fo["variante"] == sb.kennung
    assert fo["werte"]["LAUT_MAX"] == 21                   # alte Einträge bleiben erhalten
    assert vs[1].werte == optionen.VORLAGE_TNG and vs[1].patch_nutzen is False
    # zweiter Start: nichts doppelt, Migration nicht nochmal
    fo["werte"] = {"LAUT_MAX": 5}
    assert len(varianten.alle()) == 2 and varianten.alle()[0].werte["LAUT_MAX"] == 21
    with pytest.raises(varianten.VariantenFehler):
        varianten.loeschen(sb)


def test_schriimobox_nutzt_projekt_patch(tmp_path):
    (tmp_path / "proj/firmware").mkdir(parents=True)
    config.aktuell().projekt = str(tmp_path / "proj")
    sb = varianten.alle()[0]
    assert sb.patch_datei() is None and not sb.patch_aktiv() and sb.patch_zum_bauen() is None
    (tmp_path / "proj/firmware/schriimobox.patch").write_text("x")
    assert sb.patch_datei() == tmp_path / "proj/firmware/schriimobox.patch" and sb.patch_aktiv()
    sb.patch_nutzen = True
    (tmp_path / "proj/firmware/schriimobox.patch").unlink()
    with pytest.raises(quelle.QuellFehler, match="keine"):
        sb.patch_zum_bauen()


def test_import_patch_export_rundreise(tmp_path):
    p = _mini_patch(tmp_path)
    erg = varianten.importieren(p)                        # kein Klon -> nicht prüfbar, aber angelegt
    v = erg.variante
    assert v.name == "mein" and v.eigener_patch and v.patch_aktiv() and erg.zustand == ""
    assert "Nicht prüfbar" in erg.meldung or "nicht heruntergeladen" in erg.meldung
    v.beschreibung = "Für Omas Box"; v.werte = {"platine": "TonUINO_Every", "tasten": "5", "LAUT_MAX": 18}
    v.commit = "1234567"; varianten.speichern(v)
    z = varianten.exportieren(v, tmp_path / "export")
    assert z.suffix == ".zip"
    import zipfile
    with zipfile.ZipFile(z) as zz:
        assert sorted(zz.namelist()) == ["variante.json", "variante.patch"]
    # Rundreise: gleicher Name -> „(2)“
    zurueck = varianten.importieren(z).variante
    assert zurueck.name == "mein (2)" and zurueck.beschreibung == "Für Omas Box"
    assert zurueck.werte == v.werte and zurueck.commit == "1234567" and not zurueck.eingebaut
    assert zurueck.eigener_patch.read_text() == p.read_text()
    # Ordner mit variante.json
    ordner = tmp_path / "ordner"; ordner.mkdir()
    import zipfile as zf
    with zf.ZipFile(z) as zz:
        zz.extractall(ordner)
    o = varianten.importieren(ordner, name="Aus Ordner").variante
    assert o.name == "Aus Ordner" and o.eigener_patch and o.werte["LAUT_MAX"] == 18


def test_import_fehler(tmp_path):
    kaputt = tmp_path / "kaputt.zip"; kaputt.write_text("kein zip")
    with pytest.raises(varianten.VariantenFehler, match="ZIP"):
        varianten.importieren(kaputt)
    kein = tmp_path / "kein.patch"; kein.write_text("Hallo Welt\n")
    with pytest.raises(varianten.VariantenFehler, match="Patch"):
        varianten.importieren(kein)
    leer = tmp_path / "leer"; leer.mkdir()
    with pytest.raises(varianten.VariantenFehler):
        varianten.importieren(leer)
    with pytest.raises(varianten.VariantenFehler):
        varianten.importieren(tmp_path / "x.txt")
    # ZIP mit Pfaden außerhalb wird entschärft: nur Dateinamen
    import zipfile
    boese = tmp_path / "boese.zip"
    with zipfile.ZipFile(boese, "w") as z:
        z.writestr("../../variante.json", '{"name": "Böse", "patch": "../../etc/x.patch"}')
        z.writestr("../evil.sh", "rm -rf /")
    v = varianten.importieren(boese).variante
    assert v.name == "Böse" and v.eigener_patch is None
    assert not (tmp_path.parent / "evil.sh").exists()


def test_duplizieren_umbenennen_loeschen():
    sb = varianten.alle()[0]
    kopie = varianten.duplizieren(sb, "Meine Box")
    assert kopie.name == "Meine Box" and not kopie.eingebaut and kopie.werte == sb.werte
    varianten.aktivieren(kopie)
    varianten.umbenennen(kopie, "Meine Box")
    assert kopie.ordner.name == "Meine-Box" and varianten.aktive().name == "Meine Box"
    with pytest.raises(varianten.VariantenFehler):
        varianten.umbenennen(kopie, "Schriimobox")
    varianten.loeschen(kopie)
    assert [v.name for v in varianten.alle()] == ["Schriimobox", "TNG Standard"]
    assert varianten.aktive().eingebaut == varianten.SCHRIIMOBOX


@pytest.mark.skipif(not HAT_KLON, reason="kein TonUINO-TNG-Klon")
def test_import_prueft_patch_mit_git_apply_check(tmp_path):
    gut = _mini_patch(tmp_path, "//#define HPJACKDETECT\n", "#define HPJACKDETECT // Test\n", "gut.patch")
    # Kontextzeile an den echten Text anpassen: direkt aus constants.hpp erzeugen
    t = subprocess.run(["git", "-C", str(KLON), "show", f"{quelle.TNG_COMMIT}:src/constants.hpp"],
                       capture_output=True, text=True).stdout
    neu = t.replace("//#define HPJACKDETECT\n", "#define HPJACKDETECT // Test\n", 1)
    gut.write_text("diff --git a/src/constants.hpp b/src/constants.hpp\n" + "".join(difflib.unified_diff(
        t.splitlines(True), neu.splitlines(True), "a/src/constants.hpp", "b/src/constants.hpp")))
    erg = varianten.importieren(gut, klon=KLON)
    assert erg.zustand == quelle.EINSPIELBAR and "passt zu" in erg.meldung
    # Formularwerte einer importierten Variante kommen aus Quelle + Patch
    assert quelle.werte_aus_quelle(KLON, quelle.TNG_COMMIT, gut)["HPJACKDETECT"] is True
    schlecht = _mini_patch(tmp_path, "gibt es nicht\n", "auch nicht\n", "schlecht.patch")
    erg = varianten.importieren(schlecht, klon=KLON)
    assert erg.zustand == quelle.PASST_NICHT and "passt NICHT" in erg.meldung
    assert "error" in erg.meldung.lower() or "fehler" in erg.meldung.lower()
    assert erg.variante.eigener_patch                      # trotzdem angelegt, damit man es anpassen kann


@pytest.mark.skipif(not (HAT_KLON and PATCH), reason="Klon oder Patch fehlt")
def test_schriimobox_variante_baut_wie_patch(tmp_path):
    proj = tmp_path / "proj"; (proj / "firmware").mkdir(parents=True)
    shutil.copy(PATCH, proj / "firmware/schriimobox.patch")
    config.aktuell().projekt = str(proj)
    sb = varianten.alle()[0]
    v = quelle.arbeitskopie_bereiten(KLON, sb.commit_oder_standard, sb.werte, sb.patch_zum_bauen(),
                                     tmp_path / "a", tmp_path / "o")
    assert v.patch == quelle.EINSPIELBAR and v.geaendert == []
    z = varianten.exportieren(sb, tmp_path / "sb.zip")
    neu = varianten.importieren(z, klon=KLON)
    assert neu.zustand == quelle.EINSPIELBAR and neu.variante.werte == sb.werte


def test_seite_import_export(qapp, monkeypatch, tmp_path):
    s = _seite(qapp, monkeypatch)
    from schriimobox_werkstatt.seiten import firmware
    monkeypatch.setattr(firmware.QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(firmware.QMessageBox, "warning", lambda *a, **k: None)
    s._importieren(_mini_patch(tmp_path))
    assert s.v.name == "mein" and s.b_del.isEnabled() and s.patch_an.isChecked()
    assert config.aktuell().firmware_optionen["variante"] == s.v.kennung
    monkeypatch.setattr(firmware.QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "x.zip"), ""))
    s.variante_exportieren()
    assert (tmp_path / "x.zip").is_file()
    monkeypatch.setattr(firmware, "frage", lambda *a: True)
    s.variante_loeschen()
    assert s.v.eingebaut and s.var_wahl.count() == 2
