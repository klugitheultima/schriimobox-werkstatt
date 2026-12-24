"""Tests für schriimobox_werkstatt.medien (ohne Qt).

Alle Tests arbeiten in einem frisch erzeugten Beispiel-Projekt unter /tmp
(pytest tmp_path) mit ffmpeg-Sinustönen. Die echten Ordner werden nie berührt.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

os.environ.setdefault("SCHRIIMOBOX_WERKSTATT_KONFIG", "/tmp/schriimobox-test-konfig.json")

from schriimobox_werkstatt.medien import analyse, karte, plan as planmod, umwandeln, zwischenspeicher as zs  # noqa: E402

FFMPEG = shutil.which("ffmpeg")
braucht_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg fehlt")


# ------------------------------------------------------------------ Beispieldaten
def ton(ziel: Path, sekunden=3.0, freq=440, pegel=0.3, rate=44100, kanaele=2, extra=(), cover: Path | None = None):
    ziel.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi",
           "-i", f"sine=frequency={freq}:sample_rate={rate}:duration={sekunden}"]
    if cover:
        cmd += ["-i", str(cover), "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
    cmd += ["-af", f"volume={pegel}", "-ac", str(kanaele), "-ar", str(rate), *extra, str(ziel)]
    subprocess.run(cmd, check=True)
    return ziel


def bild(ziel: Path, farbe="red"):
    ziel.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={farbe}:s=64x64",
                    "-frames:v", "1", str(ziel)], check=True)
    return ziel


def beispiel_projekt(basis: Path) -> dict:
    """Projekt wie beim Nutzer: SD-Quelle mit mp3/, advert/, 01..03 (02 leer = Platzhalter),
    plan.json bis Ordner 04 (04 auf der Platte fehlt = Lücke), dazu ein Ordner mit neuer Musik."""
    sd = basis / "SDKarte - schlank"
    for i in (1, 2):
        ton(sd / "mp3" / f"{i:04d}.mp3", 0.5, extra=["-b:a", "64k"])
    ton(sd / "advert" / "0001.mp3", 0.5, extra=["-b:a", "64k"])
    ton(sd / "01" / "001 - Folge eins.mp3", 1, extra=["-b:a", "128k"])
    ton(sd / "01" / "005 - Folge fünf.mp3", 1, extra=["-b:a", "128k"])
    (sd / "02").mkdir()
    for i in range(1, 4):
        ton(sd / "03" / f"{i:03d} - Lied {i}.mp3", 1, extra=["-b:a", "128k"])
    (sd / "03" / "._001 - Lied 1.mp3").write_bytes(b"macos-muell")
    (sd / "LIESMICH.txt").write_text("Hallo", encoding="utf-8")
    plan = [
        {"nr": 1, "serie": "Testserie", "teil": 1, "art": "serie",
         "episoden": [{"titel": f"{i:03d} - Folge", "von": i, "bis": i, "cover": None, "auf_karte": i in (1, 5)}
                      for i in range(1, 9)]},
        {"nr": 2, "serie": "Testserie", "teil": 2, "art": "serie",
         "episoden": [{"titel": "009 - Folge", "von": 1, "bis": 4, "cover": None, "auf_karte": False}]},
        {"nr": 3, "serie": "Musik 1 (Tauschordner)", "art": "tausch", "inhalt": "Alte Lieder", "slot": 1,
         "episoden": [{"titel": "Musik 1", "von": 1, "bis": 3, "cover": None, "auf_karte": True}]},
        {"nr": 4, "serie": "Nur im Plan", "art": "album",
         "episoden": [{"titel": "Nur im Plan", "von": 1, "bis": 2, "cover": None, "auf_karte": False}]},
    ]
    pp = basis / "sd-karte" / "werkzeug" / "plan.json"
    pp.parent.mkdir(parents=True)
    pp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    cover = basis / "sd-karte" / "cover"; cover.mkdir()
    neu = basis / "Neue Musik" / "Tolles Album [abcdef1234]"
    bild(neu / "cover.jpg", "blue")
    ton(neu / "02 Zweites.mp3", 3, 550, 0.05, extra=["-q:a", "4"])             # leise, VBR
    ton(neu / "01 Erstes.mp3", 3, 440, 7.0, 48000, 1, extra=["-b:a", "320k"])  # laut, 48 kHz Mono, 320k
    ton(neu / "03 Drittes.flac", 3, 660, 0.3)
    hp = basis / "Neue Musik" / "Hörspiel"
    ton(hp / "Folge 10" / "Teil 1.mp3", 2, extra=["-b:a", "128k"])
    ton(hp / "Folge 10" / "Teil 2.mp3", 2, extra=["-b:a", "128k"])
    ton(hp / "Folge 11" / "Teil 1.mp3", 2, extra=["-b:a", "128k"])
    mit_cover = ton(basis / "Neue Musik" / "mit_cover.mp3", 2, pegel=3, cover=bild(basis / "c.png", "green"),
                    extra=["-b:a", "128k", "-id3v2_version", "3", "-metadata", "title=Mit Cover"])
    return {"sd": sd, "plan": pp, "cover": cover, "neu": neu, "hoerspiel": hp, "mit_cover": mit_cover,
            "zw": basis / "werkstatt-zwischenspeicher"}


def hashes(ordner: Path) -> dict:
    return {str(p.relative_to(ordner)): hashlib.md5(p.read_bytes()).hexdigest()
            for p in sorted(ordner.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def vorlage(tmp_path_factory):
    if not FFMPEG:
        pytest.skip("ffmpeg fehlt")
    b = tmp_path_factory.mktemp("vorlage")
    beispiel_projekt(b)
    return b


@pytest.fixture
def projekt(vorlage, tmp_path):
    ziel = tmp_path / "projekt"
    shutil.copytree(vorlage, ziel)
    d = {"sd": ziel / "SDKarte - schlank", "plan": ziel / "sd-karte/werkzeug/plan.json",
         "cover": ziel / "sd-karte/cover", "neu": ziel / "Neue Musik/Tolles Album [abcdef1234]",
         "hoerspiel": ziel / "Neue Musik/Hörspiel", "mit_cover": ziel / "Neue Musik/mit_cover.mp3",
         "zw": ziel / "werkstatt-zwischenspeicher", "basis": ziel}
    d["zw"].mkdir()
    return d


# ------------------------------------------------------------------ Umwandeln-Grundlagen
def test_gain_wie_aufbereiten_sh():
    assert umwandeln.gain_fuer(-30, -18) == 12          # Obergrenze
    assert umwandeln.gain_fuer(-5, -18) == -13
    assert umwandeln.gain_fuer(10, -18) == -20          # Untergrenze
    assert umwandeln.gain_fuer(-65, -18) == 0           # Stille
    assert umwandeln.gain_fuer(None, -18) == 0
    assert umwandeln.Zielformat().limit_linear == pytest.approx(0.8913, abs=1e-3)


def test_album_lautheit():
    assert umwandeln.album_lautheit([(-18, 10), (-18, 30)]) == pytest.approx(-18)
    l = umwandeln.album_lautheit([(-10, 10), (-30, 10)])
    assert -13.1 < l < -12.9                            # energetisches Mittel
    assert umwandeln.album_lautheit([(None, 3)]) is None


def test_zielformat_dict():
    z = umwandeln.Zielformat.aus_dict({"bitrate_k": "96", "kanaele": 1, "unbekannt": 5})
    assert z.bitrate_k == 96 and z.kanaele == 1 and z.lufs == -18.0
    assert umwandeln.Zielformat.aus_dict(z.als_dict()) == z
    assert "Mono" in z.beschreibung()


def test_befehl_entspricht_aufbereiten_sh(tmp_path):
    b = umwandeln.befehl(Path("a.flac"), Path("b.mp3"), umwandeln.Zielformat(), 3.5)
    s = " ".join(b)
    for teil in ("libmp3lame", "-b:a 128k", "-id3v2_version 0", "-write_id3v1 0", "-write_xing 0",
                 "volume=3.5dB", "alimiter=limit=0.8913:level=false:latency=true", "-map_metadata -1", "-ac 2"):
        assert teil in s


# ------------------------------------------------------------------ Analyse
@braucht_ffmpeg
def test_analyse_und_ampel(projekt):
    zf = umwandeln.Zielformat()
    vbr = analyse.analysieren(projekt["neu"] / "02 Zweites.mp3")
    laut = analyse.analysieren(projekt["neu"] / "01 Erstes.mp3")
    flac = analyse.analysieren(projekt["neu"] / "03 Drittes.flac")
    cov = analyse.analysieren(projekt["mit_cover"])
    ok = analyse.analysieren(projekt["sd"] / "03" / "001 - Lied 1.mp3")
    assert vbr.ok and vbr.cbr is False and vbr.codec == "mp3"
    assert laut.cbr is True and laut.bitrate_k == 320 and laut.abtastrate == 48000 and laut.kanaele == 1
    assert flac.codec == "flac" and flac.cbr is None
    assert cov.cover and cov.tags
    assert ok.cbr is True and ok.bitrate_k == 128
    assert vbr.lufs is not None and laut.lufs is not None and laut.lufs > vbr.lufs + 15
    assert laut.spitze_dbfs is not None and laut.spitze_dbfs > -6
    assert 2.9 < (vbr.dauer_s or 0) < 3.2
    assert analyse.bewerten(flac, zf)[0] == "rot"
    a, gr = analyse.bewerten(vbr, zf, zf.lufs)
    assert a == "gelb" and any("VBR" in g for g in gr)
    assert analyse.bewerten(cov, zf, None)[0] == "gelb"


@braucht_ffmpeg
def test_mp3_rahmen_erkennung(projekt):
    raten, art = analyse.mp3_bitraten(projekt["neu"] / "02 Zweites.mp3")
    assert art == "Xing" or len(raten) > 1
    raten, _ = analyse.mp3_bitraten(projekt["sd"] / "03" / "001 - Lied 1.mp3")
    assert raten == {128}


def test_kaputte_datei(tmp_path):
    p = tmp_path / "kaputt.mp3"; p.write_bytes(b"\x00" * 1000)
    a = analyse.analysieren(p)
    assert a.ampel == "rot" and not a.ok


# ------------------------------------------------------------------ Umwandeln
@braucht_ffmpeg
@pytest.mark.parametrize("kanaele", [2, 1])
def test_umwandeln_ergebnis_passt(projekt, tmp_path, kanaele):
    zf = umwandeln.Zielformat(kanaele=kanaele)
    q = projekt["mit_cover"]; vorher = q.read_bytes()
    z = tmp_path / "aus.mp3"
    r = umwandeln.umwandeln(q, z, zf)
    assert r.ok, r.meldung
    assert q.read_bytes() == vorher                      # Original unverändert
    a = analyse.analysieren(z)
    assert a.codec == "mp3" and a.bitrate_k == 128 and a.cbr is True
    assert a.abtastrate == 44100 and a.kanaele == kanaele
    assert not a.cover and not a.tags
    assert abs(a.lufs - (-18)) < 1.0
    assert a.spitze_dbfs <= -0.7
    assert analyse.bewerten(a, zf, zf.lufs)[0] == "gruen"
    with open(z, "rb") as f:
        assert f.read(3) != b"ID3"


@braucht_ffmpeg
def test_umwandeln_abbruch(projekt, tmp_path):
    ev = threading.Event(); ev.set()
    r = umwandeln.umwandeln(projekt["neu"] / "03 Drittes.flac", tmp_path / "x.mp3", umwandeln.Zielformat(),
                            gain=0, abbruch=ev)
    assert not (tmp_path / "x.mp3").exists() or r.ok


# ------------------------------------------------------------------ Plan / Übersicht
@braucht_ffmpeg
def test_uebersicht_und_naechster_ordner(projekt):
    plan = planmod.laden(projekt["plan"])
    infos = planmod.uebersicht(projekt["sd"], plan)
    namen = [i.name for i in infos]
    assert namen == ["mp3", "advert", "01", "02", "03", "04"]
    i01 = infos[2]
    assert i01.dateien == 2 and i01.episoden_auf_karte == 2 and len(i01.episoden) == 8
    assert infos[3].dateien == 0 and infos[3].vorhanden            # leerer Platzhalter
    assert not infos[5].vorhanden                                  # 04 nur im Plan
    assert infos[4].dateien == 3                                   # ._-Datei zählt nicht
    assert planmod.naechster_freier_ordner(projekt["sd"], plan) == 5   # hinter 04 (Plan), Lücken bleiben
    assert planmod.naechste_dateinummer(projekt["sd"] / "01", plan[0]) == 9   # Plan bis 8 > Platte 005
    assert planmod.naechste_dateinummer(projekt["sd"] / "03", plan[2]) == 4


def test_plan_sicherung(tmp_path):
    p = tmp_path / "plan.json"; p.write_text("[]")
    bak = planmod.speichern(p, [{"nr": 2}, {"nr": 1}])
    assert bak and bak.exists() and bak.read_text() == "[]" and ".bak-" in bak.name
    assert [o["nr"] for o in json.loads(p.read_text())] == [1, 2]


def test_zielname():
    assert zs.zielname(7, 'Wer?/Was: "Hä"') == '007 - Wer__Was_ _Hä_.mp3'
    assert len(zs.zielname(1, "x" * 300)) == 124
    assert zs.titel_aus_name("Lied [abcdef1234].mp3") == "Lied"
    with pytest.raises(ValueError):
        zs.zielname(256, "x")


# ------------------------------------------------------------------ Zwischenspeicher → SD-Quelle
@braucht_ffmpeg
def test_neuer_ordner_ganzer_ablauf(projekt):
    zf = umwandeln.Zielformat()
    orig = hashes(projekt["neu"]); sd_vorher = hashes(projekt["sd"])
    e = zs.neu(projekt["zw"], "", "album")
    n = zs.hinzufuegen(e, [projekt["neu"]])
    assert n == 3 and e.name == "Tolles Album [abcdef1234]"
    e.daten["name"] = "Tolles Album"
    assert [d["titel"] for d in e.dateien] == ["01 Erstes", "02 Zweites", "03 Drittes"]
    assert e.daten["cover"]
    zs.reihenfolge(e, [e.dateien[1]["id"], e.dateien[0]["id"], e.dateien[2]["id"]])
    assert e.dateien[0]["titel"] == "02 Zweites"
    zs.alle_analysieren(e, zf)
    assert all(d["analyse"]["ampel"] for d in e.dateien)
    # FLAC noch nicht umgewandelt → Übernehmen verweigert
    v = zs.vorschau(e, projekt["sd"], planmod.laden(projekt["plan"]))
    assert not v.ok and any("kein MP3" in f for f in v.fehler)
    erg = zs.alle_umwandeln(e, zf)
    assert all(r.ok for r in erg)
    # gemeinsamer Album-Pegel: alle Dateien gleicher gain
    assert len({d["gain"] for d in e.dateien}) == 1
    zs.alle_analysieren(e, zf)
    assert all(d["analyse_fertig"]["cbr"] for d in e.dateien)
    v = zs.vorschau(e, projekt["sd"], planmod.laden(projekt["plan"]))
    assert v.ok and v.nr == 5 and v.start == 1
    b = zs.uebernehmen(e, projekt["sd"], projekt["plan"], projekt["cover"])
    assert b.nr == 5
    neu_namen = sorted(p.name for p in (projekt["sd"] / "05").iterdir())
    assert neu_namen == ["001 - 02 Zweites.mp3", "002 - 01 Erstes.mp3", "003 - 03 Drittes.mp3"]
    # Original nie verändert, bestehende SD-Dateien unverändert
    assert hashes(projekt["neu"]) == orig
    nachher = hashes(projekt["sd"])
    assert {k: v for k, v in nachher.items() if not k.startswith("05/")} == sd_vorher
    # Plan ergänzt + Sicherung
    plan = planmod.laden(projekt["plan"])
    o = planmod.ordner_im_plan(plan, 5)
    assert o["serie"] == "Tolles Album" and o["art"] == "album"
    assert o["episoden"][0]["von"] == 1 and o["episoden"][0]["bis"] == 3
    assert list(projekt["plan"].parent.glob("plan.json.bak-*"))
    assert [p.name for p in projekt["cover"].iterdir()] == ["05-001 Tolles Album.jpg"]
    assert o["episoden"][0]["cover"].endswith("05-001 Tolles Album.jpg")
    assert planmod.ordner_im_plan(plan, 1) == planmod.ordner_im_plan(json.loads(
        (sorted(projekt["plan"].parent.glob("plan.json.bak-*"))[0]).read_text()), 1)


@braucht_ffmpeg
def test_anhaengen_serie_hinter_plan(projekt):
    zf = umwandeln.Zielformat()
    e = zs.neu(projekt["zw"], "Testserie", "serie", "anhaengen", 1)
    zs.hinzufuegen(e, [projekt["hoerspiel"]])
    assert [d["gruppe"] for d in e.dateien] == ["Hörspiel/Folge 10", "Hörspiel/Folge 10", "Hörspiel/Folge 11"]
    zs.alle_umwandeln(e, zf)
    assert len({d["gain"] for d in e.dateien}) >= 1
    vorher = hashes(projekt["sd"] / "01")
    b = zs.uebernehmen(e, projekt["sd"], projekt["plan"], projekt["cover"])
    namen = sorted(p.name for p in (projekt["sd"] / "01").iterdir())
    # 001 und 005 bleiben, neue ab 009 (Plan reicht bis 008)
    assert namen == ["001 - Folge eins.mp3", "005 - Folge fünf.mp3", "009 - Teil 1.mp3",
                     "010 - Teil 2.mp3", "011 - Teil 1.mp3"]
    assert all(hashes(projekt["sd"] / "01")[k] == v for k, v in vorher.items())
    o = planmod.ordner_im_plan(planmod.laden(projekt["plan"]), 1)
    neu_ep = o["episoden"][8:]
    assert [(x["titel"], x["von"], x["bis"]) for x in neu_ep] == [("Folge 10", 9, 10), ("Folge 11", 11, 11)]
    assert len(o["episoden"]) == 10 and b.nr == 1


@braucht_ffmpeg
def test_tauschordner(projekt):
    zf = umwandeln.Zielformat()
    e = zs.neu(projekt["zw"], "Neue Party", "album", "tausch", 3)
    zs.hinzufuegen(e, [projekt["neu"] / "01 Erstes.mp3", projekt["neu"] / "02 Zweites.mp3"])
    v = zs.vorschau(e, projekt["sd"], planmod.laden(projekt["plan"]))
    assert v.ok and not v.hinweise or all("Tauschordner" not in h for h in v.hinweise)
    assert len(v.alte_dateien) == 3
    zs.alle_umwandeln(e, zf)
    b = zs.uebernehmen(e, projekt["sd"], projekt["plan"], None)
    namen = sorted(p.name for p in (projekt["sd"] / "03").iterdir())
    assert namen == ["._001 - Lied 1.mp3", "001 - 01 Erstes.mp3", "002 - 02 Zweites.mp3"]
    gesichert = sorted(p.name for p in Path(b.alt_gesichert).iterdir())
    assert gesichert == ["001 - Lied 1.mp3", "002 - Lied 2.mp3", "003 - Lied 3.mp3"]
    o = planmod.ordner_im_plan(planmod.laden(projekt["plan"]), 3)
    assert o["inhalt"] == "Neue Party" and o["episoden"][0]["bis"] == 2 and o["art"] == "tausch"
    assert zs.eintraege(projekt["zw"])[0].id == e.id     # _sicherung wird nicht als Eintrag gezeigt


@braucht_ffmpeg
def test_tausch_warnung_bei_normalem_ordner(projekt):
    e = zs.neu(projekt["zw"], "X", "album", "tausch", 1)
    zs.hinzufuegen(e, [projekt["neu"] / "01 Erstes.mp3"])
    v = zs.vorschau(e, projekt["sd"], planmod.laden(projekt["plan"]))
    assert any("NICHT als Tauschordner" in h for h in v.hinweise)


@braucht_ffmpeg
def test_bestehenden_ordner_neu_aufbereiten(projekt):
    zf = umwandeln.Zielformat(bitrate_k=96)
    plan = planmod.laden(projekt["plan"])
    e = zs.aus_ordner_aufbereiten(projekt["zw"], projekt["sd"], 3, plan)
    assert [d["alt_name"] for d in e.dateien] == ["001 - Lied 1.mp3", "002 - Lied 2.mp3", "003 - Lied 3.mp3"]
    v = zs.vorschau(e, projekt["sd"], plan)
    assert not v.ok                                    # noch nichts umgewandelt
    zs.alle_umwandeln(e, zf, nur_ids=[e.dateien[0]["id"], e.dateien[2]["id"]])
    b = zs.uebernehmen(e, projekt["sd"], projekt["plan"], None)
    namen = sorted(p.name for p in (projekt["sd"] / "03").iterdir() if not p.name.startswith("."))
    assert namen == ["001 - Lied 1.mp3", "002 - Lied 2.mp3", "003 - Lied 3.mp3"]
    assert analyse.analysieren(projekt["sd"] / "03" / "001 - Lied 1.mp3", False).bitrate_k == 96
    assert analyse.analysieren(projekt["sd"] / "03" / "002 - Lied 2.mp3", False).bitrate_k == 128
    assert sorted(p.name for p in Path(b.alt_gesichert).iterdir()) == ["001 - Lied 1.mp3", "003 - Lied 3.mp3"]
    assert not list(projekt["plan"].parent.glob("plan.json.bak-*"))   # Plan unverändert


@braucht_ffmpeg
def test_eingebettetes_cover_wird_gesichert(projekt):
    e = zs.neu(projekt["zw"], "Mit Cover", "serie")
    zs.hinzufuegen(e, [projekt["mit_cover"]])
    assert e.dateien[0]["gruppe"] is None
    zs.alle_analysieren(e, umwandeln.Zielformat())
    b = zs.uebernehmen(e, projekt["sd"], projekt["plan"], projekt["cover"])   # MP3 → ohne Umwandeln erlaubt
    assert [Path(c).name for c in b.cover] == ["05-001 mit_cover.jpg"]
    assert (projekt["sd"] / "05" / "001 - mit_cover.mp3").exists()


@braucht_ffmpeg
def test_zu_viele_dateien(projekt):
    e = zs.neu(projekt["zw"], "Voll", "album", "anhaengen", 3)
    zs.hinzufuegen(e, [projekt["neu"] / "01 Erstes.mp3"])
    d = e.dateien[0]
    e.daten["dateien"] = [dict(d, id=f"x{i}") for i in range(253)]
    v = zs.vorschau(e, projekt["sd"], planmod.laden(projekt["plan"]))
    assert any("255" in f for f in v.fehler)


# ------------------------------------------------------------------ SD-Karte
LSBLK_BEISPIEL = {"blockdevices": [
    {"name": "nvme0n1", "path": "/dev/nvme0n1", "size": 512110190592, "rm": False, "hotplug": False, "tran": "nvme",
     "type": "disk", "vendor": None, "model": "Samsung SSD", "children": [
         {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "size": 5e11, "type": "part", "mountpoint": "/"}]},
    {"name": "sdb", "path": "/dev/sdb", "size": 31914983424, "rm": True, "hotplug": True, "tran": "usb",
     "type": "disk", "vendor": "Generic ", "model": "STORAGE DEVICE", "children": [
         {"name": "sdb1", "path": "/dev/sdb1", "size": 31913934848, "type": "part", "fstype": "vfat",
          "label": "MEINEBOX", "mountpoint": "/media/x/MEINEBOX"}]},
    {"name": "sdc", "path": "/dev/sdc", "size": 128000000000, "rm": True, "hotplug": True, "tran": "usb", "type": "disk"},
    {"name": "mmcblk0", "path": "/dev/mmcblk0", "size": 15931539456, "rm": "0", "hotplug": "1", "tran": None,
     "type": "disk", "children": []},
    {"name": "sdd", "path": "/dev/sdd", "size": 16000000000, "rm": True, "hotplug": True, "tran": "usb",
     "type": "disk", "children": [{"name": "sdd1", "path": "/dev/sdd1", "size": 1, "mountpoint": "/home"}]},
    {"name": "sde", "path": "/dev/sde", "size": 0, "rm": True, "hotplug": True, "tran": "usb", "type": "disk"},
    {"name": "loop0", "path": "/dev/loop0", "size": 1000, "rm": False, "hotplug": False, "type": "loop"},
]}


def test_kandidaten_filter():
    k = karte.kandidaten_aus_lsblk(LSBLK_BEISPIEL)
    assert [g.pfad for g in k] == ["/dev/sdb", "/dev/mmcblk0"]
    assert k[0].modell == "Generic STORAGE DEVICE" and k[0].mountpoints == ["/media/x/MEINEBOX"]
    assert not k[0].ueber_32gb
    assert "MEINEBOX" in k[0].text()
    assert karte.geraet_zu_mountpoint(Path("/media/x/MEINEBOX"), k)[1]["pfad"] == "/dev/sdb1"


def test_kurzname_wie_skript():
    assert karte.kurzname("001 - Titel.mp3") == "001.MP3"
    assert karte.kurzname("0001.mp3") == "0001.MP3"
    assert karte.kurzname("012.MP3") == "012.MP3"
    assert karte.kurzname("001_Lied.Mp3") == "001.MP3"
    assert karte.kurzname("0012345.mp3") == "0012345.mp3"   # zu viele Ziffern → bleibt
    assert karte.kurzname("Lied.mp3") == "Lied.mp3"
    assert karte.kurzname("cover.jpg") == "cover.jpg"


def test_formatier_befehl_defensiv():
    b = karte.formatier_befehl("/dev/sdb", "schriimobox", 31914983424)
    assert b[-3:] == ["/dev/sdb", "SCHRIIMOBOX", "31914983424"] and "mkfs.vfat -F 32" in b[3]
    for falsch in ("/dev/sdb1", "/dev/nvme0n1", "/dev/sda; rm -rf /", "sdb", ""):
        with pytest.raises(ValueError):
            karte.formatier_befehl(falsch, "X", 1000)
    for groesse in (0, -1, 128_000_000_000, "123", True):
        with pytest.raises(ValueError):
            karte.formatier_befehl("/dev/sdb", "X", groesse)
    assert karte.label_pruefen("Meine Box!") == "MEINE_BOX_"
    assert karte.partition_von("/dev/mmcblk0") == "/dev/mmcblk0p1"
    assert karte.partition_von("/dev/sdb") == "/dev/sdb1"


@braucht_ffmpeg
def test_auf_karte_kopieren(projekt, tmp_path):
    ziel = tmp_path / "karte"; ziel.mkdir()
    (ziel / "System Volume Information").mkdir()
    staende = []
    sd_vorher = hashes(projekt["sd"])
    n = karte.auf_karte_kopieren(projekt["sd"], ziel, staende.append)
    assert n == 2 + 1 + 2 + 3
    assert hashes(projekt["sd"]) == sd_vorher
    oben = sorted(p.name for p in ziel.iterdir())
    assert oben == ["01", "02", "03", "LIESMICH.txt", "System Volume Information", "advert", "mp3"]
    assert sorted(p.name for p in (ziel / "01").iterdir()) == ["001.MP3", "005.MP3"]
    assert sorted(p.name for p in (ziel / "03").iterdir()) == ["001.MP3", "002.MP3", "003.MP3"]  # kein ._
    assert sorted(p.name for p in (ziel / "mp3").iterdir()) == ["0001.MP3", "0002.MP3"]
    assert (ziel / "02").is_dir() and not any((ziel / "02").iterdir())
    # Reihenfolge: mp3, advert, 01, 03 – Dateien in Namensfolge
    ordner_folge = [s.ordner for s in staende if s.ordner]
    assert ordner_folge == ["mp3", "mp3", "advert", "01", "01", "03", "03", "03"]
    assert staende[-1].prozent == 100
    assert (ziel / "03" / "002.MP3").read_bytes() == (projekt["sd"] / "03" / "002 - Lied 2.mp3").read_bytes()
    # zweites Mal: Ziel nicht leer → verweigert
    with pytest.raises(RuntimeError, match="nicht leer"):
        karte.auf_karte_kopieren(projekt["sd"], ziel)


@braucht_ffmpeg
def test_kopieren_doppelte_nummer(projekt, tmp_path):
    shutil.copy(projekt["sd"] / "03" / "001 - Lied 1.mp3", projekt["sd"] / "03" / "001 - Kopie.mp3")
    ziel = tmp_path / "k"; ziel.mkdir()
    with pytest.raises(RuntimeError, match="doppelt"):
        karte.auf_karte_kopieren(projekt["sd"], ziel)
    assert not any(ziel.iterdir())                       # nichts geschrieben


@braucht_ffmpeg
def test_kopieren_abbruch(projekt, tmp_path):
    ziel = tmp_path / "k"; ziel.mkdir()
    ev = threading.Event()
    def fort(s):
        if s.nr == 3:
            ev.set()
    with pytest.raises(InterruptedError):
        karte.auf_karte_kopieren(projekt["sd"], ziel, fort, ev)


# ------------------------------------------------------------------ Nachprüfung (Befunde der Prüfung)
def test_root_skript_prueft_vor_dem_loeschen():
    skript = karte.FORMATIER_SKRIPT
    loeschen = skript.index("wipefs")
    for pruefung in ("blockdev --getsize64", "/sys/block/", "HOTPLUG", "64000000000", "MOUNTPOINT", "/run/live",
                     "/cdrom", "/efi", '[ "$groesse" = "$erwartet" ]'):
        assert pruefung in skript and skript.index(pruefung) < loeschen, pruefung


def test_root_skript_bricht_bei_unbekanntem_geraet_ab(tmp_path):
    # Ohne root, mit einem Gerät, das es nicht gibt: muss vor jedem Löschbefehl mit 2 enden.
    for args in (["/dev/sdzz", "X", "1000"], ["/dev/sdb", "X", ""], ["/dev/nvme0n1", "X", "1"]):
        r = subprocess.run(["/bin/sh", "-c", karte.FORMATIER_SKRIPT, "formatieren", *args],
                           capture_output=True, text=True, timeout=20)
        assert r.returncode == 2, (args, r.stdout, r.stderr)
        assert "Lösche" not in r.stdout


def test_system_mounts_erweitert():
    for mp in ("/", "/boot/efi", "/efi", "/cdrom", "/run/live/medium", "/home/x", "[SWAP]"):
        assert karte.SYSTEM_MOUNTS.match(mp), mp
    assert not karte.SYSTEM_MOUNTS.match("/media/x/KARTE")
    daten = {"blockdevices": [{"name": "sdb", "path": "/dev/sdb", "size": 8_000_000_000, "rm": True,
                               "hotplug": True, "tran": "usb", "type": "disk",
                               "children": [{"name": "sdb1", "path": "/dev/sdb1", "mountpoint": "/run/live/medium"}]}]}
    assert karte.kandidaten_aus_lsblk(daten) == []


@pytest.mark.parametrize("inhalt, teil", [
    ('{"nr": 1}', "keine Liste"),
    ('[{"nr": "x"}]', "keine ganze Zahl"),
    ('[{"nr": 1}, {"nr": 1}]', "doppelt"),
    ('[{"nr": 100}]', "außerhalb"),
    ('[{"nr": 1, "episoden": {}}]', "keine Liste"),
    ('[{"nr": 1, "episoden": [{"von": 1, "bis": "zwei"}]}]', "bis"),
    ('[5]', "kein Ordner-Objekt"),
    ('[{"nr": 1', "nicht lesbar"),
])
def test_plan_validierung(tmp_path, inhalt, teil):
    p = tmp_path / "plan.json"; p.write_text(inhalt, encoding="utf-8")
    with pytest.raises(planmod.PlanFehler, match=teil):
        planmod.laden(p)


def test_plan_normalisiert(tmp_path):
    p = tmp_path / "plan.json"
    p.write_text('[{"nr": "3", "serie": "A", "episoden": [{"titel": "x", "von": "1", "bis": 2.0}]}]')
    o = planmod.laden(p)[0]
    assert o["nr"] == 3 and o["episoden"][0]["von"] == 1 and o["episoden"][0]["bis"] == 2


@braucht_ffmpeg
def test_kaputter_oder_fehlender_plan_wird_nie_ueberschrieben(projekt):
    e = zs.neu(projekt["zw"], "Neu", "album")
    zs.hinzufuegen(e, [projekt["neu"] / "01 Erstes.mp3"])
    sd_vorher = hashes(projekt["sd"])
    projekt["plan"].write_text('{"kaputt": true}', encoding="utf-8")
    with pytest.raises(planmod.PlanFehler):
        zs.uebernehmen(e, projekt["sd"], projekt["plan"], None)
    assert projekt["plan"].read_text() == '{"kaputt": true}'
    projekt["plan"].write_text("[]", encoding="utf-8")
    with pytest.raises(planmod.PlanFehler, match="leer"):
        zs.uebernehmen(e, projekt["sd"], projekt["plan"], None)
    projekt["plan"].unlink()
    with pytest.raises(planmod.PlanFehler, match="nicht gefunden"):
        zs.uebernehmen(e, projekt["sd"], projekt["plan"], None)
    assert not projekt["plan"].exists() and hashes(projekt["sd"]) == sd_vorher
    assert not e.gesperrt


@braucht_ffmpeg
def test_analyse_cache_greift(projekt):
    zf = umwandeln.Zielformat()
    e = zs.neu(projekt["zw"], "Cache", "album")
    zs.hinzufuegen(e, [projekt["neu"] / "01 Erstes.mp3"])
    assert zs.alle_analysieren(e, zf) == 1
    assert e.dateien[0]["analyse"]["schluessel"]
    assert zs.alle_analysieren(e, zf) == 0                       # nichts neu gemessen
    e2 = zs.Eintrag.laden(e.pfad)
    assert zs.alle_analysieren(e2, zf) == 0                      # auch nach dem Neuladen
    assert zs.alle_analysieren(e2, zf, neu_messen=True) == 1


def _rollback_pruefen(projekt, e, sd_vorher, plan_vorher, cover_vorher):
    assert hashes(projekt["sd"]) == sd_vorher
    assert projekt["plan"].read_text() == plan_vorher
    assert sorted(p.name for p in projekt["cover"].iterdir()) == cover_vorher
    assert not list(projekt["sd"].rglob("*.teil"))
    assert not (projekt["sd"] / "05").exists()
    assert not zs.Eintrag.laden(e.pfad).gesperrt


@braucht_ffmpeg
@pytest.mark.parametrize("modus", ["neu", "tausch"])
def test_uebernehmen_rollt_bei_fehler_zurueck(projekt, monkeypatch, modus):
    e = zs.neu(projekt["zw"], "Album", "album", modus, None if modus == "neu" else 3)
    zs.hinzufuegen(e, [projekt["neu"]])
    zs.alle_umwandeln(e, umwandeln.Zielformat())
    sd_vorher = hashes(projekt["sd"]); plan_vorher = projekt["plan"].read_text()
    cover_vorher = sorted(p.name for p in projekt["cover"].iterdir())

    # a) Plan schreiben schlägt fehl (nach dem Umbenennen)
    def kaputt(*a, **k):
        raise OSError("Platte voll")
    monkeypatch.setattr(planmod, "speichern", kaputt)
    with pytest.raises(OSError):
        zs.uebernehmen(e, projekt["sd"], projekt["plan"], projekt["cover"])
    _rollback_pruefen(projekt, e, sd_vorher, plan_vorher, cover_vorher)
    monkeypatch.undo()

    # b) Kopieren schlägt bei der zweiten Datei fehl
    echt = shutil.copyfile; n = {"i": 0}
    def zweite_kaputt(a, b, *x, **k):
        n["i"] += 1
        if n["i"] == 2:
            raise OSError("Lesefehler")
        return echt(a, b, *x, **k)
    monkeypatch.setattr(zs.shutil, "copyfile", zweite_kaputt)
    with pytest.raises(OSError):
        zs.uebernehmen(e, projekt["sd"], projekt["plan"], projekt["cover"])
    _rollback_pruefen(projekt, e, sd_vorher, plan_vorher, cover_vorher)
    monkeypatch.undo()

    # c) danach klappt es, und der Eintrag ist gesperrt
    zs.uebernehmen(e, projekt["sd"], projekt["plan"], projekt["cover"])
    assert zs.Eintrag.laden(e.pfad).gesperrt
    with pytest.raises(ValueError, match="schon übernommen"):
        zs.uebernehmen(e, projekt["sd"], projekt["plan"], projekt["cover"])
    with pytest.raises(ValueError, match="schon übernommen"):
        zs.hinzufuegen(e, [projekt["neu"] / "01 Erstes.mp3"])
    with pytest.raises(ValueError):
        zs.alle_umwandeln(e, umwandeln.Zielformat())
    # Kopien im Zwischenspeicher bleiben erhalten (nicht verschoben)
    assert all((e.pfad / d["fertig"]).is_file() for d in e.dateien)


@braucht_ffmpeg
def test_kein_rueckfall_auf_original_nach_umwandlung(projekt):
    e = zs.neu(projekt["zw"], "X", "album")
    zs.hinzufuegen(e, [projekt["neu"] / "01 Erstes.mp3"])
    zs.alle_umwandeln(e, umwandeln.Zielformat())
    (e.pfad / e.dateien[0]["fertig"]).unlink()
    v = zs.vorschau(e, projekt["sd"], planmod.laden(projekt["plan"]))
    assert not v.ok and any("umgewandelte Datei fehlt" in f for f in v.fehler)


@braucht_ffmpeg
def test_aufbereiten_ohne_alt_name_verweigert(projekt):
    plan = planmod.laden(projekt["plan"])
    e = zs.aus_ordner_aufbereiten(projekt["zw"], projekt["sd"], 3, plan)
    zs.alle_umwandeln(e, umwandeln.Zielformat())
    e.dateien[1]["alt_name"] = ""
    v = zs.vorschau(e, projekt["sd"], plan)
    assert not v.ok and any("ursprünglicher Dateiname" in f for f in v.fehler)
    sd_vorher = hashes(projekt["sd"])
    with pytest.raises(ValueError):
        zs.uebernehmen(e, projekt["sd"], projekt["plan"], None)
    assert hashes(projekt["sd"]) == sd_vorher and (projekt["sd"] / "03").is_dir()


# ------------------------------------------------------------------ Oberfläche (offscreen)
@pytest.fixture
def seite(projekt, tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from schriimobox_werkstatt import config
    from schriimobox_werkstatt.seiten import sdkarte as sk
    k = tmp_path / "konfig.json"
    k.write_text(json.dumps({"projekt": str(projekt["basis"])}), encoding="utf-8")
    monkeypatch.setenv("SCHRIIMOBOX_WERKSTATT_KONFIG", str(k))
    config.laden()
    monkeypatch.setattr(sk, "frage", lambda *a: True)
    meldungen = []
    monkeypatch.setattr(sk, "fehler", lambda w, t: meldungen.append(t))
    s = sk.Seite(None)
    s.meldungen = meldungen
    yield s
    s.abbrechen_fuer_ende()
    s.deleteLater(); app.processEvents()
    monkeypatch.undo()
    config.laden()


def _warte(s, sek=60):
    import time
    from PySide6.QtWidgets import QApplication
    ende = time.time() + sek
    while s.aufgabe is not None and time.time() < ende:
        QApplication.processEvents(); time.sleep(0.02)
    QApplication.processEvents()


@braucht_ffmpeg
@pytest.mark.parametrize("modus, nr", [("anhaengen", 1), ("tausch", 3), ("tausch", 1)])
def test_oberflaeche_ziel_bleibt_beim_bearbeiten(seite, projekt, modus, nr):
    e = zs.neu(projekt["zw"], "Etwas", "album", modus, nr)
    seite.eintraege_laden(e.id)
    assert seite.eintrag.id == e.id
    from schriimobox_werkstatt.seiten.sdkarte import ziel_aus_schluessel
    assert ziel_aus_schluessel(seite.f_ziel.currentData()) == (modus, nr)
    seite.f_name.setText("Anderer Name"); seite._eintrag_felder()
    seite.f_pegel.setCurrentIndex(1)                      # löst _eintrag_felder aus
    neu = zs.Eintrag.laden(e.pfad)
    assert (neu.modus, neu.nr, neu.name) == (modus, nr, "Anderer Name")
    # bewusst umstellen auf "neuer Ordner" geht weiterhin
    seite.f_ziel.setCurrentIndex(seite.f_ziel.findData("neu:"))
    assert zs.Eintrag.laden(e.pfad).modus == "neu"


@braucht_ffmpeg
def test_oberflaeche_kein_neuladen_waehrend_aufgabe(seite, projekt):
    seite._dateien_rein([projekt["neu"]], neu=True)
    assert seite.beschaeftigt()
    while seite.aufgabe is not None:
        alt = seite.eintrag
        seite.betreten()                                   # z. B. Seitenwechsel
        assert seite.eintrag is alt
        _warte(seite, 0.05)
    _warte(seite)            # danach startet automatisch das Prüfen
    assert seite.beschaeftigt() == ""
    e = zs.Eintrag.laden(seite.eintrag.pfad)
    assert len(e.dateien) == 3 and all(d["analyse"] for d in e.dateien)
    assert seite.f_name.isEnabled() and seite.b_format_speichern.isEnabled()


@braucht_ffmpeg
def test_oberflaeche_sperrt_speichern_und_bricht_ab(seite, projekt):
    seite._dateien_rein([projekt["neu"]], neu=True)
    assert not seite.b_format_speichern.isEnabled()
    seite.abbrechen_fuer_ende()
    assert seite.pool.activeThreadCount() == 0


def test_oberflaeche_ohne_zwischenspeicher(seite, monkeypatch):
    from schriimobox_werkstatt import config
    def kaputt(self):
        raise OSError("kein Projektordner")
    monkeypatch.setattr(config.Einstellungen, "pfad_zwischenspeicher", property(kaputt))
    assert seite._zw() is None
    seite.betreten()
    assert "Zwischenspeicher" in seite.banner_text.text()


def test_oberflaeche_kaputter_plan(seite, projekt):
    projekt["plan"].write_text("[{]", encoding="utf-8")
    seite.betreten()
    assert "fehlerhaft" in seite.banner_text.text()
