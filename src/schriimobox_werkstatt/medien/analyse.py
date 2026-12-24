"""Audiodateien untersuchen (ffprobe + ffmpeg ebur128) und mit dem Zielformat vergleichen."""
from __future__ import annotations
import json
import math
import re
import subprocess
from dataclasses import dataclass, asdict, field
from pathlib import Path

from .. import werkzeuge
from .umwandeln import KEIN_FENSTER, Zielformat, ffmpeg

AUDIO_ENDUNGEN = {".mp3", ".flac", ".wav", ".m4a", ".m4b", ".aac", ".ogg", ".oga", ".opus",
                  ".wma", ".aif", ".aiff", ".mp2", ".mka", ".webm", ".mp4"}
COVER_NAMEN = ("cover.jpg", "cover.jpeg", "cover.png", "folder.jpg", "folder.jpeg", "front.jpg", "front.jpeg")

LUFS_TOLERANZ = 1.0     # ±1 LU gilt als "passt"
ALBUM_TOLERANZ = 8.0    # bei gemeinsamem Album-Pegel: einzelne Lieder dürfen so weit abweichen
SPITZE_TOLERANZ = 0.3   # dB über der Grenze


def ist_audio(p: Path) -> bool:
    return p.suffix.lower() in AUDIO_ENDUNGEN and not p.name.startswith(".")


@dataclass
class Analyse:
    ok: bool = False
    fehler: str = ""
    format: str = ""          # Containerformat (mp3, flac, …)
    codec: str = ""           # Audio-Codec
    bitrate_k: int | None = None
    cbr: bool | None = None   # True = konstante Bitrate, False = variabel, None = unbekannt
    abtastrate: int | None = None
    kanaele: int | None = None
    dauer_s: float | None = None
    tags: bool = False
    cover: bool = False
    lufs: float | None = None
    spitze_dbfs: float | None = None
    groesse: int = 0
    gruende: list = field(default_factory=list)
    ampel: str = ""           # gruen / gelb / rot

    def als_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def aus_dict(cls, d: dict) -> "Analyse":
        a = cls()
        for k, v in (d or {}).items():
            if hasattr(a, k):
                setattr(a, k, v)
        return a


# ------------------------------------------------------------- MP3-Rahmen
_BR_V1 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, -1]
_BR_V2 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, -1]
_SR = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def _kopf(b: bytes, i: int):
    """MPEG-Audio Layer-III-Rahmenkopf an Position i → (bitrate_k, rahmenlänge) oder None."""
    if i + 4 > len(b) or b[i] != 0xFF or (b[i + 1] & 0xE0) != 0xE0:
        return None
    ver = (b[i + 1] >> 3) & 3; layer = (b[i + 1] >> 1) & 3
    bri = (b[i + 2] >> 4) & 15; sri = (b[i + 2] >> 2) & 3; pad = (b[i + 2] >> 1) & 1
    if ver == 1 or layer != 1 or bri in (0, 15) or sri == 3:
        return None
    br = (_BR_V1 if ver == 3 else _BR_V2)[bri]; sr = _SR[ver][sri]
    laenge = (144000 * br // sr if ver == 3 else 72000 * br // sr) + pad
    return br, laenge


def mp3_bitraten(pfad: Path, max_rahmen: int = 400) -> tuple[set[int], str]:
    """Bitraten der ersten Rahmen und Art des Info-Rahmens ('Xing' = VBR, 'Info' = CBR,
    'VBRI' = VBR, '' = keiner)."""
    with open(pfad, "rb") as f:
        b = f.read(3_000_000)
    i = 0
    if b[:3] == b"ID3" and len(b) >= 10:
        groesse = (b[6] & 0x7F) << 21 | (b[7] & 0x7F) << 14 | (b[8] & 0x7F) << 7 | (b[9] & 0x7F)
        i = 10 + groesse + (10 if b[5] & 0x10 else 0)
    # Synchronisieren: zwei gültige Köpfe hintereinander
    while i < len(b) - 4:
        k = _kopf(b, i)
        if k and _kopf(b, i + k[1]):
            break
        i += 1
    else:
        return set(), ""
    art = ""
    k = _kopf(b, i)
    erster = b[i:i + k[1]]
    for marke in (b"Xing", b"Info", b"VBRI"):
        if marke in erster[:200]:
            art = marke.decode(); i += k[1]; break
    raten: set[int] = set(); n = 0
    while n < max_rahmen:
        k = _kopf(b, i)
        if not k:
            break
        raten.add(k[0]); i += k[1]; n += 1
    return raten, art


# ------------------------------------------------------------- ffprobe / ffmpeg
def ffprobe(pfad: Path) -> dict:
    exe = werkzeuge.finden("ffprobe") or "ffprobe"
    r = subprocess.run([exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(pfad)],
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **KEIN_FENSTER)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip() or "ffprobe-Fehler")
    return json.loads(r.stdout.decode("utf-8", "replace") or "{}")


_I_RE = re.compile(r"^\s*I:\s*(-?[0-9.]+|-inf)\s*LUFS", re.M)
_PEAK_RE = re.compile(r"^\s*Peak:\s*(-?[0-9.]+|-inf)\s*dBFS", re.M)


def _zahl(t: str) -> float:
    return -math.inf if t == "-inf" else float(t)


def lautheit(pfad: Path, abbruch=None) -> tuple[float | None, float | None]:
    """Integrierte Lautheit (LUFS) und Spitze (dBFS), gemessen als 44,1 kHz Stereo wie aufbereiten.sh."""
    b = [ffmpeg(), "-nostdin", "-hide_banner", "-nostats", "-i", str(pfad), "-map", "0:a:0", "-vn",
         "-af", "aresample=44100,aformat=channel_layouts=stereo,ebur128=framelog=quiet:peak=sample",
         "-f", "null", "-"]
    p = subprocess.Popen(b, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **KEIN_FENSTER)
    while True:
        try:
            _, err = p.communicate(timeout=0.5); break
        except subprocess.TimeoutExpired:
            if abbruch is not None and abbruch.is_set():
                p.kill(); p.communicate(); return None, None
    t = err.decode("utf-8", "replace")
    teil = t[t.rfind("Summary:"):] if "Summary:" in t else t
    i = _I_RE.findall(teil); pk = _PEAK_RE.findall(teil)
    lufs = _zahl(i[-1]) if i else None
    spitze = _zahl(pk[-1]) if pk else None
    if lufs is not None and not math.isfinite(lufs):
        lufs = -70.0
    if spitze is not None and not math.isfinite(spitze):
        spitze = -99.0
    return lufs, spitze


def _hat_tags_bytes(pfad: Path) -> bool:
    try:
        with open(pfad, "rb") as f:
            anfang = f.read(10)
            f.seek(0, 2); n = f.tell()
            if n >= 128:
                f.seek(n - 128); ende = f.read(128)
            else:
                ende = b""
            f.seek(max(0, n - 160)); ape = f.read(160)
    except OSError:
        return False
    return anfang[:3] == b"ID3" or ende[:3] == b"TAG" or b"APETAGEX" in ape


def analysieren(pfad: Path, mit_lautheit: bool = True, abbruch=None) -> Analyse:
    pfad = Path(pfad); a = Analyse()
    try:
        a.groesse = pfad.stat().st_size
        info = ffprobe(pfad)
    except Exception as e:   # noqa: BLE001 – jede Art Fehler als Text zeigen
        a.fehler = str(e)[:300] or "nicht lesbar"
        a.ampel = "rot"; a.gruende = ["Datei lässt sich nicht lesen"]
        return a
    fmt = info.get("format", {}) or {}
    streams = info.get("streams", []) or []
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not audio:
        a.fehler = "keine Tonspur"; a.ampel = "rot"; a.gruende = ["keine Tonspur gefunden"]
        return a
    a.ok = True
    a.format = (fmt.get("format_name") or "").split(",")[0]
    a.codec = audio.get("codec_name", "")
    try:
        a.abtastrate = int(audio.get("sample_rate") or 0) or None
    except ValueError:
        pass
    a.kanaele = audio.get("channels")
    try:
        a.dauer_s = float(fmt.get("duration") or audio.get("duration") or 0) or None
    except ValueError:
        pass
    br = audio.get("bit_rate") or fmt.get("bit_rate")
    try:
        a.bitrate_k = round(int(br) / 1000) if br else None
    except ValueError:
        pass
    a.cover = any(s.get("codec_type") == "video" for s in streams)
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    tags.pop("encoder", None)
    a.tags = bool(tags) or (a.codec == "mp3" and _hat_tags_bytes(pfad))
    if a.codec == "mp3":
        try:
            raten, art = mp3_bitraten(pfad)
            if art in ("Xing", "VBRI"):
                a.cbr = False
            elif raten:
                a.cbr = len(raten) == 1
                if a.cbr:
                    a.bitrate_k = next(iter(raten))
            elif art == "Info":
                a.cbr = True
        except OSError:
            pass
    elif a.codec in ("pcm_s16le", "pcm_s24le", "pcm_s16be", "pcm_f32le"):
        a.cbr = True
    if mit_lautheit:
        try:
            a.lufs, a.spitze_dbfs = lautheit(pfad, abbruch)
        except Exception as e:   # noqa: BLE001
            a.fehler = f"Lautheit: {e}"[:300]
    return a


def bewerten(a: Analyse, zf: Zielformat, lufs_ziel: float | None = None,
             toleranz: float = LUFS_TOLERANZ) -> tuple[str, list[str]]:
    """Ampel: 'gruen' = passt so, 'gelb' = spielbar, sollte aber aufbereitet werden,
    'rot' = muss umgewandelt werden (oder ist kaputt).
    lufs_ziel: None → Lautheit wird nicht geprüft. toleranz: erlaubte Abweichung in LU
    (bei Alben mit gemeinsamem Pegel größer, die Lieder behalten ihren Unterschied)."""
    if not a.ok:
        return "rot", [a.fehler or "nicht lesbar"]
    rot: list[str] = []; gelb: list[str] = []
    if a.codec != "mp3" or a.format != "mp3":
        rot.append(f"kein MP3 ({a.codec or a.format}) – muss umgewandelt werden")
    if a.abtastrate and a.abtastrate not in (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000):
        rot.append(f"Abtastrate {a.abtastrate} Hz kann der MP3-Player nicht")
    if a.abtastrate and a.abtastrate != zf.abtastrate:
        gelb.append(f"{a.abtastrate} Hz statt {zf.abtastrate} Hz")
    if a.kanaele and a.kanaele != zf.kanaele:
        gelb.append(f"{a.kanaele} Kanäle statt {zf.kanaele}")
    if a.cbr is False:
        gelb.append("variable Bitrate (VBR)")
    if a.bitrate_k and abs(a.bitrate_k - zf.bitrate_k) > 2:
        gelb.append(f"{a.bitrate_k} kbit/s statt {zf.bitrate_k}")
    if zf.tags_entfernen and (a.tags or a.cover):
        gelb.append("eingebettetes Cover (Start langsam)" if a.cover else "enthält Tags")
    if lufs_ziel is not None and a.lufs is not None and abs(a.lufs - lufs_ziel) > toleranz:
        wie = "zu leise" if a.lufs < lufs_ziel else "zu laut"
        gelb.append(f"{wie}: {a.lufs:.1f} LUFS statt {lufs_ziel:g}".replace(".", ","))
    if a.spitze_dbfs is not None and a.spitze_dbfs > zf.spitze_dbfs + SPITZE_TOLERANZ:
        gelb.append(f"Spitze {a.spitze_dbfs:.1f} dBFS zu hoch".replace(".", ","))
    if a.lufs is None and not rot:
        gelb.append("Lautheit nicht gemessen")
    if rot:
        return "rot", rot + gelb
    if gelb:
        return "gelb", gelb
    return "gruen", ["passt"]


def cover_im_ordner(ordner: Path) -> Path | None:
    try:
        namen = {p.name.lower(): p for p in Path(ordner).iterdir() if p.is_file()}
    except OSError:
        return None
    for n in COVER_NAMEN:
        if n in namen:
            return namen[n]
    return None
