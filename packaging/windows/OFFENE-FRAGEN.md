# Windows: offene Fragen und Entscheidungen

Stand: nur vorbereitet. Weder PyInstaller-Spec noch Inno-Setup-Skript wurden je gebaut oder getestet.

## Entscheidungen, die der Projektinhaber treffen muss

1. **ffmpeg / ffprobe mitliefern oder herunterladen?**
   Mitliefern (ca. 80-130 MB, Lizenz LGPL/GPL beachten, Quelle nennen) ist für Laien einfacher.
   Alternative: beim ersten Start herunterladen oder `winget install Gyan.FFmpeg` empfehlen.
   `werkzeuge.finden()` sucht bisher nur im PATH und in Linux-Ordnern; ein Ordner `werkzeuge` neben der .exe müsste ergänzt werden.
2. **avrdude mitliefern?** Unter Windows gibt es kein Paket wie `apt install avrdude`. PlatformIO bringt avrdude selbst mit
   (`~/.platformio/packages/tool-avrdude`, `firmware/geraete.py` kennt den Pfad schon). Dann reicht PlatformIO.
3. **PlatformIO unter Windows:** `pipx` ist dort unüblich. Optionen: `pip install platformio` in einer eigenen venv der App,
   oder PlatformIO beim ersten Bauen automatisch einrichten. Braucht außerdem Python und git auf dem Rechner
   (git for Windows) - oder die Firmware-Quellen als ZIP laden statt per git.
4. **Python mitliefern?** PyInstaller packt Python mit ein; aber PlatformIO braucht ein eigenes Python.
5. **CH340-Treiber:** Viele Nano-Nachbauten haben den Chip CH340. Windows 10/11 lädt den Treiber oft selbst über Windows Update,
   sonst muss er manuell installiert werden. Hinweis in der App und in der Anleitung (Fehlerhilfe) ergänzen; mitliefern wegen Lizenz prüfen.
6. **SD-Karte formatieren ohne udisks/pkexec/sfdisk:** `medien/karte.py` nutzt `lsblk`, `udisksctl`, `pkexec`, `sfdisk`, `mkfs.vfat`.
   Unter Windows nötig: Laufwerke über WMI/PowerShell (`Get-Disk`, `Get-Volume`) finden, formatieren mit `Format-Volume -FileSystem FAT32`
   bzw. `format /FS:FAT32` (Windows bietet FAT32 nur bis 32 GB; größere Karten brauchen ein Fremdwerkzeug, z. B. guiformat), und
   **Administratorrechte** (UAC-Abfrage, z. B. per `Start-Process -Verb RunAs`). Sicherheitsprüfung: nur Wechseldatenträger bis 64 GB.
   Alternative: nicht formatieren, sondern den Nutzer den Explorer verwenden lassen und nur Kopieren in fester Reihenfolge anbieten.
7. **Laufwerksbuchstaben:** Ziel ist ein Buchstabe (`E:\`) statt `/media/...`. Der Zielordner-Dialog und der Platzhalter
   `/media/…/SCHRIIMOBOX` in `seiten/sdkarte.py` müssen angepasst werden; Auswerfen per PowerShell (Volume-Dismount) statt `udisksctl unmount`.
   Der Befehl `sync` gibt es nicht (`os.sync` ebenfalls nicht), stattdessen Dateien schließen und Datenträger auswerfen.
8. **Code-Signatur / SmartScreen:** Ohne Zertifikat meldet Windows "Der Computer wurde durch Windows geschützt". Ein Code-Signing-Zertifikat kostet
   jährlich Geld. Alternativen: Hinweis in der README ("Weitere Informationen - Trotzdem ausführen"), Installation per `winget`/Microsoft Store, nur ZIP verteilen.
9. **Installer oder nur ZIP?** Inno Setup (Entwurf liegt vor) vs. portable ZIP-Ordner.
10. **Pfade:** `config.py` nutzt schon `%APPDATA%` und `%LOCALAPPDATA%`. Projektordner mit Leerzeichen, Umlauten und langen Pfaden (260 Zeichen) testen.
    `Path.home() / ".local/bin"` in `werkzeuge._EXTRA` gilt nur für Linux.
11. **Icon:** Windows braucht `icon.ico` (aus `daten/icon.svg` erzeugen, z. B. mit Inkscape/ImageMagick). Die Spec verweist darauf, die Datei fehlt noch.
12. **Qt-Plugins / Größe:** PySide6 ergibt ca. 200-300 MB. `excludes` in der Spec prüfen. Antivirus-Fehlalarme bei PyInstaller sind häufig.
13. **Test-Rechner:** Es gibt keinen Windows-Rechner zum Testen. Wer testet?

## Linux-spezifische Stellen im Code (Stand der Durchsicht)

| Datei | Stelle | Windows-Folge |
|---|---|---|
| `werkzeuge.py` | Hinweise "sudo apt install ...", `_EXTRA` mit `~/.local/bin`, `/usr/sbin`, `/sbin`; `udisksctl`, `mkfs.vfat` als Werkzeuge | Hinweistexte pro Plattform; die zwei SD-Werkzeuge entfallen |
| `medien/karte.py` | `lsblk` (JSON), Gerätenamen `/dev/sdX`, `/dev/mmcblkN` | Laufwerksliste über PowerShell/WMI |
| `medien/karte.py` | Formatieren als Shell-Skript mit `sfdisk`, `partprobe`, `udevadm`, `umount`, `mkfs.vfat` über `pkexec` | `Format-Volume`/diskpart mit UAC |
| `medien/karte.py` | `udisksctl mount/unmount` | Laufwerksbuchstabe, Auswerfen per PowerShell |
| `medien/karte.py` | Dateinamen `001.MP3`-Umbenennung, `os.sync` | `os.sync` fehlt unter Windows (ist schon mit `hasattr` abgesichert) |
| `seiten/sdkarte.py` | Platzhalter `/media/…`, Dialog-Startordner `/media`, `subprocess.run(["sync"])` | `sync` existiert nicht; Buchstaben statt `/media` |
| `firmware/geraete.py` | `/dev/ttyUSB0`, `/dev/ttyS*`-Filter, Gruppe `dialout` (`pwd`, `os.getuid`, `sudo usermod`) | Unter Windows `COMx`; Teile sind schon mit `sys.platform == "win32"` abgesichert (Modul `pwd` nur dort importieren, wo es existiert - prüfen!) |
| `firmware/geraete.py` | `~/.platformio/packages/tool-avrdude` | Unter Windows `%USERPROFILE%\.platformio\...` (gleiche Struktur, `avrdude.exe`) |
| `seiten/firmware.py` | Verweise auf `flash.sh`, PlatformIO per `pio` | `pio.exe`, evtl. `Scripts`-Ordner |
| `install.sh`, `uninstall.sh`, `.desktop` | nur Linux | Ersatz: Inno-Setup-Skript |
| Texte der Anleitung | Fehlerhilfe nennt `dialout` und `apt` | Windows-Abschnitt ergänzen (CH340, COM-Port, Geräte-Manager) |

Zeitpunkt der Durchsicht: Die anderen Seiten (SD-Karte, Karten, Firmware, Platine) waren zum Teil noch im Bau; die Tabelle nach deren Fertigstellung erneut mit
`grep -rnE "lsblk|udisks|/dev/|pkexec|dialout|sudo|/media|sync|\.sh" src/` prüfen.
