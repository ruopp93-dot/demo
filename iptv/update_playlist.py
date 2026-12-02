#!/usr/bin/env python3
"""Refresh one standalone IPTV M3U from open upstream playlists.

Requires only Python 3 standard library. Cached snapshots keep the last
successfully fetched version of each source if it is temporarily offline.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache"
OUTPUT = ROOT / "combined.m3u"

SOURCES = [
    ("adult", [
        "https://raw.githubusercontent.com/zwrt/IPTV/Files/Adult.m3u",
    ], "18+"),
    ("cinema_open", [
        "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/ru.m3u",
    ], "🎬 Кино на русском — открытые"),
    ("cinema_catalog", [
        "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/ru.m3u",
    ], "🎬 Кино — большой список"),
    ("cinema_freetv", [
        "https://raw.githubusercontent.com/boxer180/RUSSIA_TV/main/IPTV.m3u",
    ], "🎬 Кино — другие источники"),
    ("cinema_extra_iptvru", [
        "https://raw.githubusercontent.com/iptvru/iptv/main/ru%28ver48.0%29.m3u",
    ], "🎬 Кино — IPTVru"),
    ("cinema_extra_maxim", [
        "https://raw.githubusercontent.com/MaximKiselev/iptv/main/playlist.m3u",
    ], "🎬 Кино — MaximKiselev"),
    ("cinema_extra_boxer", [
        "https://raw.githubusercontent.com/boxer180/RUSSIA_TV/main/IPTV.m3u",
    ], "🎬 Кино — RUSSIA_TV"),
    ("cinema_extra_loganet", [
        "https://raw.githubusercontent.com/loganettv/playlists/main/mega.m3u",
    ], "🎬 Кино — Loganettv"),
    ("russian", [
        "https://raw.githubusercontent.com/LsMacox/iptv/main/playlist-working.m3u",
    ], "Русскоязычные"),
    ("reserve", [
        "https://raw.githubusercontent.com/smolnp/IPTVru/gh-pages/IPTVstable.m3u8",
        "https://smolnp.github.io/IPTVru/IPTVstable.m3u8",
    ], "Российские (резерв)"),
]


# The first list contains direct free broadcaster streams; extended lists
# contain publicly indexed URLs with availability and rights not verified.
CINEMA_IDS = {
    "Smotrim100Klassika.ru@SD",
    "Smotrim100Lyubov.ru@SD",
    "Smotrim100Gorkogo.ru@SD",
    "Smotrim100Muzhskoe.ru@SD",
    "Smotrim100Prazdnik.ru@SD",
    "Smotrim100Detskoe.ru@SD",
}
CINEMA_CATALOG_IDS = {
    "AmediaHit.ru@SD",
    "Bollywood.ru@HD",
    "Cinema.ru@SD",
    "Domkino.ru@SD",
    "DomkinoPremium.ru@SD",
    "Evrokino.ru@SD",
    "IllusionPlus.ru@SD",
    "IndiyskoyeKino.ru@SD",
    "Kineko.ru@HD",
    "Kino24.ru@SD",
    "KinoTV.ru@SD",
    "KinoHit.ru@SD",
    "Kinokomedija.ru@SD",
    "Kinomix.ru@SD",
    "Kinopokaz.ru@SD",
    "Kinopremyera.ru@SD",
    "Kinosemja.ru@SD",
    "Kinoseriya.ru@SD",
    "Kinosvidanie.ru@SD",
    "Kinouzhas.ru@SD",
    "MirSeriala.ru@SD",
    "MosfilmGoldCollection.ru@SD",
    "Muzhskoekino.ru@SD",
    "NasheLubimoeKino.ru@SD",
    "NasheNovoeKino.ru@SD",
    "RodnoeKino.ru@SD",
    "StarCinema.ru@SD",
    "STARTAir.ru@SD",
    "STARTWorld.ru@SD",
    "TV1000RussianKinoGlobal.ru@SD",
    "vijuTV1000.ru@SD",
    "vijuTV1000action.ru@SD",
    "vijuTV1000russkoe.ru@SD",
    "vijuPlusMegahit.ru@HD",
    "vijuPlusPremiere.ru@HD",
    "vijuPlusSerial.ru@HD",
    "vijuPlusComedy.ru@HD",
    "VelvetSovetskoeKino.ru@HD",
    "VelvetEuropeanMovies.ru@HD",
    "VelvetMentovskiyeSerialy.ru@HD",
}
CINEMA_FREETV_NAMES = {
    "Смотрим Кино и сериалы HD",
    "Смотрим Мелодрамы HD",
    "Смотрим Детям",
    "BackusTV",
    "BackusTV Страшное",
}
FAILED_HOSTS = ("http://31.148.48.15/", "https://31.148.48.15/")


def count_channels(raw: str) -> int:
    return sum(1 for line in raw.splitlines() if line.startswith("#EXTINF:"))


def load(urls: list[str], name: str) -> str:
    cache_file = CACHE / (name + ".m3u")
    for url in urls:
        try:
            req = Request(url, headers={"User-Agent": "Mozilla/5.0 IPTV-Playlist-Merger"})
            with urlopen(req, timeout=30) as response:
                raw = response.read(8_000_000).decode("utf-8-sig", errors="replace")
            if not raw.lstrip().startswith("#EXTM3U") or count_channels(raw) < 3:
                raise ValueError("invalid or empty M3U")
            cache_file.write_text(raw.replace("\r\n", "\n"), encoding="utf-8")
            print(f"{name}: loaded {count_channels(raw)} entries from {url}")
            return raw
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            print(f"{name}: source unavailable ({url}): {exc}", file=sys.stderr)
    if cache_file.exists():
        raw = cache_file.read_text(encoding="utf-8-sig")
        if raw.startswith("#EXTM3U") and count_channels(raw) > 0:
            print(f"{name}: using last cached snapshot ({count_channels(raw)} entries)")
            return raw
    print(f"{name}: no usable playlist yet", file=sys.stderr)
    return ""


def entries(raw: str, default_group: str):
    info = None
    extras = []
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF:"):
            info, extras = line, []
        elif info and line.startswith("#"):
            if line.startswith(("#EXTVLCOPT:", "#KODIPROP:", "#EXTGRP:", "#EXTHTTP:")):
                extras.append(line)
        elif info and line.startswith(("https://", "http://")):
            if not re.search(r'group-title="[^"]+"', info):
                prefix, sep, title = info.partition(",")
                if sep:
                    info = prefix + ' group-title="' + default_group + '",' + title
            elif default_group == "18+":
                info = re.sub(r'group-title="[^"]+"', 'group-title="18+"', info)
            yield [info, *extras, line], line
            info, extras = None, []


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    result = ['#EXTM3U url-tvg="https://iptvx.one/EPG" x-tvg-url="https://iptvx.one/EPG"']
    seen = set()
    counts = {}
    for name, urls, group in SOURCES:
        raw = load(urls, name)
        count = 0
        film_ids_seen = set()
        film_names_seen = set()
        items = list(entries(raw, group))
        if name == "cinema_catalog":
            # Prefer HTTPS over HTTP within each named channel if available.
            items.sort(key=lambda item: 0 if item[1].startswith("https://") else 1)
        for lines, url in items:
            # The user's TV consistently fails to play streams from this host.
            if url.startswith(FAILED_HOSTS):
                continue
            if name == "cinema_open":
                # Keep only direct broadcaster feeds of a few freely available
                # Russian-language movie channels, not pay-TV restreams.
                match = re.search(r'tvg-id="([^"]+)"', lines[0])
                channel_id = match.group(1) if match else ""
                if channel_id not in CINEMA_IDS or not url.startswith("https://stream.smotrim.ru/"):
                    continue
                if channel_id in film_ids_seen:
                    continue
                film_ids_seen.add(channel_id)
                translate = {
                    "Smotrim100Klassika.ru@SD": "Смотрим 100% Классика",
                    "Smotrim100Lyubov.ru@SD": "Смотрим 100% Любовь",
                    "Smotrim100Gorkogo.ru@SD": "Смотрим 100% Горького",
                    "Smotrim100Muzhskoe.ru@SD": "Смотрим 100% Мужское",
                    "Smotrim100Prazdnik.ru@SD": "Смотрим 100% Праздник",
                    "Smotrim100Detskoe.ru@SD": "Смотрим 100% Детское",
                }
                prefix, comma, old_name = lines[0].partition(",")
                if comma:
                    lines[0] = prefix + "," + translate.get(channel_id, old_name)
            if name == "cinema_catalog":
                match = re.search(r'tvg-id="([^"]+)"', lines[0])
                channel_id = match.group(1) if match else ""
                if channel_id not in CINEMA_CATALOG_IDS or channel_id in film_ids_seen:
                    continue
                film_ids_seen.add(channel_id)
            if name == "cinema_freetv":
                channel_name = lines[0].partition(",")[2].strip()
                if channel_name not in CINEMA_FREETV_NAMES or channel_name in film_names_seen:
                    continue
                film_names_seen.add(channel_name)
                lines[0] = re.sub(r'group-title="[^"]+"',
                                  'group-title="' + group + '"', lines[0])
            if name.startswith("cinema_extra_"):
                original_group = (re.search(r'group-title="([^"]+)"', lines[0]) or [None, ""])[1]
                expected_group = "Фильмовые" if name == "cinema_extra_iptvru" else "Кино"
                if original_group != expected_group:
                    continue
                lines[0] = re.sub(r'group-title="[^"]+"',
                                  'group-title="' + group + '"', lines[0])
            if url in seen:
                continue
            seen.add(url)
            result.extend(lines)
            count += 1
        counts[name] = count
    if not seen:
        raise SystemExit("No playlist sources available: refusing to overwrite output")
    OUTPUT.write_text("\n".join(result) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT}: {len(seen)} streams from {counts}")


if __name__ == "__main__":
    main()
