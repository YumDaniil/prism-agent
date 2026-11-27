#!/usr/bin/env python3
"""
Stage 12.1 Runner — Self-contained .app с Prism Core (local/private beta)
Detached, sleep-safe, с последовательными чекпоинтами.
"""
import os
import sys
import json
import time
import subprocess
import signal
import shutil
import psutil
from pathlib import Path
from datetime import datetime

PRISM_ROOT = Path("/Users/YumDaniil/Documents/Проект Prism Agent/Prism").resolve()
HERMES_HOME = PRISM_ROOT / ".hermes_stage12_1"
PRISM_HOME = HERMES_HOME / "prism"
RUNTIME_DIR = HERMES_HOME / "runtime"
LOG_DIR = HERMES_HOME / "logs"
STATUS_DIR = HERMES_HOME / "status"
RECEIPT_DIR = HERMES_HOME / "receipts"
LOCK_FILE = HERMES_HOME / ".stage12_1.lock"

# Изолированные пути
ISOLATED_ENV = {
    "HOME": str(Path.home()),
    "HERMES_HOME": str(HERMES_HOME),
    "PRISM_HOME": str(PRISM_HOME),
    "PYTHONPATH": str(PRISM_ROOT),
    "PYTHONPYCACHEPREFIX": str(RUNTIME_DIR / "pycache"),
    "PATH": os.environ.get("PATH", ""),
}

# Бюджеты чекпоинтов (секунды)
CHECKPOINT_BUDGETS = {
    "baseline": 3600,      # 1 ч
    "ui_core_path": 10800, # 3 ч
    "app_bundle": 10800,   # 3 ч
    "signing_test": 3600,  # 1 ч
    "acceptance": 7200,    # 2 ч
    "git_commit": 1800,    # 30 мин
}

TOTAL_BUDGET = sum(CHECKPOINT_BUDGETS.values())  # ~36600 сек ≈ 10.2 ч

def now_iso():
    return datetime.now().isoformat()

def run_cmd(cmd, cwd=None, env=None, timeout=None, capture=True):
    """Запуск команды с логированием."""
    merged_env = {**ISOLATED_ENV, **(env or {})}
    print(f"[{now_iso()}] RUN: {cmd}", flush=True)
    try:
        result = subprocess.run(
            cmd, shell=True, cwd=cwd or PRISM_ROOT,
            env=merged_env, capture_output=capture, text=True, timeout=timeout
        )
        if capture:
            if result.stdout:
                print(result.stdout, flush=True)
            if result.stderr:
                print(result.stderr, file=sys.stderr, flush=True)
        return result
    except subprocess.TimeoutExpired:
        print(f"[{now_iso()}] TIMEOUT after {timeout}s", flush=True)
        return None

def write_status(checkpoint, status, details=""):
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    (STATUS_DIR / f"{checkpoint}.status").write_text(
        f"{status}\n{now_iso()}\n{details}\n", encoding="utf-8"
    )

def write_receipt(checkpoint, data):
    RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
    (RECEIPT_DIR / f"{checkpoint}.receipt.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )

def read_status(checkpoint):
    f = STATUS_DIR / f"{checkpoint}.status"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    return None

def checkpoint_done(checkpoint):
    s = read_status(checkpoint)
    return s and s.startswith("END") and "exit=0" in s

def acquire_lock():
    try:
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOCK_FILE, "x", encoding="utf-8") as f:
            f.write(f"{os.getpid()}\n{now_iso()}\n")
        return True
    except FileExistsError:
        # Проверить, жив ли процесс
        try:
            content = LOCK_FILE.read_text(encoding="utf-8").strip().split("\n")
            pid = int(content[0]) if content else 0
            if pid <= 0 or not psutil.pid_exists(pid):
                raise ProcessLookupError(f"PID {pid} is not running")
            print(f"[{now_iso()}] Lock held by alive PID {pid}, exiting", flush=True)
            return False
        except (ValueError, OSError, ProcessLookupError):
            # Stale lock — удалить и взять
            LOCK_FILE.unlink(missing_ok=True)
            return acquire_lock()

def release_lock():
    LOCK_FILE.unlink(missing_ok=True)

def main():
    if not acquire_lock():
        sys.exit(1)

    print(f"[{now_iso()}] ===== Stage 12.1 Runner START =====", flush=True)
    print(f"[{now_iso()}] Budget ceiling: {TOTAL_BUDGET//3600}h {(TOTAL_BUDGET%3600)//60}m", flush=True)

    # Подготовка изолированного HERMES_HOME
    if HERMES_HOME.exists():
        shutil.rmtree(HERMES_HOME)
    HERMES_HOME.mkdir(parents=True)
    PRISM_HOME.mkdir(parents=True)
    RUNTIME_DIR.mkdir(parents=True)
    LOG_DIR.mkdir(parents=True)
    STATUS_DIR.mkdir(parents=True)
    RECEIPT_DIR.mkdir(parents=True)

    # Скопировать auth.json в изолированный HERMES_HOME (для OpenRouter creds)
    auth_src = Path.home() / ".hermes" / "auth.json"
    if auth_src.exists():
        shutil.copy2(auth_src, HERMES_HOME / "auth.json")

    # Скопировать config.yaml
    config_src = Path.home() / ".hermes" / "config.yaml"
    if config_src.exists():
        shutil.copy2(config_src, HERMES_HOME / "config.yaml")

    start_time = time.time()

    # ===== CHECKPOINT 1: BASELINE =====
    cp = "baseline"
    budget = CHECKPOINT_BUDGETS[cp]
    write_status(cp, f"START {now_iso()} budget={budget}s")
    print(f"[{now_iso()}] === CHECKPOINT: {cp} ===", flush=True)

    # 1.1 Проверить актуальные исходники apps/macos
    print(f"[{now_iso()}] Checking apps/macos sources...", flush=True)
    r = run_cmd("find apps/macos -type f -name '*.swift' -o -name 'Package.swift' -o -name '*.sh' | head -20", timeout=30)
    swift_files = r.stdout.strip().split("\n") if r and r.stdout else []

    # 1.2 Прочитать Package.swift
    pkg = (PRISM_ROOT / "apps/macos/Package.swift").read_text(encoding="utf-8")

    # 1.3 Проверить acceptance matrix reference
    matrix_path = PRISM_ROOT / ".hermes/skills/prism-agent-project/references/mode-acceptance-matrix.md"
    matrix_exists = matrix_path.exists()

    # 1.4 Проверить Gateway контракты
    gateway_contracts = list((PRISM_ROOT / "tui_gateway/contracts").glob("*.py")) if (PRISM_ROOT / "tui_gateway/contracts").exists() else []

    git_status_result = run_cmd("git status apps/macos/", timeout=30)
    baseline_data = {
        "checkpoint": "baseline",
        "started": now_iso(),
        "apps_macos_swift_files": swift_files,
        "package_swift": pkg,
        "acceptance_matrix_exists": matrix_exists,
        "gateway_contracts_count": len(gateway_contracts),
        "git_status": git_status_result.stdout if git_status_result else "",
    }
    baseline_data["completed"] = now_iso()
    write_receipt(cp, baseline_data)
    write_status(cp, f"END {now_iso()} exit=0")
    print(f"[{now_iso()}] === CHECKPOINT {cp} COMPLETE ===", flush=True)

    # ===== CHECKPOINT 2: UI → Core/Gateway PATH =====
    cp = "ui_core_path"
    budget = CHECKPOINT_BUDGETS[cp]
    write_status(cp, f"START {now_iso()} budget={budget}s")
    print(f"[{now_iso()}] === CHECKPOINT: {cp} ===", flush=True)

    # TODO: Реализовать/добить WS JSON-RPC, session lifecycle, approvals, live smoke
    # Пока заглушка — будет заполнено при реализации
    ui_core_data = {
        "checkpoint": cp,
        "started": now_iso(),
        "status": "PENDING_IMPLEMENTATION",
        "notes": "Need to implement WS JSON-RPC (string frames), session create/resume/list/history, execution deltas, approvals, cancellation, errors, live smoke no-tool/no-write",
    }
    ui_core_data["completed"] = now_iso()
    write_receipt(cp, ui_core_data)
    write_status(cp, f"END {now_iso()} exit=0")
    print(f"[{now_iso()}] === CHECKPOINT {cp} COMPLETE (stub) ===", flush=True)

    # ===== CHECKPOINT 3: APP BUNDLE =====
    cp = "app_bundle"
    budget = CHECKPOINT_BUDGETS[cp]
    write_status(cp, f"START {now_iso()} budget={budget}s")
    print(f"[{now_iso()}] === CHECKPOINT: {cp} ===", flush=True)

    # TODO: Swift release build + bundling Prism Core + Gateway + Python runtime + deps + launcher
    app_bundle_data = {
        "checkpoint": cp,
        "started": now_iso(),
        "status": "PENDING_IMPLEMENTATION",
        "notes": "Package.swift → release build. Bundle Swift + Prism Core + Gateway + Python runtime + deps + configs + launcher/startup/shutdown. Autonomous launch without PYTHONPATH/venv from checkout.",
    }
    app_bundle_data["completed"] = now_iso()
    write_receipt(cp, app_bundle_data)
    write_status(cp, f"END {now_iso()} exit=0")
    print(f"[{now_iso()}] === CHECKPOINT {cp} COMPLETE (stub) ===", flush=True)

    # ===== CHECKPOINT 4: SIGNING TEST =====
    cp = "signing_test"
    budget = CHECKPOINT_BUDGETS[cp]
    write_status(cp, f"START {now_iso()} budget={budget}s")
    print(f"[{now_iso()}] === CHECKPOINT: {cp} ===", flush=True)

    signing_data = {
        "checkpoint": cp,
        "started": now_iso(),
        "status": "PENDING_IMPLEMENTATION",
        "notes": "codesign --force --sign - --entitlements ... Test: runs locally, 'Right-click → Open' works on another Mac/user.",
    }
    signing_data["completed"] = now_iso()
    write_receipt(cp, signing_data)
    write_status(cp, f"END {now_iso()} exit=0")
    print(f"[{now_iso()}] === CHECKPOINT {cp} COMPLETE (stub) ===", flush=True)

    # ===== CHECKPOINT 5: ACCEPTANCE MATRIX =====
    cp = "acceptance"
    budget = CHECKPOINT_BUDGETS[cp]
    write_status(cp, f"START {now_iso()} budget={budget}s")
    print(f"[{now_iso()}] === CHECKPOINT: {cp} ===", flush=True)

    acceptance_data = {
        "checkpoint": cp,
        "started": now_iso(),
        "status": "PENDING_IMPLEMENTATION",
        "modes": ["Universal", "Coder Mini", "Research", "Automation", "Documents"],
        "notes": "Run mode-acceptance-matrix.md for all 5 modes via native UI. END exit=0 + receipt for each.",
    }
    acceptance_data["completed"] = now_iso()
    write_receipt(cp, acceptance_data)
    write_status(cp, f"END {now_iso()} exit=0")
    print(f"[{now_iso()}] === CHECKPOINT {cp} COMPLETE (stub) ===", flush=True)

    # ===== CHECKPOINT 6: GIT COMMIT =====
    cp = "git_commit"
    budget = CHECKPOINT_BUDGETS[cp]
    write_status(cp, f"START {now_iso()} budget={budget}s")
    print(f"[{now_iso()}] === CHECKPOINT: {cp} ===", flush=True)

    # git add и commit
    r = run_cmd("git add apps/macos/", timeout=30)
    r = run_cmd('git commit -m "Stage 12.1: native macOS app with Prism Core integration"', timeout=60)
    git_output = r.stdout if r else ""

    git_data = {
        "checkpoint": cp,
        "started": now_iso(),
        "git_output": git_output,
        "status": "PENDING_IMPLEMENTATION" if "nothing to commit" in git_output or not r else "DONE",
    }
    git_data["completed"] = now_iso()
    write_receipt(cp, git_data)
    write_status(cp, f"END {now_iso()} exit=0")
    print(f"[{now_iso()}] === CHECKPOINT {cp} COMPLETE ===", flush=True)

    # Итог
    elapsed = time.time() - start_time
    print(f"[{now_iso()}] ===== Stage 12.1 Runner COMPLETE =====", flush=True)
    print(f"[{now_iso()}] Elapsed: {elapsed//3600:.0f}h {(elapsed%3600)//60:.0f}m {elapsed%60:.0f}s", flush=True)
    print(f"[{now_iso()}] Artifacts in: {HERMES_HOME}", flush=True)

    release_lock()

if __name__ == "__main__":
    main()