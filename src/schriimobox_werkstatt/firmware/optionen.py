"""Einstellbare Optionen der TonUINO-TNG-Firmware.

Jede Option weiß, in welcher Datei sie steht und wie sie dort gelesen und
ersetzt wird. Ersetzt wird nur, was sich sauber über eine einzelne Zeile
(#define ein/aus, Wert einer `inline constexpr`-Konstante, Standardwert in
settings.cpp) ändern lässt. Findet eine Option ihre Zeile nicht (andere
TNG-Version), gibt es einen klaren Fehler statt still falscher Firmware.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from pathlib import Path

CONSTANTS = "src/constants.hpp"
SETTINGS = "src/settings.cpp"
LOGGER = "src/logger.hpp"


class OptionFehler(Exception):
    pass


# --------------------------------------------------------------------------
# Platine + Tasten -> PlatformIO-Umgebung (die Umgebung setzt -D TonUINO_xxx)
# --------------------------------------------------------------------------
PLATINEN = {  # Wert -> (Anzeige, Präfix der pio-Umgebung)
    "TonUINO_Classic":    ("TonUINO Classic (Arduino Nano) – Schriimobox", "TonUINO_Classic"),
    "TonUINO_Every":      ("Arduino Nano Every", "TonUINO_Every"),
    "TonUINO_Every_4808": ("Arduino Nano Every (ATmega4808)", "TonUINO_Every4808"),
    "ALLinONE":           ("AiO (All-in-One)", "ALLinONE"),
    "ALLinONE_Plus":      ("AiO plus", "ALLinONE_Plus"),
}
TASTEN = {"3": "3 Tasten", "5": "5 Tasten (eigene Lauter/Leiser-Tasten)", "3x3": "3x3-Tastenplatine"}


def umgebung(platine: str, tasten: str) -> str:
    if platine not in PLATINEN:
        raise OptionFehler(f"Unbekannte Platine: {platine}")
    if tasten not in TASTEN:
        raise OptionFehler(f"Unbekannte Tastenzahl: {tasten}")
    return f"{PLATINEN[platine][1]}_{tasten}"


def umgebungen_in(platformio_ini: str) -> list[str]:
    return re.findall(r"^\[env:([^\]]+)\]", platformio_ini, re.M)


# --------------------------------------------------------------------------
# Optionsarten
# --------------------------------------------------------------------------
PINS = ["A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7",
        "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "D10", "D11", "D12", "D13"]


def _pin_norm(w: str) -> str:
    w = w.strip()
    return f"D{w}" if w.isdigit() else w.upper()


@dataclass
class Option:
    key: str
    titel: str
    datei: str
    gruppe: str
    hinweis: str = ""
    # Anzeige: "schalter" | "auswahl" | "zahl" | "komma" | "pin"
    art: str = "schalter"
    auswahl: list = field(default_factory=list)   # [(wert, anzeige)]
    bereich: tuple = (0, 30)

    def lesen(self, text: str):
        raise NotImplementedError

    def anwenden(self, text: str, wert) -> str:
        raise NotImplementedError


_DEF = r"^(?P<vor>[ \t]*)(?P<kom>//[ \t]*)?#define[ \t]+{name}(?![\w])(?P<rest>[^\n]*)$"


@dataclass
class Schalter(Option):
    """`//#define NAME` <-> `#define NAME` (erstes Vorkommen in der Datei)."""
    name: str = ""

    def _m(self, text):
        m = re.search(_DEF.format(name=re.escape(self.name)), text, re.M)
        if not m:
            raise OptionFehler(f"„#define {self.name}“ nicht in {self.datei} gefunden.")
        return m

    def lesen(self, text):
        return self._m(text).group("kom") is None

    def anwenden(self, text, wert):
        m = self._m(text)
        if bool(wert) == (m.group("kom") is None):
            return text
        zeile = f"{m.group('vor')}{'' if wert else '//'}#define {self.name}{m.group('rest')}"
        return text[:m.start()] + zeile + text[m.end():]


@dataclass
class EinerVon(Option):
    """Gruppe von #define-Zeilen, von denen höchstens eine aktiv ist.
    auswahl: [(wert, anzeige)] mit wert = Zeileninhalt nach '#define ' oder '' (= keine)."""
    art: str = "auswahl"

    def _zeilen(self, text):
        treffer = []
        for wert, _ in self.auswahl:
            if not wert:
                continue
            m = re.search(r"^(?P<vor>[ \t]*)(?P<kom>//[ \t]*)?#define[ \t]+" +
                          r"[ \t]+".join(map(re.escape, wert.split())) + r"(?![\w])(?P<rest>[^\n]*)$", text, re.M)
            if m:
                treffer.append((wert, m))
        if not treffer:
            raise OptionFehler(f"{self.titel}: keine der Zeilen in {self.datei} gefunden.")
        return treffer

    def lesen(self, text):
        for wert, m in self._zeilen(text):
            if m.group("kom") is None:
                return wert
        return ""

    def anwenden(self, text, wert):
        if wert and wert not in [w for w, _ in self.auswahl]:
            raise OptionFehler(f"{self.titel}: ungültiger Wert {wert}")
        zeilen = self._zeilen(text)
        if wert and wert not in [w for w, _ in zeilen]:
            raise OptionFehler(f"„#define {wert}“ nicht in {self.datei} gefunden.")
        # von hinten ersetzen, damit Positionen stimmen
        for w, m in sorted(zeilen, key=lambda t: -t[1].start()):
            an = (w == wert)
            if an == (m.group("kom") is None):
                continue
            zeile = f"{m.group('vor')}{'' if an else '//'}#define {w}{m.group('rest')}"
            text = text[:m.start()] + zeile + text[m.end():]
        return text


@dataclass
class Wert(Option):
    """Ersetzt die Gruppe `wert` im ersten Treffer von `muster` (Regex, MULTILINE).
    alle=True: in allen Treffern (z. B. Kopfhörer-Lautstärken, die in settings.cpp in
    resetSettings und im Migrationszweig von loadSettingsFromFlash stehen)."""
    muster: str = ""
    art: str = "zahl"
    alle: bool = False

    def _m(self, text):
        m = re.search(self.muster, text, re.M)
        if not m:
            raise OptionFehler(f"{self.titel}: Zeile nicht in {self.datei} gefunden.")
        return m

    def _norm(self, w):
        if self.art == "pin":
            return _pin_norm(str(w))
        if self.art == "komma":
            return round(float(w), 3)
        if self.art == "zahl":
            return int(str(w), 0)
        return str(w).strip()

    def lesen(self, text):
        return self._norm(self._m(text).group("wert"))

    def anwenden(self, text, wert):
        m = self._m(text)
        treffer = list(re.finditer(self.muster, text, re.M)) if self.alle else [m]
        if all(self._norm(t.group("wert")) == self._norm(wert) for t in treffer):
            return text
        if self.art == "zahl":
            lo, hi = self.bereich
            if not lo <= int(wert) <= hi:
                raise OptionFehler(f"{self.titel}: {wert} liegt nicht zwischen {lo} und {hi}.")
            neu = str(int(wert))
        elif self.art == "komma":
            neu = f"{float(wert):.3f}".rstrip("0")
            neu = neu + "0" if neu.endswith(".") else neu
        elif self.art == "pin":
            neu = _pin_norm(str(wert))
            if neu not in PINS:
                raise OptionFehler(f"{self.titel}: unbekannter Pin {wert}")
        else:
            neu = str(wert)
            if self.auswahl and neu not in [w for w, _ in self.auswahl]:
                raise OptionFehler(f"{self.titel}: ungültiger Wert {wert}")
        for t in reversed(treffer):
            a, b = t.span("wert")
            text = text[:a] + neu + text[b:]
        return text


def _konst(name, typ=r"\w+"):
    # Nur nicht auskommentierte Zeilen (Zeilenanfang), erstes Vorkommen.
    return rf"^[ \t]*inline[ \t]+constexpr[ \t]+{typ}[ \t]+{name}[ \t]*=[ \t]*(?P<wert>[^;\s]+)[ \t]*;"


def _settings(name):
    return rf"^[ \t]*{name}[ \t]*=[ \t]*(?P<wert>\d+)[ \t]*;"


PEGEL = [("levelType::activeHigh", "HIGH = kein Kopfhörer (Schriimobox)"),
         ("levelType::activeLow", "LOW = kein Kopfhörer (TNG-Standard)")]

G_FUNK = "Funktionen der Platine"
G_AKKU = "Akku"
G_PINS = "Pins (Classic/Every)"
G_SPIEL = "Spiele und Karten"
G_LAUT = "Ab-Werk-Einstellungen (gelten nach EEPROM löschen)"
G_TECH = "Technik"

OPTIONEN: list[Option] = [
    # --- Funktionen ---------------------------------------------------------
    Schalter("HPJACKDETECT", "Kopfhörer-Erkennung", CONSTANTS, G_FUNK, name="HPJACKDETECT",
             hinweis="Lautsprecher aus, wenn ein Kopfhörer steckt (Pin D8)."),
    Wert("HPJACK_PEGEL", "Kopfhörer-Erkennung: Pegel", CONSTANTS, G_FUNK, art="auswahl", auswahl=PEGEL,
         muster=_konst("dfPlayer_noHeadphoneJackDetectType", "levelType"),
         hinweis="Schriimobox: D8 ist HIGH, wenn KEIN Kopfhörer steckt."),
    Schalter("SPKONOFF", "Lautsprecher ein/aus über Pin", CONSTANTS, G_FUNK, name="SPKONOFF",
             hinweis="Unterdrückt Knacken beim Ein-/Ausschalten (Pin D6). Schriimobox: aus."),
    Schalter("USE_POLOLU_SHUTDOWN", "Ausschalten über Pololu-Schalter (D7 HIGH = aus)", CONSTANTS, G_FUNK,
             name="USE_POLOLU_SHUTDOWN"),
    Schalter("USE_TRAEGER_PLATINE_SHUTDOWN", "Ausschalten über Träger-Platine (D7 LOW = aus)", CONSTANTS, G_FUNK,
             name="USE_TRAEGER_PLATINE_SHUTDOWN"),
    Schalter("USE_LED_BUTTONS", "Leuchtende Tasten", CONSTANTS, G_FUNK, name="USE_LED_BUTTONS",
             hinweis="Schriimobox: nur mit JP2–JP4 auf 2–3."),
    Schalter("DISABLE_SHUTDOWN_VIA_BUTTON", "Ausschalten per langem Play-Druck verbieten", CONSTANTS, G_FUNK,
             name="DISABLE_SHUTDOWN_VIA_BUTTON"),
    Schalter("ROTARY_ENCODER", "Drehknopf für Lautstärke (A3/A4)", CONSTANTS, G_FUNK, name="ROTARY_ENCODER"),
    Schalter("POTI", "Drehregler (Poti) für Lautstärke (A3)", CONSTANTS, G_FUNK, name="POTI"),
    Schalter("NEO_RING", "Leuchtring (NeoPixel an D5)", CONSTANTS, G_FUNK, name="NEO_RING"),
    # --- Akku ---------------------------------------------------------------
    Schalter("BAT_VOLTAGE_MEASUREMENT", "Akku-Überwachung", CONSTANTS, G_AKKU, name="BAT_VOLTAGE_MEASUREMENT",
             hinweis="Warnt bei schwachem Akku und schaltet bei leerem Akku ab."),
    Wert("BAT_LOW", "Akku schwach ab (Volt)", CONSTANTS, G_AKKU, art="komma", bereich=(2.5, 4.2),
         muster=_konst("batVoltageLow", "float"), hinweis="LiPo: 3,40 V, Li-Ion: 2,95 V"),
    Wert("BAT_EMPTY", "Akku leer ab (Volt)", CONSTANTS, G_AKKU, art="komma", bereich=(2.5, 4.2),
         muster=_konst("batVoltageEmpty", "float"), hinweis="LiPo: 3,20 V, Li-Ion: 2,90 V"),
    Wert("BAT_KORREKTUR", "Spannungsteiler-Faktor (Classic)", CONSTANTS, G_AKKU, art="komma", bereich=(0.1, 10),
         muster=r"^#ifdef[ \t]+TonUINO_Classic[ \t]*\n[ \t]*inline[ \t]+constexpr[ \t]+float[ \t]+"
                r"voltageMeasurementCorrection[ \t]*=[ \t]*(?P<wert>[\d.]+)",
         hinweis="100k/100k ≈ 2,0. Mit dem Multimeter nachjustieren."),
    # --- Pins ---------------------------------------------------------------
    Wert("PIN_AKKU", "Pin Akkumessung", CONSTANTS, G_PINS, art="pin", muster=_konst("voltageMeasurementPin")),
    Wert("PIN_ZUFALL", "Freier Pin für Zufall", CONSTANTS, G_PINS, art="pin", muster=_konst("openAnalogPin"),
         hinweis="Muss unbeschaltet sein (Schriimobox: A6, weil A7 die Akkumessung ist)."),
    Wert("PIN_KOPFHOERER", "Pin Kopfhörer-Erkennung", CONSTANTS, G_PINS, art="pin",
         muster=_konst("dfPlayer_noHeadphoneJackDetect", r"uint8_t")),
    Wert("PIN_AUS", "Pin Ausschalten", CONSTANTS, G_PINS, art="pin", muster=_konst("shutdownPin", r"uint8_t")),
    Wert("PIN_LED_PLAY", "Pin LED Play", CONSTANTS, G_PINS, art="pin", muster=_konst("led_play_pin")),
    Wert("PIN_LED_VOR", "Pin LED Vor", CONSTANTS, G_PINS, art="pin", muster=_konst("led_up_pin")),
    Wert("PIN_LED_ZURUECK", "Pin LED Zurück", CONSTANTS, G_PINS, art="pin", muster=_konst("led_down_pin")),
    # --- Spiele und Karten ----------------------------------------------------
    Schalter("DONT_ACCEPT_SAME_RFID_TWICE", "Gleiche Karte nicht neu starten", CONSTANTS, G_SPIEL,
             name="DONT_ACCEPT_SAME_RFID_TWICE"),
    Schalter("RESUME_ON_SAME_RFID", "Gleiche Karte setzt Wiedergabe fort", CONSTANTS, G_SPIEL,
             name="RESUME_ON_SAME_RFID"),
    Schalter("REPLAY_ON_PLAY_BUTTON", "Play-Taste spielt letzte Karte nochmal", CONSTANTS, G_SPIEL,
             name="REPLAY_ON_PLAY_BUTTON"),
    Schalter("STORE_LAST_CARD", "Letzte Karte merken (EEPROM)", CONSTANTS, G_SPIEL, name="STORE_LAST_CARD"),
    Schalter("QUIZ_GAME", "Quiz-Spiel", CONSTANTS, G_SPIEL, name="QUIZ_GAME",
             hinweis="Spiele brauchen viel Platz – passt auf dem Nano meist nicht."),
    Schalter("MEMORY_GAME", "Memory-Spiel", CONSTANTS, G_SPIEL, name="MEMORY_GAME"),
    Schalter("TEAPOT_GAME", "Teekesselchen-Spiel", CONSTANTS, G_SPIEL, name="TEAPOT_GAME"),
    Schalter("MODIFICATION_CARD_JUKEBOX", "Modifikationskarte Jukebox", CONSTANTS, G_SPIEL,
             name="MODIFICATION_CARD_JUKEBOX"),
    Schalter("MODIFICATION_CARD_PAUSE_AFTER_TRACK", "Modifikationskarte Pause nach jedem Titel", CONSTANTS, G_SPIEL,
             name="MODIFICATION_CARD_PAUSE_AFTER_TRACK"),
    # --- Ab-Werk-Einstellungen -------------------------------------------------
    Wert("LAUT_MAX", "Lautsprecher: höchste Lautstärke", SETTINGS, G_LAUT, muster=_settings("spkMaxVolume")),
    Wert("LAUT_MIN", "Lautsprecher: kleinste Lautstärke", SETTINGS, G_LAUT, muster=_settings("spkMinVolume")),
    Wert("LAUT_START", "Lautsprecher: Lautstärke beim Einschalten", SETTINGS, G_LAUT,
         muster=_settings("spkInitVolume")),
    Wert("KH_MAX", "Kopfhörer: höchste Lautstärke", SETTINGS, G_LAUT, muster=_settings("hpMaxVolume"), alle=True),
    Wert("KH_MIN", "Kopfhörer: kleinste Lautstärke", SETTINGS, G_LAUT, muster=_settings("hpMinVolume"), alle=True),
    Wert("KH_START", "Kopfhörer: Lautstärke beim Einschalten", SETTINGS, G_LAUT, muster=_settings("hpInitVolume"), alle=True),
    Wert("STANDBY", "Ausschalten nach … Minuten ohne Musik (0 = nie)", SETTINGS, G_LAUT, bereich=(0, 255),
         muster=_settings("standbyTimer")),
    # --- Technik ------------------------------------------------------------
    EinerVon("MP3_CHIP", "Chip auf dem MP3-Modul", CONSTANTS, G_TECH, auswahl=[
        ("", "Original DFPlayer"),
        ("DFMiniMp3_T_CHIP_GD3200B", "GD3200B"),
        ("DFMiniMp3_T_CHIP_MH2024K16SS", "MH2024K16SS"),
        ("DFMiniMp3_T_CHIP_LISP3", "LISP3"),
        ("DFMiniMp3_T_CHIP_MH2024K24SS_MP3_TF_16P_V3_0", "MP3-TF-16P V3.0 (MH2024K24SS)"),
        ("DFMiniMp3_T_CHIP_Mp3ChipIncongruousNoAck", "LKP / ohne Bestätigung (TNG-Standard)"),
    ]),
    EinerVon("RFID_GAIN", "Antennen-Verstärkung Kartenleser", CONSTANTS, G_TECH, auswahl=[
        ("", "Standard (33 dB)"),
        ("MRFC522_RX_GAIN RxGain_18dB", "18 dB (schwach)"),
        ("MRFC522_RX_GAIN RxGain_23dB", "23 dB"),
        ("MRFC522_RX_GAIN RxGain_38dB", "38 dB"),
        ("MRFC522_RX_GAIN RxGain_43dB", "43 dB"),
        ("MRFC522_RX_GAIN RxGain_48dB", "48 dB (stark)"),
    ]),
    Wert("LOG", "Meldungen über USB (Log-Level)", LOGGER, G_TECH, art="auswahl", auswahl=[
        ("s_debug", "Alle (je Bereich wie eingestellt)"),
        ("s_info", "Informationen"),
        ("s_warning", "Nur Warnungen (spart Platz)"),
        ("s_error", "Nur Fehler"),
        ("s_none", "Keine (spart am meisten Platz)"),
    ], muster=r"^[ \t]*DEFINE_LOGGER\([ \t]*tonuino_log[ \t]*,[ \t]*(?P<wert>s_\w+)"),
    Schalter("SerialInputAsCommand", "Befehle über den seriellen Monitor", CONSTANTS, G_TECH,
             name="SerialInputAsCommand"),
]

NACH_KEY = {o.key: o for o in OPTIONEN}

# Diese Werte ergeben sich aus TNG d527ca5 + schriimobox.patch (siehe Tests).
VORLAGE_SCHRIIMOBOX = {
    "platine": "TonUINO_Classic", "tasten": "3",
    "HPJACKDETECT": True, "HPJACK_PEGEL": "levelType::activeHigh", "SPKONOFF": False,
    "USE_POLOLU_SHUTDOWN": True, "USE_TRAEGER_PLATINE_SHUTDOWN": False, "USE_LED_BUTTONS": True,
    "DISABLE_SHUTDOWN_VIA_BUTTON": False, "ROTARY_ENCODER": False, "POTI": False, "NEO_RING": False,
    "BAT_VOLTAGE_MEASUREMENT": True, "BAT_LOW": 3.4, "BAT_EMPTY": 3.2, "BAT_KORREKTUR": 2.0,
    "PIN_AKKU": "A7", "PIN_ZUFALL": "A6", "PIN_KOPFHOERER": "D8", "PIN_AUS": "D7",
    "PIN_LED_PLAY": "A5", "PIN_LED_VOR": "D6", "PIN_LED_ZURUECK": "D5",
    "DONT_ACCEPT_SAME_RFID_TWICE": False, "RESUME_ON_SAME_RFID": False, "REPLAY_ON_PLAY_BUTTON": False,
    "STORE_LAST_CARD": False, "QUIZ_GAME": False, "MEMORY_GAME": False, "TEAPOT_GAME": False,
    "MODIFICATION_CARD_JUKEBOX": False, "MODIFICATION_CARD_PAUSE_AFTER_TRACK": False,
    "LAUT_MAX": 25, "LAUT_MIN": 5, "LAUT_START": 15, "KH_MAX": 25, "KH_MIN": 5, "KH_START": 15,
    "STANDBY": 15,
    "MP3_CHIP": "DFMiniMp3_T_CHIP_Mp3ChipIncongruousNoAck", "RFID_GAIN": "", "LOG": "s_debug",
    "SerialInputAsCommand": False,
}

# Unverändertes TNG d527ca5 (ohne Patch).
VORLAGE_TNG = dict(VORLAGE_SCHRIIMOBOX, **{
    "HPJACKDETECT": False, "HPJACK_PEGEL": "levelType::activeLow", "USE_POLOLU_SHUTDOWN": False,
    "USE_LED_BUTTONS": False, "BAT_VOLTAGE_MEASUREMENT": False, "BAT_LOW": 2.95, "BAT_EMPTY": 2.9,
    "BAT_KORREKTUR": 1.96, "PIN_AKKU": "A5", "PIN_ZUFALL": "A7", "STANDBY": 0,
})

VORLAGEN = {"Schriimobox (wie Patch)": (VORLAGE_SCHRIIMOBOX, True), "TNG Standard": (VORLAGE_TNG, False)}


# --------------------------------------------------------------------------
# Anwenden auf einen Quellordner
# --------------------------------------------------------------------------
def lesen(ordner: Path) -> dict:
    """Aktuelle Werte aller Optionen aus den Dateien eines TNG-Ordners."""
    werte, cache = {}, {}
    for o in OPTIONEN:
        if o.datei not in cache:
            cache[o.datei] = (Path(ordner) / o.datei).read_text(encoding="utf-8")
        try:
            werte[o.key] = o.lesen(cache[o.datei])
        except OptionFehler:
            pass
    return werte


def anwenden(ordner: Path, werte: dict) -> list[str]:
    """Schreibt die Optionen in den Ordner. Gibt die geänderten Optionen zurück.
    Unbekannte/fehlende Schlüssel werden übersprungen."""
    ordner = Path(ordner)
    texte: dict[str, str] = {}
    geaendert = []
    for o in OPTIONEN:
        if o.key not in werte or werte[o.key] is None:
            continue
        if o.datei not in texte:
            texte[o.datei] = (ordner / o.datei).read_text(encoding="utf-8")
        alt = texte[o.datei]
        neu = o.anwenden(alt, werte[o.key])
        if neu != alt:
            geaendert.append(o.key)
            texte[o.datei] = neu
    for datei, text in texte.items():
        p = ordner / datei
        if p.read_text(encoding="utf-8") != text:
            p.write_text(text, encoding="utf-8")
    return geaendert


def pruefen(werte: dict) -> list[str]:
    """Warnungen zu unsinnigen Kombinationen (blockieren nichts)."""
    w = []
    g = lambda k, d=None: werte.get(k, d)
    for pre in ("LAUT", "KH"):
        if g(f"{pre}_MIN", 0) > g(f"{pre}_MAX", 30):
            w.append(f"{'Lautsprecher' if pre == 'LAUT' else 'Kopfhörer'}: kleinste Lautstärke ist größer als die höchste.")
        elif not g(f"{pre}_MIN", 0) <= g(f"{pre}_START", 15) <= g(f"{pre}_MAX", 30):
            w.append(f"{'Lautsprecher' if pre == 'LAUT' else 'Kopfhörer'}: Startlautstärke liegt nicht zwischen kleinster und höchster.")
    if g("BAT_VOLTAGE_MEASUREMENT") and g("BAT_EMPTY", 0) >= g("BAT_LOW", 9):
        w.append("Akku: „leer“ muss kleiner sein als „schwach“.")
    if g("USE_POLOLU_SHUTDOWN") and g("USE_TRAEGER_PLATINE_SHUTDOWN"):
        w.append("Nur eine Ausschalt-Art wählen (Pololu oder Träger-Platine).")
    if g("ROTARY_ENCODER") and g("POTI"):
        w.append("Drehknopf und Poti gleichzeitig geht nicht (beide an A3).")
    if g("RESUME_ON_SAME_RFID") and g("DONT_ACCEPT_SAME_RFID_TWICE"):
        w.append("„Gleiche Karte nicht neu starten“ und „setzt fort“ widersprechen sich.")
    pins = {}
    if g("BAT_VOLTAGE_MEASUREMENT"):
        pins.setdefault(g("PIN_AKKU"), []).append("Akkumessung")
    pins.setdefault(g("PIN_ZUFALL"), []).append("Zufall")
    if g("HPJACKDETECT"):
        pins.setdefault(g("PIN_KOPFHOERER"), []).append("Kopfhörer")
    if g("USE_LED_BUTTONS"):
        for k, n in (("PIN_LED_PLAY", "LED Play"), ("PIN_LED_VOR", "LED Vor"), ("PIN_LED_ZURUECK", "LED Zurück")):
            pins.setdefault(g(k), []).append(n)
    for pin, wer in pins.items():
        if pin and len(wer) > 1:
            w.append(f"Pin {pin} ist doppelt belegt: {', '.join(wer)}.")
    if g("platine", "TonUINO_Classic") == "TonUINO_Classic" and any(g(k) for k in ("QUIZ_GAME", "MEMORY_GAME", "TEAPOT_GAME")):
        w.append("Spiele passen auf dem Nano meist nicht in den Speicher.")
    return w
