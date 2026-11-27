#!/usr/bin/env python3
"""Публикация сборки Flutter-прототипа Prism Agent в GitHub Releases.

Использование:
    python3 scripts/publish_flutter_release.py --build 242 --version 0.1.10.4 \
        --title "0.1.10.4 (build 242) — окна выбора" --notes-file /tmp/notes.md \
        --asset /tmp/dist-242/Prism-Agent-0.1.10.4-flutter-macos.zip \
        --asset /tmp/flutter-dist/Prism-Agent-0.1.9.3-native-macos.zip

Токен берётся из git credential (host=github.com), в коде не хранится.
Релиз всегда помечается последним (make_latest), без флага prerelease.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import urllib.request

REPO = "YumDaniil/prism-agent"


def token() -> str:
    out = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    for line in out.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    raise SystemExit("не удалось получить токен из git credential")


def request(tok: str, method: str, url: str, data: bytes | None = None, ctype: str = "application/json"):
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {tok}")
    req.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        req.add_header("Content-Type", ctype)
    with urllib.request.urlopen(req, timeout=1800) as resp:
        body = resp.read()
    return json.loads(body) if body.strip() else {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--notes-file", required=True)
    ap.add_argument("--asset", action="append", default=[])
    args = ap.parse_args()

    tok = token()
    tag = f"build-{args.build}"
    body = pathlib.Path(args.notes_file).read_text(encoding="utf-8")

    try:
        rel = request(tok, "GET", f"https://api.github.com/repos/{REPO}/releases/tags/{tag}")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        rel = request(
            tok,
            "POST",
            f"https://api.github.com/repos/{REPO}/releases",
            json.dumps({"tag_name": tag, "target_commitish": "main", "name": args.title, "body": body}).encode(),
        )

    rid = rel["id"]
    request(
        tok,
        "PATCH",
        f"https://api.github.com/repos/{REPO}/releases/{rid}",
        json.dumps({"body": body, "name": args.title, "prerelease": False, "make_latest": "true"}).encode(),
    )

    for asset in rel.get("assets", []):
        request(tok, "DELETE", f"https://api.github.com/repos/{REPO}/releases/assets/{asset['id']}")

    for path in args.asset:
        p = pathlib.Path(path)
        up = request(
            tok,
            "POST",
            f"https://uploads.github.com/repos/{REPO}/releases/{rid}/assets?name={p.name}",
            p.read_bytes(),
            "application/zip",
        )
        print(f"{p.name}: {up.get('state')} {up.get('size')}")

    latest = request(tok, "GET", f"https://api.github.com/repos/{REPO}/releases/latest")
    print(f"latest: {latest['tag_name']} | {latest['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
