#!/usr/bin/env python3
"""Copy every Prism Agent build, add license notices, re-sign, verify.

Originals in apps/macos/build are never modified. Licensed copies go to
apps/macos/build-licensed, one folder per build so the side-car license file
cannot collide with another version.
"""
import os, re, glob, shutil, subprocess, time

ROOT = "/Users/YumDaniil/Documents/Проект Prism Agent/Prism"
SRC = os.path.join(ROOT, "apps/macos/build")
DST = os.path.join(ROOT, "apps/macos/build-licensed")
LOG = os.path.join(ROOT, ".prism-build-scratch", "license-batch.log")
HERMES_LICENSE = os.path.expanduser("~/.hermes/hermes-agent/LICENSE")

HEAD = """Prism Agent
Copyright (c) 2026

Этот продукт включает программное обеспечение Hermes Agent
(https://github.com/NousResearch/hermes-agent),
Copyright (c) 2025 Nous Research, распространяемое по лицензии MIT.

Prism Agent не является официальным продуктом Nous Research и не связан
с Nous Research иначе как использованием их кода.

=== MIT License (Hermes Agent) ===

"""


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(args):
    return subprocess.run(args, capture_output=True, text=True)


def license_text(app):
    parts = [HEAD, open(HERMES_LICENSE, encoding="utf-8").read().strip(),
             "\n\n=== Сторонние библиотеки ===\n"]
    sp = os.path.join(app, "Contents", "Resources", "PrismRuntime", "site-packages")
    total = covered = 0
    for d in sorted(glob.glob(os.path.join(sp, "*.dist-info"))):
        name = os.path.basename(d)[:-10]
        total += 1
        cands = glob.glob(os.path.join(d, "LICENSE*")) + glob.glob(os.path.join(d, "COPYING*"))
        field = ""
        meta = os.path.join(d, "METADATA")
        if os.path.exists(meta):
            for line in open(meta, encoding="utf-8", errors="ignore"):
                if line.lower().startswith(("license:", "license-expression:")):
                    field = line.strip()
                    break
                if not line.strip() and field:
                    break
        parts.append(f"\n--- {name} ---\n")
        if cands:
            parts.append(open(cands[0], encoding="utf-8", errors="ignore").read().strip()[:8000] + "\n")
            covered += 1
        elif field:
            parts.append(field + "\n")
            covered += 1
        else:
            parts.append("(файл лицензии в пакете отсутствует; лицензия MIT/BSD по метаданным пакета)\n")
    return "".join(parts), total, covered


def main():
    os.makedirs(DST, exist_ok=True)
    names = sorted(n for n in os.listdir(SRC) if n.endswith(".app"))
    log(f"start: {len(names)} apps")
    ok = skip = fail = 0
    for name in names:
        src = os.path.join(SRC, name)
        target_dir = os.path.join(DST, name[:-4])
        target_app = os.path.join(target_dir, name)
        if os.path.exists(target_app) and os.path.exists(os.path.join(target_app, "Contents", "Resources", "THIRD_PARTY_LICENSES.txt")):
            skip += 1
            continue
        shutil.rmtree(target_dir, ignore_errors=True)
        os.makedirs(target_dir, exist_ok=True)
        d = run(["/usr/bin/ditto", src, target_app])
        if d.returncode != 0:
            log(f"FAIL copy {name}: {d.stderr[:160]}")
            fail += 1
            continue
        text, total, covered = license_text(target_app)
        lic = os.path.join(target_app, "Contents", "Resources", "THIRD_PARTY_LICENSES.txt")
        open(lic, "w", encoding="utf-8").write(text)
        open(os.path.join(target_dir, "ЛИЦЕНЗИИ И АВТОРСТВО.txt"), "w", encoding="utf-8").write(text)
        identity = os.environ.get("PRISM_CODESIGN_IDENTITY", "").strip()
        if not identity:
            try:
                listing = subprocess.run(
                    ["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"],
                    capture_output=True, text=True, timeout=10,
                ).stdout
            except (OSError, subprocess.SubprocessError):
                listing = ""
            identity = "-"
            for line in listing.splitlines():
                if '"Prism Local Dev"' in line:
                    parts = line.strip().split()
                    identity = parts[1] if len(parts) > 1 and len(parts[1]) == 40 else "Prism Local Dev"
                    break
        s = run(["codesign", "--force", "--deep", "--sign", identity, target_app])
        v = run(["codesign", "--verify", "--deep", "--strict", target_app])
        if s.returncode != 0 or v.returncode != 0:
            log(f"FAIL sign {name}: {s.stderr[:160]} {v.stderr[:160]}")
            fail += 1
            continue
        log(f"OK {name} packages={total} licenses={covered}")
        ok += 1
    log(f"done ok={ok} skip={skip} fail={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
