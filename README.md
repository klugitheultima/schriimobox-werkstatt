# Schriimobox-Werkstatt

Ein Programm für den Computer, das beim Bauen und Betreiben einer selbstgebauten
[TonUINO](https://www.tonuino.de)-Musikbox hilft (Arduino Nano, DFPlayer Mini, RFID-Leser RC522,
Firmware [TonUINO-TNG](https://github.com/tonuino/TonUINO-TNG)).

> [!WARNING]
> **Noch nicht (vollständig) getestet!** Dieses Programm ist ganz neu und bisher nur
> bedingt ausprobiert. Die automatischen Tests laufen durch, aber mit echter Hardware
> wurde noch kaum etwas geprüft: **SD-Karte formatieren und beschreiben, den Arduino Nano
> flashen, EEPROM löschen und Aufkleber drucken** sind ungetestet. Bitte vorher eine
> Sicherungskopie von SD-Karte und Projektordner machen. Nutzung auf eigene Gefahr –
> Rückmeldungen und Fehlerberichte sind sehr willkommen (GitHub-Issues).
> Windows wird noch nicht unterstützt (nur vorbereitet).

Die Werkstatt hat sieben Seiten:

| Seite | Wofür |
|---|---|
| **Start** | Willkommen, geführter Ablauf, zeigt was noch fehlt |
| **SD-Karte** | Musik hinzufügen, aufbereiten (gleiche Lautstärke, passendes MP3-Format), SD-Karte formatieren und in der richtigen Reihenfolge beschreiben |
| **Karten** | Kartenliste und Aufkleber für die RFID-Karten gestalten und drucken |
| **Firmware** | TonUINO-TNG einstellen, bauen, auf den Nano spielen, EEPROM löschen, seriellen Monitor ansehen |
| **Platine** | Bauteile, Netze, Pins und Bestückungsliste der Platine nachvollziehen |
| **Anleitung** | Bedienung der Box und der Werkstatt, mit Suche und Fehlerhilfe |
| **Einstellungen** | Projektordner, Pfade, Audio-Ziel, Werkzeug-Status |

<!-- Screenshots: hier einfügen -->
*(Screenshot folgt)*

## Projektordner: die App enthält keine privaten Daten

Die Werkstatt selbst ist nur das Werkzeug. **Musik, Cover, Kartenliste, Platinendateien
und eigene Firmware-Anpassungen liegen in deinem eigenen Projektordner**, den du beim ersten
Start unter *Einstellungen* auswählst. Daraus werden die Unterordner abgeleitet
(zum Beispiel `SDKarte - schlank`, `sd-karte/cover`, `platine`, `firmware`, `doku`); jeden
einzelnen kannst du auch selbst festlegen. Die Einstellungen werden in
`~/.config/schriimobox-werkstatt/` gespeichert.

## Installation (Linux)

```bash
git clone <Adresse dieses Repositories>
cd schriimobox-werkstatt
./install.sh
```

Das Skript braucht keine Administratorrechte. Es legt eine eigene Python-Umgebung unter
`~/.local/share/schriimobox-werkstatt/venv` an, einen Starter `~/.local/bin/schriimobox-werkstatt`
und einen Menüeintrag mit Symbol. Entfernen: `./uninstall.sh`.

Mit `./install.sh --mit-platformio` wird zusätzlich PlatformIO (zum Firmware-Bauen) per `pipx` installiert.

### Voraussetzungen

* Python 3.10 oder neuer (mit `venv`)
* Hilfsprogramme (Debian/Ubuntu): `sudo apt install ffmpeg avrdude udisks2 dosfstools fdisk pkexec git`
* PlatformIO zum Bauen der Firmware: `pipx install platformio`
* Zum Flashen des Nano: Benutzer in der Gruppe `dialout`
  (`sudo usermod -aG dialout $USER`, danach neu anmelden) und ein USB-**Daten**kabel.

Die Seiten *Start* und *Einstellungen* zeigen, welche Programme gefunden wurden und wie man fehlende installiert.

Windows ist in Vorbereitung, siehe `packaging/windows/OFFENE-FRAGEN.md`.

## Entwicklung

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m schriimobox_werkstatt          # starten
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest  # Tests
```

Aufbau: `src/schriimobox_werkstatt/seiten/` enthält je Seite ein Modul mit einer Klasse `Seite`
(siehe `seiten/__init__.py`). Die Anleitung liegt als HTML-Dateien in
`src/schriimobox_werkstatt/daten/anleitung/` (Inhaltsverzeichnis: `inhalt.json`). Links
`kapitel:<id>` springen zu einem Kapitel, `werkstatt:<seite>` zu einer Seite der App.

## Lizenz

GPL-3.0-or-later, siehe [LICENSE](LICENSE). Die Firmware TonUINO-TNG steht ebenfalls unter GPL-3.
