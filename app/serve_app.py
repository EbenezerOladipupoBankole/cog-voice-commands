"""Voice Control: the listening page and its local server.

    pixi run app        # starts this AND the transcriber's API if needed
    pixi run serve-app  # this server only (transcriber API must be running)

Then open http://127.0.0.1:8098. Local only: it binds to loopback, because
the actions it performs happen on THIS computer.

  GET  api/health                    -> transcriber status + the command list
  POST api/utterance?state=awake|asleep|dictating
                                     -> body: one short WAV clip from the page

For each clip: the transcriber's API (cog-voice-transcriber, 127.0.0.1:8095)
turns it into text, then the voice-commands Cog decides, then the runner
performs the one allowed action. Commands are heard with the fast `base`
model first (~1 s); only when `base` is unsure — an [unclear] marker in a
short utterance — is the same clip heard again with the accurate `small`
model (~3–4 s). Dictation always uses `small`. Audio and text are held in memory for the request
and dropped; nothing is written or logged.
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "desktop"))
import cog_core     # noqa: E402
import task_logic   # noqa: E402
import runner       # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("VOICE_CONTROL_PORT", "8098"))
TRANSCRIBER = os.environ.get("VOICE_CONTROL_TRANSCRIBER", "http://127.0.0.1:8095")
MAX_CLIP = 8 * 1024 * 1024          # ~4 minutes of 16 kHz WAV; clips are short
FAST, ACCURATE = "base", "small"
RETRY_MAX_WORDS = 8          # only command-length utterances are re-heard


def transcribe(wav, model):
    bundle = {"audio_base64": base64.b64encode(wav).decode(), "file_name": "utterance.wav",
              "model_size": model}
    req = urllib.request.Request(TRANSCRIBER + "/transcribe",
                                 data=json.dumps(bundle).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def handle_utterance(wav, state, transcribe_fn=transcribe, perform_fn=None):
    """The whole pipeline for one clip; returns the page's reply."""
    perform_fn = perform_fn or runner.perform
    t0 = time.monotonic()
    models = []

    def hear(model):
        models.append(model)
        env = transcribe_fn(wav, model)
        if not env.get("ok"):
            raise RuntimeError((env.get("error") or {}).get("detail", "transcription failed"))
        p = env["payload"]
        if p["status"] == "no_clear_speech":
            return "", "", False
        return p["raw_transcript"], p["formatted_transcript"], bool(p["unclear_spans"])

    def decide(heard, formatted):
        denv = cog_core.invoke({"text": heard, "formatted_text": formatted, "state": state})
        if not denv.get("ok"):
            raise ValueError(denv["error"]["detail"])
        return denv

    try:
        heard, formatted, unsure = hear(ACCURATE if state == "dictating" else FAST)
        decision_env = decide(heard, formatted)
        short = len(task_logic.MARKER_RE.sub(" ", heard).split()) <= RETRY_MAX_WORDS
        if (state != "dictating" and unsure and short
                and decision_env["payload"]["action"] is None):
            heard, formatted, unsure = hear(ACCURATE)          # listen again, carefully
            decision_env = decide(heard, formatted)
    except RuntimeError as e:
        return {"ok": False, "stage": "transcribe", "detail": str(e)}
    except ValueError as e:
        return {"ok": False, "stage": "decide", "detail": str(e)}
    t1 = time.monotonic()
    d = decision_env["payload"]
    performed = None
    if d["action"] and d["action"]["kind"] in ("launch_app", "chrome", "open_url"):
        performed = perform_fn(d["action"])
    t2 = time.monotonic()
    return {"ok": True, "heard": heard, "formatted": formatted, "decision": d,
            "performed": performed, "problems": decision_env["problems"],
            "models": models,
            "timing": {"transcribe_s": round(t1 - t0, 2),
                       "decide_and_act_s": round(t2 - t1, 2)}}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            return self._send(200, (ROOT / "app" / "index.html").read_bytes(),
                              "text/html; charset=utf-8")
        if path == "/api/health":
            try:
                with urllib.request.urlopen(TRANSCRIBER + "/health", timeout=5) as r:
                    h = json.load(r)
            except urllib.error.HTTPError as e:
                h = json.loads(e.read() or b"{}")
            except Exception:
                h = {"ok": False, "detail": "transcriber API is not running"}
            ready = bool(h.get("ok")) and (h.get("models") or {}).get("base", False)
            return self._send(200, {"ok": ready, "transcriber": h,
                                    "commands": task_logic.command_list(),
                                    "dry_run": os.environ.get("VOICE_CONTROL_DRY_RUN") == "1"})
        self._send(404, {"error": "not-found"})

    def do_POST(self):
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != "/api/utterance":
            return self._send(404, {"error": "not-found"})
        state = (urllib.parse.parse_qs(parts.query).get("state") or ["awake"])[0]
        if state not in task_logic.STATES:
            return self._send(400, {"ok": False, "detail": "bad state"})
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_CLIP:
            return self._send(413 if length else 400, {"ok": False, "detail": "clip empty or too long"})
        wav = self.rfile.read(length)
        try:
            reply = handle_utterance(wav, state)
        except urllib.error.HTTPError as e:
            reply = {"ok": False, "stage": "transcribe",
                     "detail": "transcriber busy" if e.code == 429 else f"transcriber HTTP {e.code}"}
        except Exception as e:
            reply = {"ok": False, "stage": "transcribe",
                     "detail": f"transcriber unreachable ({type(e).__name__})"}
        finally:
            wav = None
        self._send(200, reply)

    def log_message(self, fmt, *a):
        pass


def main():
    print(f"Voice Control page: http://{HOST}:{PORT}/  (transcriber: {TRANSCRIBER}"
          f"{', DRY RUN' if os.environ.get('VOICE_CONTROL_DRY_RUN') == '1' else ''})", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
