#!/usr/bin/env python3
"""Upload every Prism Agent build to GitHub Releases, oldest build first."""
import json, os, re, subprocess, sys, time

ROOT = "/Users/YumDaniil/Documents/Проект Prism Agent/Prism"
BUILD_DIR = os.path.join(ROOT, "apps/macos/build")
REPO = "YumDaniil/prism-agent-macos"
LOG = os.path.join(ROOT, ".prism-build-scratch", "release-upload.log")

def sh(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)

def token():
    out = sh(["bash", "-lc", "printf 'protocol=https\\nhost=github.com\\n\\n' | git credential fill"]).stdout
    m = re.search(r"^password=(.+)$", out, re.M)
    return m.group(1).strip() if m else ""

def api(tok, method, url, data=None, content_type="application/json", binary=None):
    cmd = ["curl", "-s", "-X", method, "-H", f"Authorization: Bearer {tok}",
           "-H", "Accept: application/vnd.github+json", "-H", f"Content-Type: {content_type}"]
    if binary:
        cmd += ["--data-binary", f"@{binary}"]
    elif data is not None:
        cmd += ["-d", json.dumps(data)]
    cmd.append(url)
    r = sh(cmd)
    try:
        return json.loads(r.stdout) if r.stdout.strip() else {}
    except Exception:
        return {"raw": r.stdout[:300]}

def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")

def builds():
    best = {}
    for name in os.listdir(BUILD_DIR):
        if not name.endswith(".app"):
            continue
        mb = re.search(r"build (\d+)", name)
        if not mb:
            continue
        b = int(mb.group(1))
        mv = re.search(r"(0\.\d+(?:\.\d+)*)", name)
        version = mv.group(1) if mv else f"build-{b}"
        score = (0 if mv else 1, len(name))
        if b not in best or score < best[b][0]:
            best[b] = (score, version, name)
    return [(b, v, n) for b, (_, v, n) in sorted(best.items())]

def main():
    tok = token()
    if not tok:
        log("ERROR no github token")
        return 1
    items = builds()
    log(f"start: {len(items)} builds (first {items[0][0]}, last {items[-1][0]})")

    # Remove the previously uploaded 0.1.4.12 release so the order is ascending.
    rel = api(tok, "GET", f"https://api.github.com/repos/{REPO}/releases/tags/v0.1.4.12")
    if rel.get("id"):
        api(tok, "DELETE", f"https://api.github.com/repos/{REPO}/releases/{rel['id']}")
        log("removed existing v0.1.4.12 release")
    sh(["bash", "-lc", f'cd "{ROOT}/.prism-upload" && git push --delete origin v0.1.4.12'], )

    for b, version, app in items:
        tag = f"build-{b}"
        existing = api(tok, "GET", f"https://api.github.com/repos/{REPO}/releases/tags/{tag}")
        if existing.get("id"):
            log(f"skip {b}: release exists")
            continue
        src = os.path.join(BUILD_DIR, app)
        tmp = f"/tmp/prism-rel-{b}.zip"
        if os.path.exists(tmp):
            os.remove(tmp)
        d = sh(["/usr/bin/ditto", "-c", "-k", "--keepParent", src, tmp])
        if not os.path.exists(tmp) or os.path.getsize(tmp) < 10_000_000:
            log(f"ERROR zip {b}: {d.stderr[:200]}")
            continue
        rel = api(tok, "POST", f"https://api.github.com/repos/{REPO}/releases", {
            "tag_name": tag,
            "target_commitish": "main",
            "name": f"{version} (build {b})",
            "body": f"Сборка {b}, версия {version}.\n\nПриложение: {app}",
        })
        rid = rel.get("id")
        if not rid:
            log(f"ERROR release {b}: {rel.get('message')}")
            os.remove(tmp)
            continue
        up = api(tok, "POST",
                 f"https://uploads.github.com/repos/{REPO}/releases/{rid}/assets?name=Prism-Agent-{version}-build{b}.zip",
                 content_type="application/zip", binary=tmp)
        state = up.get("state")
        size = up.get("size")
        log(f"{'OK' if state == 'uploaded' else 'FAIL'} {b} {version} {size}")
        os.remove(tmp)
    log("done")
    return 0

if __name__ == "__main__":
    sys.exit(main())
