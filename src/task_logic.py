"""THE per-cog module of cog-voice-commands — the only file in src/ edited.

Everything else in src/ is shared cog-smith code-cog machinery, verified by
hash by `smith check`.

    run(bundle, grant, journal) -> (payload, problems)

One short spoken command (already turned into text by cog-voice-transcriber)
goes in, with the listener's current state; ONE decision comes out: which
command from a FIXED list it was, the action that command stands for, and
the state to move to — or no action, with the reason.

This Cog only DECIDES. It runs nothing, opens nothing and reaches nothing
outside the run (`reaches = []`). Performing a decided action is the local
runner's job (desktop/runner.py), which checks the action again against its
own list. Spoken words are never turned into a program to run: the only
free text that can reach an action is a search query (URL-encoded into a
fixed search address) and a web address (checked against a strict pattern).

Matching is explicit rules, not a model: anchored phrase patterns, then a
small, bounded fuzzy match (difflib) on the app or site name so ordinary
mishearings ("open what's app") still work.
"""
import difflib
import re
import urllib.parse

MARKER_RE = re.compile(r"\[unclear [^\]]*\]")
MAX_COMMAND_WORDS = 12          # longer than this is talk, not a command
MAX_QUERY_CHARS = 200
FUZZY_CUTOFF = 0.8

STATES = ("awake", "asleep", "muted", "dictating")
#: States in which only a wake command is acted on.
RESTING = ("asleep", "muted")
WAKE_COMMANDS = ("wake_up", "mic_on")

# Desktop apps: spoken names -> app id (the runner maps ids to programs).
APPS = {
    "whatsapp": "whatsapp",
    "chrome": "chrome", "google chrome": "chrome", "the browser": "chrome",
    "browser": "chrome", "my browser": "chrome",
    "notepad": "notepad", "note pad": "notepad",
    "file explorer": "file_explorer", "explorer": "file_explorer",
    "files": "file_explorer", "my files": "file_explorer",
    "calculator": "calculator", "the calculator": "calculator",
}
APP_LABELS = {"whatsapp": "WhatsApp", "chrome": "Chrome", "notepad": "Notepad",
              "file_explorer": "File Explorer", "calculator": "Calculator"}

# Websites by name -> fixed https address (opened in a new Chrome tab).
SITES = {
    "youtube": "https://www.youtube.com/",
    "gmail": "https://mail.google.com/",
    "google": "https://www.google.com/",
    "google drive": "https://drive.google.com/",
    "google docs": "https://docs.google.com/",
    "google maps": "https://maps.google.com/",
    "maps": "https://maps.google.com/",
    "github": "https://github.com/",
    "linkedin": "https://www.linkedin.com/",
    "whatsapp web": "https://web.whatsapp.com/",
    "wikipedia": "https://www.wikipedia.org/",
}
SEARCH_URL = "https://www.google.com/search?q="
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")

# Fixed phrases -> (command id, action kind, target)
STATE_PHRASES = {
    "wake up": "wake_up",
    "go to sleep": "go_to_sleep", "stop listening": "go_to_sleep",
    "microphone off": "mic_off", "mic off": "mic_off",
    "turn off the microphone": "mic_off", "turn off microphone": "mic_off",
    "turn the microphone off": "mic_off", "turn off the mic": "mic_off",
    "mute": "mic_off", "mute the microphone": "mic_off", "mute microphone": "mic_off",
    "microphone on": "mic_on", "mic on": "mic_on", "unmute": "mic_on",
    "turn on the microphone": "mic_on", "turn on microphone": "mic_on",
    "turn the microphone on": "mic_on", "turn on the mic": "mic_on",
    "unmute the microphone": "mic_on", "unmute microphone": "mic_on",
    "start dictation": "start_dictation", "begin dictation": "start_dictation",
    "stop dictation": "stop_dictation", "end dictation": "stop_dictation",
    "what can i say": "help", "help": "help",
}
# "microphone off" by voice MUTES (the microphone keeps listening for
# "microphone on"): a microphone switched fully off could never hear the
# command to switch it back on. Fully off is the page's button.
NEXT_STATE = {"wake_up": "awake", "mic_on": "awake", "go_to_sleep": "asleep",
              "mic_off": "muted",
              "start_dictation": "dictating", "stop_dictation": "awake"}

_LEAD = re.compile(r"^(?:(?:hey|ok|okay|please|computer|now|so|and|um|uh|"
                   r"can you|could you|would you|will you|i want to|i'd like to)\s+)+")
_TRAIL = re.compile(r"(?:\s+(?:please|for me|now|thanks|thank you))+$")
_TAB = re.compile(r"^(?:(?:open|start)\s+)?(?:(?:a|an)\s+)?(?:new\s+)?"
                  r"(?:(?:google\s+)?chrome\s+)?tab(?:\s+in\s+(?:google\s+)?chrome)?$")
_WINDOW = re.compile(r"^(?:(?:open|start)\s+)?(?:a\s+)?new\s+(?:(?:google\s+)?chrome\s+)?"
                     r"window(?:\s+in\s+(?:google\s+)?chrome)?$")
_INCOGNITO = re.compile(r"^(?:(?:open|start)\s+)?(?:(?:a|an)\s+)?(?:new\s+)?"
                        r"(?:incognito|private)(?:\s+(?:window|tab))?(?:\s+in\s+(?:google\s+)?chrome)?$")
_SEARCH = re.compile(r"^(?:search(?:\s+(?:the\s+web|google|online))?\s+for|google|look\s+up)\s+(.+)$")
_OPEN = re.compile(r"^(?:open|launch|start|run|go\s+to|show\s+me|bring\s+up)\s+(.+)$")


def normalize(text):
    """Lower-case, markers removed, punctuation dropped (dots between
    letters kept for web addresses), "dot com" joined, fillers trimmed."""
    t = MARKER_RE.sub(" ", text or "").lower()
    t = t.replace("\u2019", "'")
    t = re.sub(r"\bwhat'?s\s*app\b|\bwhat\s+sapp\b", "whatsapp", t)
    t = re.sub(r"\s+dot\s+(?=[a-z])", ".", t)
    t = re.sub(r"(?<![a-z0-9])\.|\.(?![a-z0-9])", " ", t)   # sentence dots
    t = re.sub(r"[^\w\s.'-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    for _ in range(3):
        t = _TRAIL.sub("", _LEAD.sub("", t)).strip()
    return t


def _fuzzy(name, choices):
    hit = difflib.get_close_matches(name, list(choices), n=1, cutoff=FUZZY_CUTOFF)
    return hit[0] if hit else None


def match(norm):
    """(command_id, action) for a normalized utterance, or (None, None).
    `action` is {kind, target, url, label}; pure, no state."""
    if not norm:
        return None, None
    phrase = STATE_PHRASES.get(norm) or STATE_PHRASES.get(_fuzzy(norm, STATE_PHRASES))
    if phrase:
        kind = "help" if phrase == "help" else "set_state"
        return phrase, {"kind": kind, "target": NEXT_STATE.get(phrase),
                        "url": None, "label": phrase.replace("_", " ")}
    if _INCOGNITO.match(norm):
        return "chrome_incognito", {"kind": "chrome", "target": "incognito",
                                    "url": None, "label": "Chrome incognito window"}
    if _WINDOW.match(norm):
        return "chrome_new_window", {"kind": "chrome", "target": "new_window",
                                     "url": None, "label": "new Chrome window"}
    if _TAB.match(norm) and norm != "tab":
        return "chrome_new_tab", {"kind": "chrome", "target": "new_tab",
                                  "url": None, "label": "new Chrome tab"}
    m = _SEARCH.match(norm)
    if m:
        query = m.group(1).strip()[:MAX_QUERY_CHARS]
        return "search", {"kind": "open_url", "target": "search",
                          "url": SEARCH_URL + urllib.parse.quote_plus(query),
                          "label": f"search for \u201c{query}\u201d"}
    m = _OPEN.match(norm)
    if m:
        obj = re.sub(r"^(?:the|my)\s+(?=\S)", "", m.group(1)).strip()
        obj = re.sub(r"\s+(?:in|on)\s+(?:google\s+)?chrome$", "", obj)
        if obj in SITES or norm.startswith("go to"):
            site = obj if obj in SITES else _fuzzy(obj, SITES)
            if site:
                return f"open_site:{site}", {"kind": "open_url", "target": site,
                                             "url": SITES[site], "label": site}
        if DOMAIN_RE.match(obj):
            return "open_domain", {"kind": "open_url", "target": obj,
                                   "url": f"https://{obj}/", "label": obj}
        app_name = obj if obj in APPS else (m.group(1) if m.group(1) in APPS else None)
        app_name = app_name or _fuzzy(obj, APPS)
        if app_name:
            app = APPS[app_name]
            return f"open_app:{app}", {"kind": "launch_app", "target": app,
                                       "url": None, "label": APP_LABELS[app]}
        site = _fuzzy(obj, SITES)
        if site:
            return f"open_site:{site}", {"kind": "open_url", "target": site,
                                         "url": SITES[site], "label": site}
    return None, None


def decide(text, state, formatted_text=None):
    """The whole decision, as the payload (minus authority_use)."""
    heard = (text or "").strip()
    norm = normalize(heard)
    unclear = bool(MARKER_RE.search(heard))
    command, action = match(norm)
    if command is None and not unclear:
        # The same short phrase said twice ("Go to sleep. Go to sleep.")
        parts = {normalize(x) for x in re.split(r"[.!?]+", heard) if normalize(x)}
        if len(parts) == 1:
            norm = parts.pop()
            command, action = match(norm)
    out = {"state_before": state, "heard": heard, "normalized": norm,
           "matched": False, "command": None, "action": None,
           "next_state": state, "reason": ""}

    def take(cmd, act, reason):
        nxt = act["target"] if act and act["kind"] == "set_state" else state
        out.update(matched=True, command=cmd, action=act, next_state=nxt, reason=reason)
        return out

    if state in RESTING:
        if command in WAKE_COMMANDS:
            return take(command, action, "woke up" if state == "asleep" else "unmuted")
        out["reason"] = (f"{state}: only \u201cwake up\u201d, \u201cmicrophone on\u201d "
                         f"or \u201cunmute\u201d are listened for")
        return out

    if state == "dictating":
        if command in ("stop_dictation", "go_to_sleep", "mic_off"):
            return take(command, action, f"{command.replace('_', ' ')} while dictating")
        text_out = (formatted_text if formatted_text is not None else heard).strip()
        if not text_out:
            out["reason"] = "nothing heard"
            return out
        return take("dictation_text", {"kind": "dictation_text", "target": None,
                                       "url": None, "label": text_out},
                    "dictated text")

    # awake
    if not norm and not unclear:
        out["reason"] = "nothing heard"
        return out
    if unclear:
        out["reason"] = "didn\u2019t catch all of that, so nothing was done"
        return out
    if len(norm.split()) > MAX_COMMAND_WORDS:
        out["reason"] = "too long to be a command"
        return out
    if command is None:
        out["reason"] = "not a command on the list"
        return out
    if command in WAKE_COMMANDS:
        out.update(matched=True, command=command, action=None,
                   reason="already awake and listening")
        return out
    return take(command, action, "command recognised")


# ----------------------------------------------------- the Cog's contract --

def check_input(bundle):
    import cog_core
    problems = []
    if len(bundle.get("text") or "") > 2000:
        problems.append(cog_core.problem("input", "text longer than 2000 characters"))
    return problems


def run(bundle, grant, journal):
    """Decide only. Reaches nothing; grant and journal are unused."""
    payload = decide(bundle["text"], bundle["state"], bundle.get("formatted_text"))
    payload["authority_use"] = []
    return payload, []


def check_output(payload, bundle):
    """The Cog's own contract checks; a Gate decides what they mean."""
    import cog_core
    problems = []
    action = payload.get("action")
    state = payload["state_before"]
    if state in RESTING and payload["command"] not in (None, *WAKE_COMMANDS):
        problems.append(cog_core.problem("asleep", f"acted on something other "
                                                   f"than a wake command while {state}"))
    if MARKER_RE.search(payload["heard"]) and state == "awake" and action:
        problems.append(cog_core.problem("unclear", "acted on an unclear utterance"))
    if action and action["kind"] == "open_url":
        parts = urllib.parse.urlsplit(action["url"] or "")
        if parts.scheme != "https" or not DOMAIN_RE.match(parts.hostname or "") \
                or parts.username or parts.password:
            problems.append(cog_core.problem("url", f"unsafe address {action['url']!r}"))
    if action and action["kind"] == "launch_app" and action["target"] not in APP_LABELS:
        problems.append(cog_core.problem("app", f"unknown app {action['target']!r}"))
    if (payload["next_state"] != state) != bool(action and action["kind"] == "set_state"):
        problems.append(cog_core.problem("state", "state changed without a state command"))
    return problems


def command_list():
    """What can be said — for the page's help panel."""
    return {
        "state": ["wake up", "go to sleep", "microphone off / mute",
                  "microphone on / unmute", "start dictation", "stop dictation",
                  "what can I say"],
        "apps": [f"open {APP_LABELS[a]}" for a in APP_LABELS],
        "chrome": ["open a new tab", "open a new window", "open an incognito window",
                   *[f"open {s}" for s in ("YouTube", "Gmail", "Google Drive",
                                           "Google Docs", "Google Maps", "GitHub",
                                           "LinkedIn", "WhatsApp Web", "Wikipedia")],
                   "go to example.com", "search for \u2026"],
    }
