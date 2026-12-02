#!/usr/bin/env python3
"""Verify HLS movie channels from a networked GitHub Actions runner.

This checks HTTP accessibility of the HLS manifest and the first variant
playlist when the URL points to a master manifest. It does not prove that
a stream is playable from every country or device.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
PLAYLIST = ROOT / "combined.m3u"
REPORT = ROOT / "availability_report.json"
USER_AGENT = "VLC/3.0.20 LibVLC/3.0.20"


def get_manifest(url: str) -> tuple[str, str]:
    request = Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.apple.mpegurl, application/x-mpegURL, */*",
    })
    with urlopen(request, timeout=10) as response:
        response_url = response.geturl()
        data = response.read(128_000)
    text = data.decode("utf-8-sig", errors="replace")
    if not text.lstrip().startswith("#EXTM3U"):
        raise ValueError("HTTP response is not an M3U8 manifest")
    if not any(tag in text for tag in (
        "#EXT-X-STREAM-INF", "#EXT-X-TARGETDURATION", "#EXTINF:",
    )):
        raise ValueError("M3U8 does not contain an HLS media playlist")
    return text, response_url


def probe(url: str) -> tuple[bool, str]:
    try:
        text, final_url = get_manifest(url)
        if "#EXT-X-STREAM-INF" in text:
            variants = [line.strip() for line in text.splitlines()
                        if line.strip() and not line.lstrip().startswith("#")]
            if not variants:
                raise ValueError("No playable variant listed")
            # Do not accept a master manifest if its first media variant
            # is broken or access-controlled.
            child, _ = get_manifest(urljoin(final_url, variants[0]))
            if "#EXT-X-STREAM-INF" in child:
                raise ValueError("Nested master manifest not verified")
        return True, "HLS manifest accessible"
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        if isinstance(exc, HTTPError):
            return False, "HTTP " + str(exc.code)
        return False, type(exc).__name__ + ": " + str(exc)[:150]


def channel_items(lines: list[str]) -> list[tuple[list[str], str, bool]]:
    result = []
    pending = []
    for line in lines[1:]:
        if line.startswith("#EXTINF:"):
            pending = [line]
        elif pending and line.startswith("#"):
            pending.append(line)
        elif pending and line.startswith(("http://", "https://")):
            meta = pending[0].lower()
            # Only verify movies/series. Leave existing 18+ and other
            # channels untouched as the viewer confirmed their availability.
            movie = any(term in meta for term in (
                "кино", "сериал", "cinema", "movie", "film", "viju",
            )) or "🎬" in pending[0] or "💎" in pending[0]
            result.append((pending + [line], line, movie))
            pending = []
    return result


def main() -> None:
    lines = PLAYLIST.read_text(encoding="utf-8-sig").splitlines()
    if not lines or not lines[0].startswith("#EXTM3U"):
        raise SystemExit("Not a valid M3U playlist")
    channels = channel_items(lines)
    to_check = {url for _, url, movie in channels if movie}
    outcomes: dict[str, tuple[bool, str]] = {}
    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = {executor.submit(probe, url): url for url in sorted(to_check)}
        for f in as_completed(futures):
            url = futures[f]
            try:
                outcomes[url] = f.result()
            except Exception as exc:
                outcomes[url] = (False, type(exc).__name__)
    reachable = sum(ok for ok, _ in outcomes.values())
    failed = len(outcomes) - reachable

    reports = []
    for entry, url, movie in channels:
        if not movie:
            continue
        name = entry[0].split(",", 1)[-1]
        ok, message = outcomes[url]
        reports.append({"channel": name, "reachable": ok, "result": message})
    REPORT.write_text(json.dumps({
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "HLS movie and series channels",
        "checked": len(outcomes),
        "reachable": reachable,
        "unreachable": failed,
        "note": "Checked from a GitHub runner; geoblocking or a failed segment may still prevent playback on Android TV.",
        "channels": reports,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if not to_check:
        print("No movie streams to test")
        return
    if reachable == 0:
        # Avoid deleting all movie channels due to a GitHub-wide networking
        # outage or due to local geoblocking of an overseas test runner.
        print("No reachable movie sources from this runner; kept last playlist. Consult report.")
        return

    filtered = [lines[0]]
    for entry, url, movie in channels:
        if not movie or outcomes[url][0]:
            filtered.extend(entry)
    PLAYLIST.write_text("\n".join(filtered) + "\n", encoding="utf-8")
    print(f"Movie HLS: {reachable}/{len(to_check)} reachable; removed {failed} inaccessible sources")
    print(f"Published {len(filtered)} playlist lines")


if __name__ == "__main__":
    main()
