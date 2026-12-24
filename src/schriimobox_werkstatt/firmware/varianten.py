"""Firmware-Varianten: benannte Zusammenstellungen aus Quelle, Patch und Einstellungen.

Jede Variante ist ein Ordner in <daten>/firmware-varianten/<ordnername>/ mit
  variante.json   Name, Beschreibung, Optionswerte (inkl. Platine/Tasten), Quelle
  variante.patch  optional: eigene Änderungen am Quelltext

Eingebaut sind „TNG Standard“ (unverändertes TonUINO-TNG) und „Schriimobox“
(Projekt-Patch aus dem Firmware-Ordner des Projekts + passende Einstellungen).
Varianten lassen sich als .zip weitergeben und wieder importieren; ein
einzelner .patch/.diff lässt sich ebenfalls als neue Variante importieren.
"""
from __future__ import annotations
import json
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .. import config
from . import optionen, quelle

FORMAT = 1
JSON = "variante.json"
PATCH = "variante.patch"
TNG, SCHRIIMOBOX = "tng", "schriimobox"
EINGEBAUT = {
    TNG: ("TNG Standard", "Unverändertes TonUINO-TNG, wie es die Entwickler ausliefern.",
          optionen.VORLAGE_TNG, False),
    SCHRIIMOBOX: ("Schriimobox", "Für die Schriimobox-Platine: Projekt-Patch aus dem Firmware-Ordner "
                  "(Kopfhörer-Erkennung, Akku, LED-Tasten, Standby 15 min, vereinfachte Menüs).",
                  optionen.VORLAGE_SCHRIIMOBOX, None),
}


class VariantenFehler(Exception):
    pass


@dataclass
class Variante:
    name: str
    beschreibung: str = ""
    werte: dict = field(default_factory=dict)   # kann unvollständig sein (dann gilt der Stand der Quelle)
    patch_extern: str = ""                       # Verweis auf eine Patch-Datei außerhalb (z. B. Projekt)
    patch_nutzen: bool | None = None             # None = automatisch: einspielen, wenn ein Patch da ist
    git_url: str = ""                            # leer = offizielles TonUINO-TNG
    commit: str = ""                             # leer = erprobter Stand (quelle.TNG_COMMIT)
    eingebaut: str = ""                          # TNG / SCHRIIMOBOX / ""
    ordner: Path | None = None

    # ---- abgeleitet ------------------------------------------------------
    @property
    def kennung(self) -> str:
        return self.ordner.name if self.ordner else ""

    @property
    def commit_oder_standard(self) -> str:
        return self.commit or quelle.TNG_COMMIT

    @property
    def eigener_patch(self) -> Path | None:
        return self.ordner / PATCH if self.ordner and (self.ordner / PATCH).is_file() else None

    def patch_datei(self) -> Path | None:
        """Welche Patch-Datei zu dieser Variante gehört (egal ob eingeschaltet)."""
        if self.patch_extern:
            return Path(self.patch_extern).expanduser()
        if self.eigener_patch:
            return self.eigener_patch
        if self.eingebaut == SCHRIIMOBOX:
            e = config.aktuell()
            if e.pfad_firmware and (e.pfad_firmware / quelle.PATCH_NAME).is_file():
                return e.pfad_firmware / quelle.PATCH_NAME
        return None

    def patch_aktiv(self) -> bool:
        if self.patch_nutzen is None:
            p = self.patch_datei()
            return bool(p and p.is_file())
        return self.patch_nutzen

    def patch_zum_bauen(self) -> Path | None:
        """Patch, der beim Bauen eingespielt wird – oder Fehler, wenn er fehlt, aber gewünscht ist."""
        if not self.patch_aktiv():
            return None
        p = self.patch_datei()
        if not p:
            raise quelle.QuellFehler(f"Variante „{self.name}“: Patch ist eingeschaltet, aber es gibt keine "
                                     "Patch-Datei. Im Projekt-Ordner „firmware/schriimobox.patch“ ablegen "
                                     "oder im Tab Quelle eine Datei wählen.")
        if not p.is_file():
            raise quelle.QuellFehler(f"Patch-Datei fehlt: {p}")
        return p

    def werte_vollstaendig(self) -> bool:
        return all(k in self.werte for k in list(optionen.NACH_KEY) + ["platine", "tasten"])

    def standard_werte(self) -> dict | None:
        return dict(EINGEBAUT[self.eingebaut][2]) if self.eingebaut in EINGEBAUT else None

    def als_json(self) -> dict:
        return {"format": FORMAT, "name": self.name, "beschreibung": self.beschreibung, "werte": self.werte,
                "patch": PATCH if self.eigener_patch else "", "patch_extern": self.patch_extern,
                "patch_nutzen": self.patch_nutzen, "git_url": self.git_url, "commit": self.commit,
                "eingebaut": self.eingebaut}


# --------------------------------------------------------------------------
# Ablage
# --------------------------------------------------------------------------
def basis() -> Path:
    p = config.daten_ordner() / "firmware-varianten"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _ordnername(name: str) -> str:
    return re.sub(r"[^\w.-]+", "-", name).strip("-.")[:60] or "variante"


def _aus_json(d: dict, ordner: Path | None) -> Variante:
    if not isinstance(d, dict) or not d.get("name"):
        raise VariantenFehler("variante.json ist ungültig (kein Name).")
    werte = d.get("werte") or {}
    if not isinstance(werte, dict):
        raise VariantenFehler("variante.json: „werte“ ist keine Liste von Einstellungen.")
    pn = d.get("patch_nutzen")
    return Variante(name=str(d["name"]).strip(), beschreibung=str(d.get("beschreibung", "")),
                    werte={k: v for k, v in werte.items() if k in optionen.NACH_KEY or k in ("platine", "tasten")},
                    patch_extern=str(d.get("patch_extern", "") or ""),
                    patch_nutzen=pn if pn in (True, False) else None,
                    git_url=str(d.get("git_url", "") or ""), commit=str(d.get("commit", "") or ""),
                    eingebaut=d.get("eingebaut", "") if d.get("eingebaut") in EINGEBAUT else "", ordner=ordner)


def laden(ordner: Path) -> Variante:
    try:
        d = json.loads((ordner / JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise VariantenFehler(f"{ordner / JSON} lässt sich nicht lesen: {e}") from e
    return _aus_json(d, ordner)


def speichern(v: Variante) -> Variante:
    if v.ordner is None:
        v.ordner = _freier_ordner(v.name)
    v.ordner.mkdir(parents=True, exist_ok=True)
    tmp = v.ordner / (JSON + ".tmp")
    tmp.write_text(json.dumps(v.als_json(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(v.ordner / JSON)
    return v


def _freier_ordner(name: str) -> Path:
    b, n = _ordnername(name), 1
    p = basis() / b
    while p.exists():
        n += 1
        p = basis() / f"{b}-{n}"
    return p


def _rohliste() -> list[Variante]:
    out = []
    for o in sorted(basis().iterdir()):
        if (o / JSON).is_file():
            try:
                out.append(laden(o))
            except VariantenFehler:
                pass
    return out


def freier_name(name: str) -> str:
    namen = {v.name.casefold() for v in _rohliste()}
    if name.casefold() not in namen:
        return name
    n = 2
    while f"{name} ({n})".casefold() in namen:
        n += 1
    return f"{name} ({n})"


def sicherstellen() -> None:
    """Eingebaute Varianten anlegen; beim ersten Mal alte Firmware-Einstellungen übernehmen."""
    vorhanden = {v.eingebaut for v in _rohliste()}
    fo = config.aktuell().firmware_optionen
    for kenn, (name, beschr, werte, pn) in EINGEBAUT.items():
        if kenn in vorhanden:
            continue
        v = Variante(freier_name(name), beschr, dict(werte), patch_nutzen=pn, eingebaut=kenn)
        if kenn == SCHRIIMOBOX and not fo.get("varianten_migriert"):
            # Einstellungen aus der Zeit vor den Varianten übernehmen – nichts geht verloren
            v.werte.update({k: w for k, w in (fo.get("werte") or {}).items()
                            if k in optionen.NACH_KEY or k in ("platine", "tasten")})
            if fo.get("commit") and fo["commit"] != quelle.TNG_COMMIT:
                v.commit = fo["commit"]
            if fo.get("patch_datei"):
                v.patch_extern = fo["patch_datei"]
            if fo.get("patch_nutzen") in (True, False):
                v.patch_nutzen = fo["patch_nutzen"]
        speichern(v)
    if not fo.get("varianten_migriert"):
        fo["varianten_migriert"] = True
        fo.setdefault("variante", next((v.kennung for v in _rohliste() if v.eingebaut == SCHRIIMOBOX), ""))
        config.speichern()


def alle() -> list[Variante]:
    sicherstellen()
    reihenfolge = {SCHRIIMOBOX: 0, TNG: 1}
    return sorted(_rohliste(), key=lambda v: (reihenfolge.get(v.eingebaut, 2), v.name.casefold()))


def aktive() -> Variante:
    vs = alle()
    k = config.aktuell().firmware_optionen.get("variante", "")
    return next((v for v in vs if v.kennung == k), vs[0])


def aktivieren(v: Variante) -> None:
    config.aktuell().firmware_optionen["variante"] = v.kennung
    config.speichern()


# --------------------------------------------------------------------------
# Verwalten
# --------------------------------------------------------------------------
def duplizieren(v: Variante, neuer_name: str) -> Variante:
    neu = Variante(freier_name(neuer_name.strip() or v.name), v.beschreibung, dict(v.werte),
                   v.patch_extern if not v.eigener_patch else "", v.patch_nutzen, v.git_url, v.commit)
    if v.eingebaut == SCHRIIMOBOX and not v.patch_extern and v.patch_datei():
        neu.patch_extern = str(v.patch_datei())        # bleibt am Projekt-Patch dran
    speichern(neu)
    if v.eigener_patch:
        shutil.copy2(v.eigener_patch, neu.ordner / PATCH)
        speichern(neu)
    return neu


def umbenennen(v: Variante, neuer_name: str) -> Variante:
    neuer_name = neuer_name.strip()
    if not neuer_name:
        raise VariantenFehler("Der Name darf nicht leer sein.")
    if neuer_name.casefold() != v.name.casefold() and freier_name(neuer_name) != neuer_name:
        raise VariantenFehler(f"Es gibt schon eine Variante „{neuer_name}“.")
    aktiv = config.aktuell().firmware_optionen.get("variante") == v.kennung
    v.name = neuer_name
    ziel = basis() / _ordnername(neuer_name)
    if ziel != v.ordner and not ziel.exists():
        v.ordner.rename(ziel)
        v.ordner = ziel
    speichern(v)
    if aktiv:
        aktivieren(v)
    return v


def loeschen(v: Variante) -> None:
    if v.eingebaut:
        raise VariantenFehler(f"„{v.name}“ ist eingebaut und kann nicht gelöscht werden.")
    shutil.rmtree(v.ordner)
    fo = config.aktuell().firmware_optionen
    if fo.get("variante") == v.kennung:
        fo["variante"] = ""
        config.speichern()


def patch_setzen(v: Variante, datei: Path | None, kopieren: bool) -> None:
    """Patch der Variante ändern: kopieren=True legt eine eigene Kopie an, sonst nur ein Verweis.
    datei=None: zurück zum Standard (eingebaut: Projekt-Patch, sonst kein Patch)."""
    if v.eigener_patch and (datei is None or kopieren):
        v.eigener_patch.unlink()
    v.patch_extern = ""
    if datei is not None:
        if kopieren:
            shutil.copy2(datei, v.ordner / PATCH)
        else:
            v.patch_extern = str(datei)
    speichern(v)


# --------------------------------------------------------------------------
# Weitergeben
# --------------------------------------------------------------------------
def exportieren(v: Variante, ziel: Path) -> Path:
    """Variante als .zip: variante.json + variante.patch (der wirklich benutzte Patch, falls an)."""
    ziel = Path(ziel)
    if ziel.suffix.lower() != ".zip":
        ziel = ziel.with_suffix(".zip")
    d = v.als_json()
    d.update(eingebaut="", patch_extern="", patch="")
    p = v.patch_datei()
    with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as z:
        if p and p.is_file():
            d["patch"] = PATCH
            z.write(p, PATCH)
        z.writestr(JSON, json.dumps(d, ensure_ascii=False, indent=2))
    return ziel


@dataclass
class Importiert:
    variante: Variante
    zustand: str      # quelle.EINSPIELBAR / EINGESPIELT / PASST_NICHT / "" (ohne Patch oder nicht prüfbar)
    meldung: str


def _lies_ordner(ordner: Path, standardname: str) -> tuple[dict, Path | None]:
    if (ordner / JSON).is_file():
        try:
            d = json.loads((ordner / JSON).read_text(encoding="utf-8"))
        except ValueError as e:
            raise VariantenFehler(f"variante.json ist kein gültiges JSON: {e}") from e
        name = Path(str(d.get("patch") or PATCH)).name      # nur Dateiname, nie Pfade
        p = ordner / name
        return d, (p if p.is_file() else None)
    patches = sorted(list(ordner.glob("*.patch")) + list(ordner.glob("*.diff")))
    if len(patches) == 1:
        return {"name": standardname}, patches[0]
    if not patches:
        raise VariantenFehler("Weder variante.json noch eine .patch/.diff-Datei gefunden.")
    raise VariantenFehler("Mehrere Patch-Dateien gefunden – bitte eine einzelne Datei importieren.")


def _zip_auspacken(datei: Path, ziel: Path) -> Path:
    """Nur variante.json und Patch-Dateien, nur Dateinamen (keine Pfade aus dem Archiv übernehmen)."""
    with zipfile.ZipFile(datei) as z:
        eintraege = [i for i in z.infolist() if not i.is_dir()]
        for i in eintraege:
            n = Path(i.filename).name
            if n == JSON or n.endswith((".patch", ".diff")):
                if i.file_size > 5_000_000:
                    raise VariantenFehler(f"{n} im ZIP ist unplausibel groß.")
                (ziel / n).write_bytes(z.read(i))
    return ziel


def ist_patch(text: str) -> bool:
    return bool(re.search(r"^\+\+\+ ", text, re.M) and re.search(r"^@@ ", text, re.M))


def pruefen(v: Variante, patch: Path | None, klon: Path | None = None) -> tuple[str, str]:
    if not patch:
        return "", "Ohne Patch – nur Einstellungen."
    try:
        return quelle.patch_pruefen(klon or quelle.klon_pfad(v.git_url), v.commit_oder_standard, patch)
    except quelle.QuellFehler as e:
        return "", f"Nicht prüfbar: {e}"


def importieren(datei: Path, klon: Path | None = None, name: str | None = None) -> Importiert:
    """.patch/.diff, .zip oder Ordner mit variante.json als neue Variante anlegen (und Patch prüfen)."""
    datei = Path(datei)
    standardname = name or datei.stem
    with tempfile.TemporaryDirectory(prefix="sbw-import-") as tmp:
        tmp = Path(tmp)
        if datei.is_dir():
            d, patch = _lies_ordner(datei, standardname)
        elif datei.suffix.lower() == ".zip":
            try:
                d, patch = _lies_ordner(_zip_auspacken(datei, tmp), standardname)
            except zipfile.BadZipFile as e:
                raise VariantenFehler(f"{datei.name} ist keine gültige ZIP-Datei.") from e
        elif datei.suffix.lower() in (".patch", ".diff"):
            d, patch = {"name": standardname}, datei
        else:
            raise VariantenFehler("Bitte eine .patch-, .diff- oder .zip-Datei oder einen Ordner wählen.")
        if patch is not None and not ist_patch(patch.read_text(encoding="utf-8", errors="replace")):
            raise VariantenFehler(f"{patch.name} sieht nicht wie ein Patch aus.")
        d = dict(d, eingebaut="", patch_extern="")
        if name:
            d["name"] = name
        v = _aus_json(d, None)
        v.name = freier_name(v.name)
        if patch is not None:
            v.patch_nutzen = True if v.patch_nutzen is None else v.patch_nutzen
        zustand, meldung = pruefen(v, patch, klon)
        speichern(v)
        if patch is not None:
            shutil.copy2(patch, v.ordner / PATCH)
            speichern(v)
    return Importiert(v, zustand, meldung)
