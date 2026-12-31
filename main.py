#!/usr/bin/env python3
"""
UNKNOWN HOSTING V9 — Premium Python Stability Hosting Manager

WARNING:
This bot executes uploaded Python projects. Run it only inside an isolated
container or VM. It is not a security sandbox.

Recommended:
Python 3.11+
python-telegram-bot[job-queue]>=22,<23
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import shutil
import shlex
import signal
import subprocess
import secrets
import hashlib
import sqlite3
import platform
import sys
import time
import zipfile
import threading
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ═════════════════════════════════════════════════════════════════════════════
# CONFIGURATION — EDIT HERE
# ═════════════════════════════════════════════════════════════════════════════

# Revoke every token previously shared in chat and paste a NEW BotFather token.
HOST_TOKEN = os.getenv("HOST_TOKEN", "PASTE_NEW_HOST_TOKEN_HERE")

OWNER_ID = int(os.getenv("OWNER_ID", "8204336028"))
ACCESS_PASSWORD = "exz@2010"

BRAND_NAME = "UNKNOWN HOSTING"
OWNER_NAME = "UNKNOWN HOSTING"
OWNER_USERNAME = "UNKNOWN_HOSTING"


SUPPORT_LINK = "https://t.me/UNKNOWN_HOSTING"

MAX_FILE_MB = 20
MAX_ZIP_EXPANDED_MB = 100

DEFAULT_CREDITS = 2
CREDIT_PER_UPLOAD = 1
PREMIUM_BONUS_CREDITS = 100

DAILY_UPLOAD_LIMIT = 1
PREMIUM_DAILY_UPLOAD_LIMIT = 50

MAX_RUNNING_PER_USER = 2
PREMIUM_MAX_RUNNING_PER_USER = 10

LAUNCH_CHECK_SECONDS = 2.0
MAX_LOG_CHARS = 3000
MAX_RESTARTS = 3
INSTALL_TIMEOUT_SECONDS = 180
MAX_INSTALL_OUTPUT_CHARS = 3500
DEPENDENCY_TIMEOUT_SECONDS = int(os.getenv("DEPENDENCY_TIMEOUT_SECONDS", "300"))
DEFAULT_PROJECT_RAM_MB = int(os.getenv("DEFAULT_PROJECT_RAM_MB", "256"))
DEFAULT_PROJECT_CPU_PERCENT = int(os.getenv("DEFAULT_PROJECT_CPU_PERCENT", "50"))
AUTO_INSTALL_DEPENDENCIES = os.getenv("AUTO_INSTALL_DEPENDENCIES", "1") == "1"
SECURITY_SCAN_ENABLED = os.getenv("SECURITY_SCAN_ENABLED", "1") == "1"
DOCKER_MODE = os.getenv("DOCKER_MODE", "0") == "1"
ENFORCE_RESOURCE_LIMITS = os.getenv("ENFORCE_RESOURCE_LIMITS", "1") == "1"
# RLIMIT_NPROC is counted per Linux UID on many hosts, not per project. A low
# value can prevent Telegram/httpx from creating DNS/helper threads when
# several bots share the same panel account. Keep it disabled by default.
PROJECT_PROCESS_LIMIT = int(os.getenv("PROJECT_PROCESS_LIMIT", "0"))
# RLIMIT_AS limits virtual address space rather than real RSS and can break
# modern Python runtimes even when actual RAM usage is low. Opt in explicitly.
ENFORCE_ADDRESS_SPACE_LIMIT = os.getenv("ENFORCE_ADDRESS_SPACE_LIMIT", "0") == "1"
PROJECT_OPEN_FILES_LIMIT = int(os.getenv("PROJECT_OPEN_FILES_LIMIT", "512"))
DOCKER_IMAGE_PYTHON = os.getenv("DOCKER_IMAGE_PYTHON", "python:3.11-slim")
BACKUP_INTERVAL_HOURS = int(os.getenv("BACKUP_INTERVAL_HOURS", "24"))
WATCHDOG_INTERVAL_DEFAULT = max(20, int(os.getenv("WATCHDOG_INTERVAL_SECONDS", "40")))
LOG_ROTATE_MAX_MB = max(1, int(os.getenv("LOG_ROTATE_MAX_MB", "2")))
LOG_ROTATE_KEEP_MB = max(1, int(os.getenv("LOG_ROTATE_KEEP_MB", "1")))
DEFAULT_STORAGE_QUOTA_MB = max(50, int(os.getenv("DEFAULT_STORAGE_QUOTA_MB", "500")))
PANEL_REMINDER_HOURS = max(24, int(os.getenv("PANEL_REMINDER_HOURS", "72")))
CRASH_WINDOW_SECONDS = max(60, int(os.getenv("CRASH_WINDOW_SECONDS", "600")))
CRASH_LIMIT = max(2, int(os.getenv("CRASH_LIMIT", "5")))

# Python-only runtime + built-in health/keep-alive service
PYTHON_ONLY_MODE = True
HEALTH_PORT = int(os.getenv("PORT", os.getenv("HEALTH_PORT", "8080")))
KEEPALIVE_INTERVAL_DEFAULT = max(30, min(45, int(os.getenv("KEEPALIVE_INTERVAL_SECONDS", "40"))))
KEEPALIVE_URL_ENV = os.getenv("KEEPALIVE_URL", "").strip()

def _auto_public_url() -> str:
    direct = os.getenv("RENDER_EXTERNAL_URL", "").strip()
    if direct:
        return direct.rstrip("/") + "/health"
    for key in ("RAILWAY_PUBLIC_DOMAIN", "KOYEB_PUBLIC_DOMAIN"):
        domain = os.getenv(key, "").strip()
        if domain:
            if not domain.startswith(("http://", "https://")):
                domain = "https://" + domain
            return domain.rstrip("/") + "/health"
    fly = os.getenv("FLY_APP_NAME", "").strip()
    if fly:
        return f"https://{fly}.fly.dev/health"
    return ""

KEEPALIVE_URL_DEFAULT = KEEPALIVE_URL_ENV or _auto_public_url()

FORCE_JOIN_ENABLED = False
AUTO_RESTART_ENABLED = False
MAINTENANCE_MODE_DEFAULT = False

# ═════════════════════════════════════════════════════════════════════════════
# PATHS & LOGGING
# ═════════════════════════════════════════════════════════════════════════════

BASE_DIR = Path(__file__).resolve().parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
DATA_FILE = BASE_DIR / "bot_data.json"
PROJECTS_FILE = BASE_DIR / "projects.json"
V7_DATA_FILE = BASE_DIR / "v7_data.json"
V9_DB_FILE = BASE_DIR / "elevatex_v9.db"
PROJECT_BACKUPS_DIR = BASE_DIR / "project_backups"
BACKUPS_DIR = BASE_DIR / "backups"
BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
PROJECT_BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

START_TIME = time.time()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("UNKNOWN HOSTINGHostV5")

# ═════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class ScriptProcess:
    display_name: str
    entry_file: str
    folder: str
    log_path: str
    proc: subprocess.Popen[Any] | None = None
    started_at: float = field(default_factory=time.time)
    restarts: int = 0
    auto_restart: bool = AUTO_RESTART_ENABLED
    desired_running: bool = False

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def pid(self) -> str:
        return str(self.proc.pid) if self.proc else "—"

    @property
    def exit_code(self) -> str:
        if self.proc is None:
            return "Not started"
        if self.proc.poll() is None:
            return "Running"
        return str(self.proc.returncode)

    def serialize(self) -> dict[str, Any]:
        return {
            "display_name": self.display_name,
            "entry_file": self.entry_file,
            "folder": self.folder,
            "log_path": self.log_path,
            "started_at": self.started_at,
            "restarts": self.restarts,
            "auto_restart": self.auto_restart,
            "was_running": bool(self.running or self.desired_running),
        }


approved_users: set[int] = set()
premium_users: set[int] = set()
banned_users: set[int] = set()

user_stats: dict[str, dict[str, Any]] = {}
user_credits: dict[str, int] = {}
custom_daily_limits: dict[str, int] = {}
custom_running_limits: dict[str, int] = {}

maintenance_mode = MAINTENANCE_MODE_DEFAULT

# V7 premium state (kept separately for safe migration from V6)
premium_expiry: dict[str, str] = {}
user_plans: dict[str, str] = {}
redeem_codes: dict[str, dict[str, Any]] = {}
project_envs: dict[str, dict[str, str]] = {}
project_settings: dict[str, dict[str, Any]] = {}
audit_log: list[dict[str, Any]] = []
admin_roles: dict[str, str] = {}
user_storage_limits: dict[str, int] = {}
watchdog_enabled: bool = True
watchdog_interval: int = WATCHDOG_INTERVAL_DEFAULT
watchdog_last_epoch: float = 0.0
watchdog_restarts: int = 0
panel_reminder_enabled: bool = True
panel_last_confirmed_at: float = time.time()
panel_last_reminder_at: float = 0.0
brand_footer: str = "⚡ Powered by UNKNOWN HOSTING"

keepalive_enabled: bool = False
keepalive_url: str = KEEPALIVE_URL_DEFAULT
keepalive_interval: int = KEEPALIVE_INTERVAL_DEFAULT
keepalive_last_status: str = "Not run yet"
keepalive_last_at: str = "—"
keepalive_failures: int = 0
keepalive_last_epoch: float = 0.0
health_server_started: bool = False

running_scripts: dict[int, list[ScriptProcess]] = {}
pending_project_names: dict[int, ScriptProcess] = {}
user_locks: dict[int, asyncio.Lock] = {}

# ═════════════════════════════════════════════════════════════════════════════
# STORAGE
# ═════════════════════════════════════════════════════════════════════════════

def lock_for(user_id: int) -> asyncio.Lock:
    return user_locks.setdefault(user_id, asyncio.Lock())


def load_data() -> None:
    global approved_users, premium_users, banned_users
    global user_stats, user_credits
    global custom_daily_limits, custom_running_limits, maintenance_mode

    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text("utf-8"))
            approved_users = {int(x) for x in data.get("approved_users", [])}
            premium_users = {int(x) for x in data.get("premium_users", [])}
            banned_users = {int(x) for x in data.get("banned_users", [])}
            user_stats = dict(data.get("user_stats", {}))
            user_credits = {
                str(k): int(v)
                for k, v in data.get("user_credits", {}).items()
            }
            custom_daily_limits = {
                str(k): int(v)
                for k, v in data.get("custom_daily_limits", {}).items()
            }
            custom_running_limits = {
                str(k): int(v)
                for k, v in data.get("custom_running_limits", {}).items()
            }
            maintenance_mode = bool(
                data.get("maintenance_mode", MAINTENANCE_MODE_DEFAULT)
            )
        except Exception:
            logger.exception("Could not load bot data")

    if PROJECTS_FILE.exists():
        try:
            data = json.loads(PROJECTS_FILE.read_text("utf-8"))
            for uid, rows in data.items():
                items: list[ScriptProcess] = []
                for row in rows:
                    entry = Path(row["entry_file"])
                    folder = Path(row["folder"])
                    if entry.exists() and folder.exists():
                        items.append(
                            ScriptProcess(
                                display_name=row.get(
                                    "display_name", entry.name
                                ),
                                entry_file=str(entry),
                                folder=str(folder),
                                log_path=row.get(
                                    "log_path",
                                    str(folder / "runtime.log"),
                                ),
                                started_at=float(
                                    row.get("started_at", time.time())
                                ),
                                restarts=int(row.get("restarts", 0)),
                                auto_restart=bool(
                                    row.get(
                                        "auto_restart",
                                        AUTO_RESTART_ENABLED,
                                    )
                                ),
                                desired_running=bool(row.get("was_running", False)),
                            )
                        )
                running_scripts[int(uid)] = items
        except Exception:
            logger.exception("Could not load project registry")


def save_data() -> None:
    payload = {
        "approved_users": sorted(approved_users),
        "premium_users": sorted(premium_users),
        "banned_users": sorted(banned_users),
        "user_stats": user_stats,
        "user_credits": user_credits,
        "custom_daily_limits": custom_daily_limits,
        "custom_running_limits": custom_running_limits,
        "maintenance_mode": maintenance_mode,
    }

    temp = DATA_FILE.with_suffix(".tmp")
    try:
        temp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            "utf-8",
        )
        temp.replace(DATA_FILE)
        if V9_DB_FILE.exists(): sync_v9_database()
    except Exception:
        logger.exception("Could not save bot data")
        temp.unlink(missing_ok=True)


def save_projects() -> None:
    payload = {
        str(uid): [item.serialize() for item in items]
        for uid, items in running_scripts.items()
    }

    temp = PROJECTS_FILE.with_suffix(".tmp")
    try:
        temp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            "utf-8",
        )
        temp.replace(PROJECTS_FILE)
        if V9_DB_FILE.exists(): sync_v9_database()
    except Exception:
        logger.exception("Could not save project registry")
        temp.unlink(missing_ok=True)


def load_v7_data() -> None:
    global premium_expiry, user_plans, redeem_codes, project_envs
    global project_settings, audit_log, admin_roles
    global keepalive_enabled, keepalive_url, keepalive_interval
    global user_storage_limits, watchdog_enabled, watchdog_interval
    global panel_reminder_enabled, panel_last_confirmed_at, panel_last_reminder_at, brand_footer
    if not V7_DATA_FILE.exists():
        return
    try:
        data = json.loads(V7_DATA_FILE.read_text("utf-8"))
        premium_expiry = dict(data.get("premium_expiry", {}))
        user_plans = dict(data.get("user_plans", {}))
        redeem_codes = dict(data.get("redeem_codes", {}))
        project_envs = {str(k): dict(v) for k, v in data.get("project_envs", {}).items()}
        project_settings = {str(k): dict(v) for k, v in data.get("project_settings", {}).items()}
        audit_log = list(data.get("audit_log", []))[-2000:]
        admin_roles = dict(data.get("admin_roles", {}))
        user_storage_limits = {str(k): int(v) for k, v in data.get("user_storage_limits", {}).items()}
        wd = data.get("watchdog", {})
        watchdog_enabled = bool(wd.get("enabled", True))
        watchdog_interval = max(20, int(wd.get("interval", WATCHDOG_INTERVAL_DEFAULT)))
        pr = data.get("panel_reminder", {})
        panel_reminder_enabled = bool(pr.get("enabled", True))
        panel_last_confirmed_at = float(pr.get("last_confirmed_at", time.time()))
        panel_last_reminder_at = float(pr.get("last_reminder_at", 0.0))
        brand_footer = str(data.get("brand_footer", brand_footer))
        ka = data.get("keepalive", {})
        keepalive_enabled = bool(ka.get("enabled", False))
        keepalive_url = str(ka.get("url", KEEPALIVE_URL_DEFAULT) or KEEPALIVE_URL_DEFAULT)
        keepalive_interval = max(30, min(45, int(ka.get("interval", KEEPALIVE_INTERVAL_DEFAULT))))
    except Exception:
        logger.exception("Could not load V7 data")


def save_v7_data() -> None:
    payload = {
        "premium_expiry": premium_expiry,
        "user_plans": user_plans,
        "redeem_codes": redeem_codes,
        "project_envs": project_envs,
        "project_settings": project_settings,
        "audit_log": audit_log[-2000:],
        "admin_roles": admin_roles,
        "user_storage_limits": user_storage_limits,
        "watchdog": {"enabled": watchdog_enabled, "interval": watchdog_interval},
        "panel_reminder": {
            "enabled": panel_reminder_enabled,
            "last_confirmed_at": panel_last_confirmed_at,
            "last_reminder_at": panel_last_reminder_at,
        },
        "brand_footer": brand_footer,
        "keepalive": {
            "enabled": keepalive_enabled,
            "url": keepalive_url,
            "interval": keepalive_interval,
        },
    }
    temp = V7_DATA_FILE.with_suffix(".tmp")
    try:
        temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")
        temp.replace(V7_DATA_FILE)
        if V9_DB_FILE.exists(): sync_v9_database()
    except Exception:
        logger.exception("Could not save V7 data")
        temp.unlink(missing_ok=True)



def init_v9_database() -> None:
    """Create a durable SQLite mirror while retaining JSON backward compatibility."""
    try:
        with sqlite3.connect(V9_DB_FILE) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS snapshots (name TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, actor INTEGER, action TEXT, target TEXT, detail TEXT)")
            db.commit()
    except Exception:
        logger.exception("Could not initialize V9 SQLite database")


def sync_v9_database() -> None:
    try:
        snapshots = {
            "users": {
                "approved_users": sorted(approved_users), "premium_users": sorted(premium_users),
                "banned_users": sorted(banned_users), "user_stats": user_stats,
                "user_credits": user_credits, "custom_daily_limits": custom_daily_limits,
                "custom_running_limits": custom_running_limits, "maintenance_mode": maintenance_mode,
            },
            "projects": {str(uid): [x.serialize() for x in rows] for uid, rows in running_scripts.items()},
            "premium": {
                "premium_expiry": premium_expiry, "user_plans": user_plans,
                "redeem_codes": redeem_codes, "project_envs": project_envs,
                "project_settings": project_settings, "admin_roles": admin_roles,
                "user_storage_limits": user_storage_limits,
            },
        }
        now = datetime.now().isoformat(timespec="seconds")
        with sqlite3.connect(V9_DB_FILE) as db:
            for name, payload in snapshots.items():
                db.execute(
                    "INSERT INTO snapshots(name,payload,updated_at) VALUES(?,?,?) "
                    "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at",
                    (name, json.dumps(payload, ensure_ascii=False), now),
                )
            db.commit()
    except Exception:
        logger.exception("Could not sync V9 SQLite database")


def db_event(actor: int, action: str, target: str = "", detail: str = "") -> None:
    try:
        with sqlite3.connect(V9_DB_FILE) as db:
            db.execute(
                "INSERT INTO events(created_at,actor,action,target,detail) VALUES(?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), actor, action, target, detail[:1000]),
            )
            db.commit()
    except Exception:
        logger.exception("Could not write V9 database event")


def user_storage_mb(user_id: int) -> float:
    total = 0
    for item in scripts_for(user_id):
        folder = Path(item.folder)
        if not folder.exists():
            continue
        try:
            for f in folder.rglob("*"):
                if f.is_file() and ".venv" not in f.parts:
                    total += f.stat().st_size
        except OSError:
            pass
    return total / (1024 * 1024)


def storage_limit_mb(user_id: int) -> int:
    if is_owner(user_id):
        return 999999
    return int(user_storage_limits.get(str(user_id), DEFAULT_STORAGE_QUOTA_MB))


def project_setting(item: ScriptProcess) -> dict[str, Any]:
    return project_settings.setdefault(project_key(item), {})


def clean_project_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_. -]+", "_", value).strip()[:80] or "project"


def diagnose_log_text(text: str) -> list[str]:
    checks = [
        ("ModuleNotFoundError", "Missing Python package — repair/reinstall requirements."),
        ("SyntaxError", "Python syntax error — inspect the referenced file/line."),
        ("event loop is already running", "Async startup conflict — avoid nesting run_polling() inside asyncio.run()."),
        ("can't start new thread", "Host thread/process resource pressure detected."),
        ("InvalidToken", "Telegram host token is invalid or revoked."),
        ("Unauthorized", "Authentication/token permission error detected."),
        ("Conflict", "Another instance may already be polling with the same Telegram token."),
        ("PermissionError", "Project tried to access a path/resource without permission."),
        ("No space left on device", "Server disk is full or quota is exhausted."),
        ("MemoryError", "Project ran out of available Python memory."),
    ]
    found = [msg for key, msg in checks if key.casefold() in text.casefold()]
    return found or ["No known signature detected. Review the latest runtime log manually."]


def audit(actor: int, action: str, target: str = "", detail: str = "") -> None:
    audit_log.append({
        "time": datetime.now().isoformat(timespec="seconds"),
        "actor": actor,
        "action": action,
        "target": target,
        "detail": detail[:500],
    })
    save_v7_data()
    db_event(actor, action, target, detail)


def project_key(item_or_folder: Any) -> str:
    folder = item_or_folder.folder if hasattr(item_or_folder, "folder") else str(item_or_folder)
    return hashlib.sha256(str(Path(folder).resolve()).encode()).hexdigest()[:24]


def expiry_active(user_id: int) -> bool:
    raw = premium_expiry.get(str(user_id), "")
    if not raw or raw == "lifetime":
        return bool(raw == "lifetime" or user_id in premium_users)
    try:
        return datetime.fromisoformat(raw) > datetime.now()
    except ValueError:
        return False


def expire_plans() -> None:
    changed = False
    for uid, raw in list(premium_expiry.items()):
        if raw in ("", "lifetime"):
            continue
        try:
            if datetime.fromisoformat(raw) <= datetime.now():
                premium_users.discard(int(uid))
                user_plans[uid] = "free"
                premium_expiry.pop(uid, None)
                changed = True
        except (ValueError, TypeError):
            premium_expiry.pop(uid, None)
            changed = True
    if changed:
        save_data(); save_v7_data()


def parse_duration(value: str) -> timedelta | None:
    m = re.fullmatch(r"(\d+)([mhd])", value.strip().lower())
    if not m:
        return None
    amount, unit = int(m.group(1)), m.group(2)
    return {"m": timedelta(minutes=amount), "h": timedelta(hours=amount), "d": timedelta(days=amount)}[unit]


def plan_limits(user_id: int) -> tuple[int, int, int]:
    plan = user_plans.get(str(user_id), "premium" if user_id in premium_users else "free")
    table = {
        "free": (DAILY_UPLOAD_LIMIT, MAX_RUNNING_PER_USER, 128),
        "basic": (5, 3, 256),
        "premium": (25, 10, 512),
        "business": (100, 30, 1024),
        "lifetime": (100, 30, 1024),
    }
    return table.get(plan, table["free"])


def scan_project(folder: Path) -> tuple[str, list[str]]:
    findings: list[str] = []
    patterns = {
        "Shell execution": r"(?:os\.system|subprocess\.(?:Popen|run|call))",
        "Dynamic code execution": r"(?:\beval\s*\(|\bexec\s*\(|Function\s*\()",
        "Environment access": r"(?:os\.environ|os\.getenv)",
        "Encoded payload": r"(?:base64\.(?:b64decode|decodebytes))",
        "Reverse-shell indicator": r"(?:/bin/sh|/bin/bash|nc\s+-e|socket\.socket)",
        "Destructive filesystem operation": r"(?:shutil\.rmtree|rm\s+-rf|os\.remove)",
        "Crypto-mining indicator": r"(?:xmrig|stratum\+tcp|monero)",
    }
    for file in list(folder.rglob("*.py")):
        if file.stat().st_size > 2_000_000:
            continue
        try:
            text = file.read_text("utf-8", errors="ignore")
        except OSError:
            continue
        for label, pattern in patterns.items():
            if re.search(pattern, text, re.I):
                findings.append(f"{label}: {file.relative_to(folder)}")
    findings = sorted(set(findings))
    high = any("Reverse" in x or "mining" in x or "Destructive" in x for x in findings)
    risk = "HIGH" if high else ("MEDIUM" if findings else "LOW")
    return risk, findings[:20]



def prepare_compatible_requirements(req: Path, folder: Path) -> tuple[Path, list[str]]:
    """Create a runtime-compatible requirements file without modifying user files."""
    notes: list[str] = []
    try:
        lines = req.read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return req, notes

    # python-telegram-bot 20.x has a known slots/Updater initialization failure on
    # Python 3.13. Keep the user's API generation close while selecting a release
    # that officially added Python 3.13 support.
    if sys.version_info >= (3, 13):
        changed = False
        output: list[str] = []
        ptb_pattern = re.compile(r"^\s*python-telegram-bot(?:\[[^]]+\])?\s*(?:==|~=|<=|<)\s*20(?:\.[^;\s]+)?(.*)$", re.I)
        for line in lines:
            stripped = line.strip()
            match = ptb_pattern.match(stripped)
            if match and not stripped.startswith("#"):
                extras_match = re.match(r"^\s*python-telegram-bot(\[[^]]+\])?", stripped, re.I)
                extras = extras_match.group(1) if extras_match and extras_match.group(1) else ""
                marker = match.group(1) or ""
                output.append(f"python-telegram-bot{extras}>=21.4,<22{marker}")
                changed = True
            else:
                output.append(line)
        if changed:
            compatible = folder / ".elevatex-requirements.txt"
            compatible.write_text("\n".join(output) + "\n", encoding="utf-8")
            notes.append("python-telegram-bot 20.x adjusted to >=21.4,<22 for Python 3.13 compatibility")
            return compatible, notes

    return req, notes

# Common import-name → pip package name mappings (module names that differ from PyPI)
MODULE_TO_PACKAGE: dict[str, str] = {
    "cv2": "opencv-python",
    "PIL": "Pillow",
    "pillow": "Pillow",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "telegram": "python-telegram-bot",
    "Crypto": "pycryptodome",
    "Cryptodome": "pycryptodome",
    "serial": "pyserial",
    "usb": "pyusb",
    "gi": "PyGObject",
    "wx": "wxPython",
    "OpenGL": "PyOpenGL",
    "Image": "Pillow",
    "lxml": "lxml",
    "jwt": "PyJWT",
    "googleapiclient": "google-api-python-client",
    "discord": "discord.py",
    "telethon": "telethon",
    "pyrogram": "pyrogram",
    "aiohttp": "aiohttp",
    "httpx": "httpx",
    "requests": "requests",
    "numpy": "numpy",
    "pandas": "pandas",
    "matplotlib": "matplotlib",
    "seaborn": "seaborn",
    "torch": "torch",
    "tensorflow": "tensorflow",
    "transformers": "transformers",
    "openai": "openai",
    "anthropic": "anthropic",
    "langchain": "langchain",
    "flask": "flask",
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "django": "django",
    "sqlalchemy": "SQLAlchemy",
    "pymongo": "pymongo",
    "redis": "redis",
    "celery": "celery",
    "boto3": "boto3",
    "paramiko": "paramiko",
    "selenium": "selenium",
    "playwright": "playwright",
    "qrcode": "qrcode",
    "pytesseract": "pytesseract",
    "moviepy": "moviepy",
    "pydub": "pydub",
    "librosa": "librosa",
    "gtts": "gTTS",
    "edge_tts": "edge-tts",
    "yt_dlp": "yt-dlp",
    "instaloader": "instaloader",
}


def extract_missing_modules(log_text: str) -> list[str]:
    """Parse ModuleNotFoundError / ImportError for missing top-level module names."""
    patterns = [
        r"ModuleNotFoundError:\s*No module named ['\"]([^'\"]+)['\"]",
        r"ImportError:\s*No module named ['\"]([^'\"]+)['\"]",
        r"ImportError:\s*cannot import name ['\"][^'\"]+['\"] from ['\"]([^'\"]+)['\"]",
    ]
    found: list[str] = []
    seen: set[str] = set()
    for pat in patterns:
        for match in re.finditer(pat, log_text, re.I):
            raw = match.group(1).strip()
            # Only the top-level package (foo.bar -> foo)
            top = raw.split(".")[0].strip()
            if not top or top in seen:
                continue
            # Skip stdlib-looking / relative junk
            if top.startswith("_") or top in {"__main__", "builtins"}:
                continue
            seen.add(top)
            found.append(top)
    return found


def ensure_project_venv(folder: Path) -> Path:
    """Create a private .venv if missing and return the python executable path."""
    venv_dir = folder / ".venv"
    py = venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists():
        subprocess.run(
            [sys.executable, "-m", "venv", str(venv_dir)],
            check=True,
            timeout=60,
        )
    return py


def package_name_for_module(module: str) -> str:
    return MODULE_TO_PACKAGE.get(module, module)


def install_packages_in_venv(
    folder: Path,
    packages: list[str],
    log_path: Path,
    *,
    label: str = "Auto Package Install",
) -> tuple[bool, str]:
    """Install packages into the project private venv. Returns (ok, summary)."""
    if not packages:
        return True, "No packages to install"
    py = ensure_project_venv(folder)
    # Basic safety: only allow reasonable package specs
    package_pattern = re.compile(
        r"^[A-Za-z0-9@._/+:-]+(?:[<>=!~]{1,2}[A-Za-z0-9.*+_-]+)?$"
    )
    safe = [p for p in packages if package_pattern.fullmatch(p)]
    if not safe:
        return False, "No valid package names"
    if len(safe) > 20:
        safe = safe[:20]

    cmd = [
        str(py),
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        *safe,
    ]
    result = subprocess.run(
        cmd,
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=DEPENDENCY_TIMEOUT_SECONDS,
    )
    out = result.stdout.decode("utf-8", errors="replace")
    with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
        log_file.write(f"\n\n===== {label} =====\n")
        log_file.write(f"Packages: {', '.join(safe)}\n")
        log_file.write(out)
        if out and not out.endswith("\n"):
            log_file.write("\n")
    if result.returncode != 0:
        return False, f"pip install failed for: {', '.join(safe)}"
    return True, f"Installed: {', '.join(safe)}"


def try_auto_fix_from_log(folder: Path, log_path: Path) -> str:
    """If runtime log shows missing modules, install them into the project venv."""
    if not AUTO_INSTALL_DEPENDENCIES:
        return "Auto-install disabled"
    if not log_path.exists():
        return "No log yet"
    try:
        text = log_path.read_text("utf-8", errors="replace")[-12000:]
    except OSError:
        return "Could not read log"
    modules = extract_missing_modules(text)
    if not modules:
        return "No missing modules detected"
    packages = [package_name_for_module(m) for m in modules]
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for p in packages:
        key = p.lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    ok, summary = install_packages_in_venv(
        folder, unique, log_path, label="Auto-Install Missing Modules"
    )
    if ok:
        return f"Auto-fixed missing packages → {summary}"
    return f"Auto-install attempted but failed → {summary}"


def install_project_dependencies(folder: Path, entry: Path, log_path: Path) -> str:
    notes: list[str] = []
    if entry.suffix.lower() != ".py":
        return "No dependency manifest detected"
    if not AUTO_INSTALL_DEPENDENCIES:
        return "Auto dependencies OFF"

    # Always prepare a private venv so later missing-module fixes work
    try:
        ensure_project_venv(folder)
        notes.append("Private .venv ready")
    except Exception as exc:
        return f"venv creation failed: {exc}"

    req = next(iter(folder.rglob("requirements.txt")), None)
    if req:
        install_req, compatibility_notes = prepare_compatible_requirements(req, folder)
        notes.extend(compatibility_notes)
        py = ensure_project_venv(folder)
        result = subprocess.run(
            [
                str(py),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-input",
                "-r",
                str(install_req),
            ],
            cwd=folder,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=DEPENDENCY_TIMEOUT_SECONDS,
        )
        out = result.stdout.decode("utf-8", errors="replace")
        with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
            log_file.write("\n\n===== Dependency Installation =====\n")
            log_file.write(out)
            if out and not out.endswith("\n"):
                log_file.write("\n")
        if result.returncode != 0:
            raise RuntimeError("requirements.txt installation failed; check runtime.log")
        notes.append("Python dependencies installed in private .venv")
    else:
        notes.append("No requirements.txt — will auto-install missing modules on crash")
    return "; ".join(notes) or "No dependency manifest detected"


def project_resources(item: ScriptProcess) -> dict[str, str]:
    result = {"cpu": "N/A", "ram": "N/A", "disk": "0 MB"}
    try:
        total = sum(f.stat().st_size for f in Path(item.folder).rglob("*") if f.is_file())
        result["disk"] = f"{total / 1024 / 1024:.1f} MB"
    except OSError:
        pass
    if item.running and item.proc:
        try:
            import psutil  # optional
            proc = psutil.Process(item.proc.pid)
            result["cpu"] = f"{proc.cpu_percent(interval=0.1):.1f}%"
            result["ram"] = f"{proc.memory_info().rss / 1024 / 1024:.1f} MB"
        except Exception:
            pass
    return result


# ═════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═════════════════════════════════════════════════════════════════════════════

def esc(value: Any) -> str:
    return html.escape(str(value))


def premium_box(title: str, lines: list[str]) -> str:
    """Render the requested premium Telegram frame."""
    body = "\n".join(f"┃ {line}" if line else "┃" for line in lines)
    footer = globals().get("brand_footer", "")
    footer_line = f"\n┃ {esc(footer)}" if footer else ""
    return (
        f"<b>╭━━〔 {esc(title)} 〕━━┈⊷</b>\n"
        f"{body}{footer_line}\n"
        f"<b>╰━━━━━━━━━━━━━━━┈⊷</b>"
    )


def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID


def is_approved(user_id: int) -> bool:
    return is_owner(user_id) or user_id in approved_users


def is_premium(user_id: int) -> bool:
    expire_plans()
    return is_owner(user_id) or (user_id in premium_users and expiry_active(user_id))


def plan_name(user_id: int) -> str:
    if is_owner(user_id):
        return "👑 Owner"
    if is_premium(user_id):
        plan = user_plans.get(str(user_id), "premium").title()
        return f"💎 {plan}"
    if is_approved(user_id):
        return "✅ Approved"
    return "🔒 Guest"


def get_credits(user_id: int) -> int:
    return int(user_credits.get(str(user_id), DEFAULT_CREDITS))


def set_credits(user_id: int, value: int) -> None:
    user_credits[str(user_id)] = max(0, int(value))
    save_data()


def get_stat(user_id: int) -> dict[str, Any]:
    key = str(user_id)
    if key not in user_stats:
        user_stats[key] = {
            "uploads_total": 0,
            "uploads_today": 0,
            "last_upload_date": "",
            "last_active": "",
            "username": "",
            "first_name": "",
        }
    return user_stats[key]


def touch_user(user: Any) -> None:
    stat = get_stat(user.id)
    stat["last_active"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    stat["username"] = user.username or ""
    stat["first_name"] = user.first_name or ""
    save_data()


def reset_daily(user_id: int) -> None:
    stat = get_stat(user_id)
    today = date.today().isoformat()
    if stat.get("last_upload_date") != today:
        stat["last_upload_date"] = today
        stat["uploads_today"] = 0
        save_data()


def daily_limit(user_id: int) -> int:
    if is_owner(user_id):
        return 999_999
    if str(user_id) in custom_daily_limits:
        return custom_daily_limits[str(user_id)]
    return plan_limits(user_id)[0]


def running_limit(user_id: int) -> int:
    if is_owner(user_id):
        return 999_999
    if str(user_id) in custom_running_limits:
        return custom_running_limits[str(user_id)]
    return plan_limits(user_id)[1]


def user_folder(user_id: int) -> Path:
    folder = DOWNLOADS_DIR / str(user_id)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def clean_filename(name: str) -> str:
    name = Path(name).name
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120] or "upload.bin"


def clean_project_name(name: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f<>]", "", name).strip()
    return cleaned[:40]


def uptime(started_at: float = START_TIME) -> str:
    seconds = max(0, int(time.time() - started_at))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)

    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    if minutes or hours or days:
        parts.append(f"{minutes}m")
    if not parts:
        parts.append(f"{seconds}s")
    return " ".join(parts)


def scripts_for(user_id: int) -> list[ScriptProcess]:
    return running_scripts.setdefault(user_id, [])


def active_count(user_id: int) -> int:
    return sum(item.running for item in scripts_for(user_id))


def find_project(
    user_id: int,
    target: str,
) -> tuple[int, ScriptProcess] | None:
    target_folded = target.casefold()
    for index, item in enumerate(scripts_for(user_id)):
        if (
            item.display_name.casefold() == target_folded
            or Path(item.entry_file).name.casefold() == target_folded
        ):
            return index, item
    return None


def safe_remove_folder(folder_value: str) -> None:
    folder = Path(folder_value)
    try:
        folder.resolve().relative_to(DOWNLOADS_DIR.resolve())
    except (ValueError, OSError):
        raise ValueError("Unsafe project path")
    shutil.rmtree(folder, ignore_errors=True)


def safe_extract_zip(zip_path: Path, destination: Path) -> None:
    max_uncompressed = MAX_ZIP_EXPANDED_MB * 1024 * 1024
    total = 0

    with zipfile.ZipFile(zip_path) as archive:
        for info in archive.infolist():
            total += info.file_size
            if total > max_uncompressed:
                raise ValueError(
                    f"ZIP expands beyond {MAX_ZIP_EXPANDED_MB} MB"
                )

            target = (destination / info.filename).resolve()
            try:
                target.relative_to(destination.resolve())
            except ValueError:
                raise ValueError("Unsafe ZIP path detected")

            file_type = (info.external_attr >> 16) & 0o170000
            if file_type == 0o120000:
                raise ValueError("ZIP symlinks are not allowed")

        archive.extractall(destination)


def detect_entry(folder: Path) -> Path | None:
    """Detect a Python entry file only. JavaScript projects are intentionally unsupported."""
    priority = ("main.py", "bot.py", "app.py", "index.py", "server.py", "run.py")
    for name in priority:
        matches = sorted(folder.rglob(name))
        if matches:
            return matches[0]
    files = sorted(folder.rglob("*.py"))
    return files[0] if files else None


def run_command(entry: Path) -> list[str] | None:
    if entry.suffix.lower() != ".py":
        return None
    private_py = None
    for parent in (entry.parent, *entry.parents):
        candidate = parent / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if candidate.exists():
            private_py = candidate
            break
    py = str(private_py) if private_py else sys.executable
    return [py, "-u", str(entry)]


def spawn_script(
    item: ScriptProcess | None,
    entry: Path,
    folder: Path,
    log_path: Path,
) -> ScriptProcess:
    cmd = run_command(entry)
    if not cmd:
        raise ValueError("Unsupported project entry")

    log_handle = open(
        log_path,
        "a",
        encoding="utf-8",
        errors="replace",
        buffering=1,
    )
    log_handle.write(
        f"\n===== Launch {datetime.now().isoformat(timespec='seconds')} =====\n"
    )

    env = os.environ.copy()
    env.update({"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"})
    env.update(project_envs.get(project_key(folder), {}))

    preexec_fn = None
    if os.name != "nt" and ENFORCE_RESOURCE_LIMITS:
        def apply_limits() -> None:
            try:
                import resource
                settings = project_settings.get(project_key(folder), {})
                ram_mb = int(settings.get("ram_mb", DEFAULT_PROJECT_RAM_MB))
                max_bytes = max(128, ram_mb) * 1024 * 1024
                if entry.suffix.lower() == ".py" and ENFORCE_ADDRESS_SPACE_LIMIT:
                    resource.setrlimit(resource.RLIMIT_AS, (max_bytes, max_bytes))
                if PROJECT_PROCESS_LIMIT > 0:
                    resource.setrlimit(
                        resource.RLIMIT_NPROC,
                        (PROJECT_PROCESS_LIMIT, PROJECT_PROCESS_LIMIT),
                    )
                if PROJECT_OPEN_FILES_LIMIT > 0:
                    resource.setrlimit(
                        resource.RLIMIT_NOFILE,
                        (PROJECT_OPEN_FILES_LIMIT, PROJECT_OPEN_FILES_LIMIT),
                    )
            except Exception:
                pass
        preexec_fn = apply_limits

    proc = subprocess.Popen(
        cmd,
        cwd=str(folder),
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env,
        start_new_session=(os.name != "nt"),
        close_fds=(os.name != "nt"),
        preexec_fn=preexec_fn,
    )

    if item is None:
        item = ScriptProcess(
            display_name=entry.name,
            entry_file=str(entry),
            folder=str(folder),
            log_path=str(log_path),
            proc=proc,
        )
    else:
        item.proc = proc
        item.started_at = time.time()
    item.desired_running = True

    save_projects()
    return item


def kill_process(item: ScriptProcess) -> bool:
    if not item.running:
        return True

    assert item.proc is not None
    proc = item.proc

    try:
        if os.name == "nt":
            proc.terminate()
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)

        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                proc.kill()
            else:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)

        save_projects()
        return True

    except Exception:
        logger.exception("Failed stopping PID %s", proc.pid)
        return False


async def edit_message(
    query: Any,
    text: str,
    markup: InlineKeyboardMarkup | None = None,
) -> None:
    try:
        await query.edit_message_text(
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
            disable_web_page_preview=True,
        )
    except BadRequest as exc:
        if "Message is not modified" not in str(exc):
            raise


# ═════════════════════════════════════════════════════════════════════════════
# PREMIUM UI
# ═════════════════════════════════════════════════════════════════════════════

def main_menu(user_id: int) -> ReplyKeyboardMarkup:
    rows = [
        [
            KeyboardButton("🚀 ʜᴏsᴛ ᴘʀᴏᴊᴇᴄᴛ"),
            KeyboardButton("📂 ᴍʏ ᴘʀᴏᴊᴇᴄᴛs"),
        ],
        [
            KeyboardButton("🧾 ʟɪᴠᴇ ʟᴏɢs"),
            KeyboardButton("⚙️ ᴄᴏɴᴛʀᴏʟs"),
        ],
        [
            KeyboardButton("💳 ᴡᴀʟʟᴇᴛ"),
            KeyboardButton("📊 ᴀᴄᴄᴏᴜɴᴛ"),
        ],
        [
            KeyboardButton("💎 ᴘʟᴀɴs"),
            KeyboardButton("🆘 sᴜᴘᴘᴏʀᴛ"),
        ],
    ]

    if is_owner(user_id):
        rows.append([KeyboardButton("👑 ᴀᴅᴍɪɴ ᴄᴇɴᴛᴇʀ")])

    return ReplyKeyboardMarkup(
        rows,
        resize_keyboard=True,
        is_persistent=True,
    )


def home_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🆘 Contact Owner", url=SUPPORT_LINK)]]
    )


def join_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🆘 Contact Owner", url=SUPPORT_LINK)]]
    )


# Uploads are staged for owner approval before any dependency installation or execution.
pending_host_uploads: dict[str, dict[str, Any]] = {}


async def launch_approved_upload(context: ContextTypes.DEFAULT_TYPE, key: str) -> str:
    row = pending_host_uploads.get(key)
    if not row:
        return "This upload is no longer pending."
    uid = int(row["user_id"])
    folder = Path(row["folder"])
    entry = Path(row["entry"])
    log_path = folder / "runtime.log"
    risk, findings = scan_project(folder) if SECURITY_SCAN_ENABLED else ("DISABLED", [])
    if risk == "HIGH" and not is_owner(uid):
        raise ValueError("High-risk code blocked: " + "; ".join(findings[:3]))
    note = await asyncio.to_thread(install_project_dependencies, folder, entry, log_path)
    item = spawn_script(None, entry, folder, log_path)
    scripts_for(uid).append(item)
    save_projects()
    await asyncio.sleep(LAUNCH_CHECK_SECONDS)
    if not item.running:
        error = log_path.read_text("utf-8", errors="replace")[-MAX_LOG_CHARS:] if log_path.exists() else "No error output."
        scripts_for(uid).remove(item)
        save_projects()
        raise RuntimeError(error)
    if not is_premium(uid):
        set_credits(uid, get_credits(uid) - CREDIT_PER_UPLOAD)
    stat = get_stat(uid)
    stat["uploads_today"] += 1
    stat["uploads_total"] += 1
    stat["last_upload_date"] = date.today().isoformat()
    save_data()
    pending_host_uploads.pop(key, None)
    return f"Approved and started for user {uid}. Project: {esc(entry.name)}. PID: {item.pid}. Dependencies: {esc(note)}"

