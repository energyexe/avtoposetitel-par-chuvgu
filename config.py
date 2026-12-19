"""Project configuration loaded from environment variables and the local .env file."""

import os
import shutil
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
USER_DATA_DIR = Path(os.getenv("APPDATA") or BASE_DIR) / "ChuvSU"
ENV_PATH = USER_DATA_DIR / ".env"
LEGACY_ENV_PATH = BASE_DIR / ".env"
if not ENV_PATH.exists() and LEGACY_ENV_PATH.exists():
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(LEGACY_ENV_PATH, ENV_PATH)
    except OSError:
        pass
load_dotenv(ENV_PATH, override=False)


def _first_env(*names):
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def _int_env(name, default):
    """Read an integer setting without letting a blank .env value crash startup.

    The settings editor can intentionally leave optional fields blank.  Treat
    blank and malformed values as omitted so the documented default remains in
    effect and the bot can still show its normal configuration diagnostics.
    """
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        return default


LOGIN = _first_env("CHUVSU_LOGIN", "LOGIN")
PASSWORD = _first_env("CHUVSU_PASSWORD", "PASSWORD")
WEBINAR_LOGIN = _first_env("WEBINAR_LOGIN") or LOGIN
WEBINAR_PASSWORD = _first_env("WEBINAR_PASSWORD") or PASSWORD

URL_WEBINARS = os.getenv("URL_WEBINARS", "").strip() or "https://lk.chuvsu.ru/student/mywebinars.php"

# The portal refreshes statuses about every 3 minutes and restarts rooms
# about every 5 minutes, so the bot re-reads "My webinars" periodically.
STATUS_POLL_SECONDS = max(10, _int_env("STATUS_POLL_SECONDS", 60))
# Compatibility constant for older integrations; the UI no longer exposes an
# early-entry setting and the scheduler always uses the lesson start time.
JOIN_EARLY_MINUTES = 0
SUBGROUP = _first_env("SUBGROUP") or "1"
if SUBGROUP not in {"1", "2"}:
    SUBGROUP = "1"

WEBINAR_DOMAIN_START = _int_env("WEBINAR_DOMAIN_START", 1)
WEBINAR_DOMAIN_END = _int_env("WEBINAR_DOMAIN_END", 50)
WEBINAR_DOMAIN_RANGE = range(WEBINAR_DOMAIN_START, WEBINAR_DOMAIN_END + 1)
WEBINAR_BASE_DOMAIN = os.getenv("WEBINAR_BASE_DOMAIN", "chuvsu.ru").strip()
_configured_profile = os.getenv("BROWSER_PROFILE_DIR", "").strip()
BROWSER_PROFILE_DIR = _configured_profile or str(USER_DATA_DIR / "browser_profile")
if not _configured_profile:
    legacy_profile = BASE_DIR / "browser_profile"
    user_profile = Path(BROWSER_PROFILE_DIR)
    if not user_profile.exists() and legacy_profile.exists():
        try:
            shutil.copytree(legacy_profile, user_profile)
        except OSError:
            pass

HEADLESS_MODE = os.getenv("HEADLESS_MODE", "false").strip().lower() in {
    "1", "true", "yes", "on"
}
# The user works with a visible Microsoft Edge window.
BROWSER_CHANNEL = os.getenv("BROWSER_CHANNEL", "").strip().lower() or "msedge"
# Optional explicit browser executable. Playwright's channel registry only
# probes PROGRAMFILES / PROGRAMFILES(X86) / HOMEDRIVE locations, which some
# shells do not export; an explicit path makes the launch environment-proof.
BROWSER_EXECUTABLE_PATH = os.getenv("BROWSER_EXECUTABLE_PATH", "").strip()

# Browsers supported by the matching Playwright engine.  The executable is
# discovered on Windows so the user does not need to maintain a machine-
# specific path in the settings screen.  The legacy executable-path
# environment variable remains accepted for existing installations.
BROWSER_CATALOG = {
    "msedge": {
        "label": "Microsoft Edge",
        "engine": "chromium",
        "channel": "msedge",
        "paths": (
            ("PROGRAMFILES(X86)", "Microsoft", "Edge", "Application", "msedge.exe"),
            ("PROGRAMFILES", "Microsoft", "Edge", "Application", "msedge.exe"),
            ("LOCALAPPDATA", "Microsoft", "Edge", "Application", "msedge.exe"),
        ),
    },
    "chrome": {
        "label": "Google Chrome",
        "engine": "chromium",
        "channel": "chrome",
        "paths": (
            ("PROGRAMFILES(X86)", "Google", "Chrome", "Application", "chrome.exe"),
            ("PROGRAMFILES", "Google", "Chrome", "Application", "chrome.exe"),
            ("LOCALAPPDATA", "Google", "Chrome", "Application", "chrome.exe"),
        ),
    },
    "brave": {
        "label": "Brave",
        "engine": "chromium",
        "channel": "",
        "paths": (
            ("PROGRAMFILES(X86)", "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            ("PROGRAMFILES", "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            ("LOCALAPPDATA", "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ),
    },
    "vivaldi": {
        "label": "Vivaldi",
        "engine": "chromium",
        "channel": "",
        "paths": (
            ("PROGRAMFILES", "Vivaldi", "Application", "vivaldi.exe"),
            ("PROGRAMFILES(X86)", "Vivaldi", "Application", "vivaldi.exe"),
            ("LOCALAPPDATA", "Vivaldi", "Application", "vivaldi.exe"),
        ),
    },
    "opera": {
        "label": "Opera",
        "engine": "chromium",
        "channel": "",
        "paths": (
            ("PROGRAMFILES", "Opera", "launcher.exe"),
            ("PROGRAMFILES(X86)", "Opera", "launcher.exe"),
            ("LOCALAPPDATA", "Programs", "Opera", "launcher.exe"),
        ),
    },
    "firefox": {
        "label": "Mozilla Firefox",
        "engine": "firefox",
        "channel": "",
        "paths": (
            ("PROGRAMFILES", "Mozilla Firefox", "firefox.exe"),
            ("PROGRAMFILES(X86)", "Mozilla Firefox", "firefox.exe"),
            ("LOCALAPPDATA", "Mozilla Firefox", "firefox.exe"),
        ),
    },
}


def _browser_path_candidates(key):
    """Yield known Windows install paths and PATH entries for one browser."""
    spec = BROWSER_CATALOG.get(key)
    if not spec:
        return []
    candidates = []
    for env_name, *parts in spec["paths"]:
        root = os.environ.get(env_name, "").strip()
        if root:
            candidates.append(Path(root, *parts))
    executable_names = {
        "msedge": ("msedge.exe",),
        "chrome": ("chrome.exe",),
        "brave": ("brave.exe",),
        "vivaldi": ("vivaldi.exe",),
        "opera": ("opera.exe", "launcher.exe"),
        "firefox": ("firefox.exe",),
    }.get(key, ())
    for name in executable_names:
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    return candidates


def detect_browser_paths():
    """Return installed supported browser executables keyed by catalog id."""
    found = {}
    for key in BROWSER_CATALOG:
        for candidate in _browser_path_candidates(key):
            if candidate.exists() and candidate.is_file():
                found[key] = str(candidate)
                break
    return found


def get_browser_choices():
    """Return UI choices with detected paths, preferring Edge when present."""
    paths = detect_browser_paths()
    return [
        {"key": key, "label": spec["label"], "engine": spec["engine"],
         "path": paths.get(key, ""),
         "installed": key in paths}
        for key, spec in BROWSER_CATALOG.items()
    ]


def resolve_browser(channel=None, legacy_path=None):
    """Resolve a selected browser to an executable or Playwright channel."""
    selected = (channel or BROWSER_CHANNEL or "msedge").strip().lower()
    legacy = (legacy_path if legacy_path is not None else BROWSER_EXECUTABLE_PATH).strip()
    legacy_stem = Path(legacy).stem.lower() if legacy else ""
    legacy_matches_selection = (
        selected not in BROWSER_CATALOG
        or selected in legacy_stem
        or (selected == "chrome" and "google" in legacy_stem)
    )
    if legacy and Path(legacy).exists() and legacy_matches_selection:
        return {"key": selected, "label": BROWSER_CATALOG.get(selected, {}).get("label", selected),
                "engine": BROWSER_CATALOG.get(selected, {}).get("engine", "chromium"),
                "path": legacy, "channel": ""}
    resolved_key = selected if selected in BROWSER_CATALOG else "msedge"
    spec = BROWSER_CATALOG[resolved_key]
    paths = detect_browser_paths()
    return {"key": resolved_key,
            "label": spec["label"], "engine": spec["engine"],
            "path": paths.get(resolved_key, ""),
            "channel": spec["channel"]}
WEBINAR_PROBE_TIMEOUT_MS = _int_env("WEBINAR_PROBE_TIMEOUT_MS", 3000)
WEBINAR_MANUAL_LOGIN_TIMEOUT_SECONDS = _int_env(
    "WEBINAR_MANUAL_LOGIN_TIMEOUT_SECONDS", 120
)
# How long the room page may take to show the audio-join modal whose
# "Только слушать" button the bot clicks. The BBB html5client shows it right
# after the join (listenOnlyMode), so the default is only a safety margin.
WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS = _int_env(
    "WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS", 15
)

SCHEDULE_FILE = BASE_DIR / "schedule.json"


def get_webinar_domains():
    """Return the configured webinar subdomains in probe order."""
    if WEBINAR_DOMAIN_START < 1 or WEBINAR_DOMAIN_END < WEBINAR_DOMAIN_START:
        return []
    return [
        f"webinar{number}.{WEBINAR_BASE_DOMAIN}"
        for number in WEBINAR_DOMAIN_RANGE
    ]


def validate_config():
    """Return human-readable configuration errors without exposing secrets."""
    errors = []
    if not LOGIN:
        errors.append("CHUVSU_LOGIN (or LOGIN) is missing from .env or the process environment.")
    if not PASSWORD:
        errors.append("CHUVSU_PASSWORD (or PASSWORD) is missing from .env or the process environment.")
    if not URL_WEBINARS:
        errors.append(
            "URL_WEBINARS is missing; set it to the 'My webinars' page, "
            "for example https://lk.chuvsu.ru/student/mywebinars.php"
        )
    elif not URL_WEBINARS.startswith(("http://", "https://")):
        errors.append("URL_WEBINARS must be a full http(s) URL.")
    if BROWSER_EXECUTABLE_PATH and not Path(BROWSER_EXECUTABLE_PATH).exists():
        errors.append(
            "BROWSER_EXECUTABLE_PATH does not point to an existing browser executable."
        )
    if WEBINAR_PROBE_TIMEOUT_MS < 500:
        errors.append("WEBINAR_PROBE_TIMEOUT_MS must be at least 500.")
    if WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS < 0:
        errors.append("WEBINAR_LISTEN_ONLY_TIMEOUT_SECONDS must not be negative.")
    return errors


if __name__ == "__main__":
    config_errors = validate_config()
    if config_errors:
        print("Проверьте настройки:")
        for error in config_errors:
            print(f"- {error}")
        raise SystemExit(1)

    print("Настройки готовы.")
    print(f"Серверов вебинаров для проверки: {len(get_webinar_domains())}")
