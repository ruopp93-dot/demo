#!/usr/bin/env python3
"""Build a single 18+ M3U of live TV plus individual videos.

Preserve prior entries that worked for the TV user. Check any *new* URLs
before adding them. Check is made from a GitHub runner, so cannot ensure
playback in a different network or region. Exclude private/leaked/age-
ambiguous footage and do not import those categories wholesale.
"""
from __future__ import annotations
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "combined.m3u"
REPORT = ROOT / "adult_availability_report.json"

SOURCES = [
    ("zwrt", "https://raw.githubusercontent.com/zwrt/IPTV/Files/Adult.m3u", None),
    ("TCatCloud", "https://raw.githubusercontent.com/TCatCloud/IPTV/Files/Adult.m3u", None),
    ("Loganettv", "https://raw.githubusercontent.com/loganettv/playlists/main/mega.m3u", "Эротика"),
    ("Frankjin", "https://raw.githubusercontent.com/Frankjin001/my-iptv-source/main/Adults.m3u", "成人"),
    ("AtsushiVOD", "https://raw.githubusercontent.com/atsushi444/iptv/main/adult.m3u", "Mp4"),
]
PROHIBITED = re.compile(
    r"leak|leaked|private[ -]?video|偷拍|流出|underage|minor|schoolgirl|\bteen\b|\bjk\b",
    re.IGNORECASE,
)


def fetch(url: str, limit: int = 8_000_000, timeout: int = 15) -> tuple[bytes,str,str]:
    req = Request(url, headers={
        "User-Agent": "VLC/3.0.20 LibVLC/3.0.20",
        "Accept": "application/vnd.apple.mpegurl, application/x-mpegURL, video/*, */*",
        "Range": "bytes=0-4095",
    })
    with urlopen(req, timeout=timeout) as resp:
        data = resp.read(limit)
        return data, resp.headers.get("Content-Type",""), resp.geturl()


def source_contents(url: str) -> str:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=25) as f:
        txt = f.read(8_000_000).decode("utf-8-sig", "replace")
    if "#EXTINF" not in txt:
        raise ValueError("source has no entries")
    return txt


def items(raw: str):
    meta = None
    options = []
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF:"):
            meta, options = line, []
        elif meta and line.startswith("#"):
            if line.startswith(("#EXTVLCOPT:", "#KODIPROP:")):
                options.append(line)
        elif meta and line.startswith(("http://", "https://")):
            yield meta, options, line
            meta, options = None, []


def probe(url: str) -> tuple[bool,str]:
    try:
        data, ctype, final_url = fetch(url, limit=4096, timeout=9)
        ctype = ctype.lower()
        if data.lstrip().startswith(b"#EXTM3U"):
            text = data.decode("utf-8-sig", "replace")
            if not any(x in text for x in ("#EXT-X-STREAM-INF", "#EXT-X-TARGETDURATION", "#EXTINF")):
                return False,"Not a media playlist"
            return True,"HLS manifest"
        if b"ftyp" in data[:32] and ("video/" in ctype or "octet-stream" in ctype or ".mp4" in final_url):
            return True,"MP4"
        if ("video/mp2t" in ctype or "video/mpeg" in ctype) and data:
            return True,"MPEG-TS"
        return False,"No recognized video/HLS response: " + ctype[:45]
    except Exception as exc:
        return False,(type(exc).__name__ + ": " + str(exc))[:120]


def main():
    old = OUTPUT.read_text(encoding="utf-8-sig") if OUTPUT.exists() else "#EXTM3U\n"
    preserved = {}
    for meta, opts, url in items(old):
        if 'group-title="18+' in meta or 'group-title="18+"' in meta:
            preserved[url] = (meta, opts)
    fresh = {}
    source_stats = {}
    for label, url, required_group in SOURCES:
        try:
            raw = source_contents(url)
        except Exception as exc:
            source_stats[label] = {"error":type(exc).__name__}
            continue
        selected = 0
        for meta, options, stream in items(raw):
            group = (re.search(r'group-title="([^"]+)"',meta) or [None,""])[1]
            name = meta.partition(",")[2]
            if required_group is not None and group != required_group:
                continue
            if label == "AtsushiVOD" and not stream.lower().split("?")[0].endswith(".mp4"):
                continue
            if PROHIBITED.search(name) or PROHIBITED.search(group):
                continue
            # Only direct URLs, not embedded GitHub playlists or leaked media.
            if "raw.githubusercontent.com" in stream:
                continue
            if stream in preserved or stream in fresh:
                continue
            category = "18+ · Видео" if label == "AtsushiVOD" else "18+ · Эфир"
            header = re.sub(r'group-title="[^"]+"', 'group-title="'+category+'"', meta)
            if 'group-title="' not in header:
                prefix, sep, title = header.partition(",")
                header = prefix + ' group-title="'+category+'",' + title if sep else header
            fresh[stream] = (header, options, label)
            selected += 1
        source_stats[label] = {"candidates":selected}
    outcomes = {}
    with ThreadPoolExecutor(max_workers=12) as executor:
        jobs = {executor.submit(probe, url):url for url in fresh}
        for job in as_completed(jobs):
            url=jobs[job]
            try:
                outcomes[url]=job.result()
            except Exception as exc:
                outcomes[url]=(False,type(exc).__name__)
    added = 0
    result = ['#EXTM3U']
    for url, (meta, opts) in preserved.items():
        result.extend([meta,*opts,url])
    for url, (meta, opts, label) in fresh.items():
        if outcomes[url][0]:
            result.extend([meta,*opts,url])
            added += 1
    OUTPUT.write_text("\n".join(result)+"\n", encoding="utf-8")
    REPORT.write_text(json.dumps({
        "checked_at_utc":datetime.now(timezone.utc).isoformat(),
        "previous_18plus":len(preserved),
        "candidates":len(fresh),
        "added":added,
        "excluded_unavailable":len(fresh)-added,
        "total_18plus":len(preserved)+added,
        "source_stats":source_stats,
        "checks": [{"name":info[0].partition(",")[2], "source":info[2],
                    "ok":outcomes[u][0], "reason":outcomes[u][1]}
                   for u,info in fresh.items()]
    },ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"18+ kept={len(preserved)} new={added}/{len(fresh)} total={len(preserved)+added}")


if __name__=="__main__":
    main()
