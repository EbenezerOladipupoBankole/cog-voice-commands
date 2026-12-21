"""The local runner: performs ONE decided action on this Windows computer.

The voice-commands Cog decides; this module performs. It knows a FIXED set
of actions and checks every action again on its own before acting — it does
not trust the decision blindly:

  - apps:   only the ids in APPS, each a fixed program (no spoken text);
  - Chrome: new tab / new window / incognito, fixed arguments;
  - web:    only https addresses with a plain host name, no user/password,
            handed to chrome.exe as one argument — never through a shell.

Nothing is run through a shell with spoken text in it. The one use of
cmd.exe ("start" for the whatsapp: link) has a fixed, constant argument.

Runs from WSL (Windows programs via /mnt/c interop) or natively on Windows.
Set VOICE_CONTROL_DRY_RUN=1 to record actions instead of performing them
(the tests and the test set do this).
"""
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path

DRY_RUN_LOG = []          # actions recorded in dry-run mode

_ON_WINDOWS = sys.platform.startswith("win")
_DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")


def _chrome():
    env = os.environ.get("VOICE_CONTROL_CHROME")
    candidates = [env] if env else []
    if _ON_WINDOWS:
        candidates += [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                       r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"]
    else:
        candidates += ["/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
                       "/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe"]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def _win(exe):
    """A Windows system program, from WSL or Windows."""
    if _ON_WINDOWS:
        return exe
    return shutil.which(exe) or f"/mnt/c/Windows/System32/{exe}"


# app id -> argv builder (fixed: nothing spoken goes in)
APPS = {
    "whatsapp": lambda: [_win("cmd.exe"), "/c", "start", "", "whatsapp:"],
    "chrome": lambda: [_chrome()],
    "notepad": lambda: [_win("notepad.exe")],
    "file_explorer": lambda: ["explorer.exe" if _ON_WINDOWS else
                              (shutil.which("explorer.exe") or "/mnt/c/Windows/explorer.exe")],
    "calculator": lambda: [_win("calc.exe")],
}
CHROME = {
    "new_tab": ["chrome://newtab/"],
    "new_window": ["--new-window"],
    "incognito": ["--incognito"],
}


def safe_url(url):
    """True only for https://<plain host>/<path?query> with no credentials,
    no spaces or quotes, and a sane length."""
    if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\s\"'<>`^{}|\\]", url):
        return False
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme == "https" and not parts.username and not parts.password
            and parts.port is None and bool(_DOMAIN_RE.match(parts.hostname or "")))


def build(action):
    """(argv, None) for an allowed action, or (None, reason)."""
    if not isinstance(action, dict):
        return None, "no action"
    kind, target = action.get("kind"), action.get("target")
    if kind == "launch_app":
        if target not in APPS:
            return None, f"app {target!r} is not on the runner's list"
        argv = APPS[target]()
    elif kind == "chrome":
        if target not in CHROME:
            return None, f"Chrome action {target!r} is not on the runner's list"
        argv = [_chrome(), *CHROME[target]]
    elif kind == "open_url":
        url = action.get("url")
        if not safe_url(url):
            return None, f"refused address {url!r}"
        argv = [_chrome(), url]
    else:
        return None, f"{kind!r} is not something the runner performs"
    if not argv[0]:
        return None, "Chrome was not found (set VOICE_CONTROL_CHROME to chrome.exe)"
    return argv, None


def perform(action):
    """{"done": bool, "detail": str}. Starts the program and returns at once
    (it does not wait for the app to close)."""
    argv, why = build(action)
    if argv is None:
        return {"done": False, "detail": why}
    label = action.get("label") or action.get("target")
    if os.environ.get("VOICE_CONTROL_DRY_RUN") == "1":
        DRY_RUN_LOG.append(argv)
        return {"done": True, "detail": f"(dry run) would open {label}"}
    try:
        subprocess.Popen(argv, cwd=None if _ON_WINDOWS else "/mnt/c",
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=not _ON_WINDOWS,
                         shell=False)
    except OSError as exc:
        return {"done": False, "detail": f"could not open {label}: {exc}"}
    return {"done": True, "detail": f"opened {label}"}
