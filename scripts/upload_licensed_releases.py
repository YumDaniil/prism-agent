#!/usr/bin/env python3
"""Upload licensed Prism Agent builds to GitHub Releases for one or both repos."""
import json, os, re, subprocess, sys, time

ROOT = "/Users/YumDaniil/Documents/Проект Prism Agent/Prism"
STAGE = os.path.join(ROOT, "apps/macos/build-licensed")
LOG = os.path.join(ROOT, ".prism-build-scratch", "release-upload-licensed.log")

def sh(args):
    return subprocess.run(args, capture_output=True, text=True)

def token():
    out = sh(["bash", "-lc", "printf 'protocol=https\\nhost=github.com\\n\\n' | git credential fill"]).stdout
    m = re.search(r"^password=(.+)$", out, re.M)
    return m.group(1).strip() if m else ""

def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")

def api(tok, method, url, data=None, binary=None, ctype="application/json"):
    cmd = ["curl", "-s", "-X", method, "-H", f"Authorization: Bearer {tok}",
           "-H", "Accept: application/vnd.github+json", "-H", f"Content-Type: {ctype}"]
    if binary:
        cmd += ["--data-binary", f"@{binary}"]
    elif data is not None:
        cmd += ["-d", json.dumps(data)]
    cmd.append(url)
    r = sh(cmd)
    try:
        return json.loads(r.stdout) if r.stdout.strip() else {}
    except Exception:
        return {"raw": r.stdout[:200]}

def builds():
    best = {}
    for name in os.listdir(STAGE):
        d = os.path.join(STAGE, name)
        if not os.path.isdir(d):
            continue
        apps = [a for a in os.listdir(d) if a.endswith(".app")]
        if not apps:
            continue
        app = apps[0]
        mb = re.search(r"build (\d+)", app)
        if not mb:
            continue
        b = int(mb.group(1))
        mv = re.search(r"(0\.\d+(?:\.\d+)*)", app)
        version = mv.group(1) if mv else f"build-{b}"
        score = (0 if mv else 1, len(app))
        if b not in best or score < best[b][0]:
            best[b] = (score, version, os.path.join(d, app))
    return [(b, v, p) for b, (_, v, p) in sorted(best.items())]

def body_for(repo, version, build):
    common = f"""Prism Agent — {version} (build {build})

Бета-версия. Только macOS (Apple Silicon, macOS 14+).

### Установка
1. Скачайте архив.
2. Распакуйте и перетащите приложение в «Программы».
3. Первый запуск — правая кнопка → «Открыть».
4. Вставьте ключ провайдера в настройках.
"""
    if repo.endswith("prism-agent-macos"):
        common += "\n### Отличие от предыдущих бета-версий\nТолько в наличии файла лицензий Nous Research внутри приложения и рядом с ним.\n"
    common += """
### Лицензии и авторство
Включает код Hermes Agent (https://github.com/NousResearch/hermes-agent),
Copyright (c) 2025 Nous Research, по лицензии MIT.
Не является официальным продуктом Nous Research.
Полный текст — в файле «ЛИЦЕНЗИИ И АВТОРСТВО.txt».

### Обратная связь
daniilprojects@yandex.ru. Письма использую только для ответа, третьим лицам
не передаю и удаляю после решения вопроса.
"""
    return common

def delete_all(tok, repo):
    removed = 0
    while True:
        rels = api(tok, "GET", f"https://api.github.com/repos/{repo}/releases?per_page=100")
        if not isinstance(rels, list) or not rels:
            break
        for r in rels:
            api(tok, "DELETE", f"https://api.github.com/repos/{repo}/releases/{r['id']}")
            removed += 1
        if len(rels) < 100:
            break
    log(f"{repo}: removed {removed} existing releases")

def upload(repo, tok, clear):
    if clear:
        delete_all(tok, repo)
    items = builds()
    log(f"{repo}: start {len(items)} builds")
    for b, version, app in items:
        tag = f"build-{b}"
        exist = api(tok, "GET", f"https://api.github.com/repos/{repo}/releases/tags/{tag}")
        if exist.get("id"):
            log(f"{repo} skip {b}")
            continue
        tmp = f"/tmp/lic-{b}.zip"
        if os.path.exists(tmp):
            os.remove(tmp)
        sh(["/usr/bin/ditto", "-c", "-k", "--keepParent", app, tmp])
        if not os.path.exists(tmp) or os.path.getsize(tmp) < 10_000_000:
            log(f"{repo} FAIL zip {b}")
            continue
        rel = api(tok, "POST", f"https://api.github.com/repos/{repo}/releases", {
            "tag_name": tag, "target_commitish": "main",
            "name": f"{version} (build {b})",
            "body": body_for(repo, version, b),
        })
        rid = rel.get("id")
        if not rid:
            log(f"{repo} FAIL release {b}: {rel.get('message')}")
            os.remove(tmp); continue
        up = api(tok, "POST",
                 f"https://uploads.github.com/repos/{repo}/releases/{rid}/assets?name=Prism-Agent-{version}-build{b}-macos.zip",
                 binary=tmp, ctype="application/zip")
        log(f"{repo} {'OK' if up.get('state')=='uploaded' else 'FAIL'} {b} {version} {up.get('size')}")
        os.remove(tmp)
    log(f"{repo}: done")

def main():
    tok = token()
    if not tok:
        log("ERROR no token"); return 1
    repos = sys.argv[1:] or ["YumDaniil/prism-agent-macos", "YumDaniil/prism-agent"]
    for repo in repos:
        upload(repo, tok, clear=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
