"""Start Voice Control: the transcriber's API (if it is not already running)
and this app's page server. Stops what it started when either exits or on
Ctrl+C.

    pixi run app

Settings (environment, all optional):
  VOICE_CONTROL_TRANSCRIBER_DIR  the cog-voice-transcriber folder
                                 (default: ../cog-voice-transcriber)
  VOICE_CONTROL_DRY_RUN=1        show what would be opened, open nothing
"""
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRANSCRIBER_DIR = Path(os.environ.get("VOICE_CONTROL_TRANSCRIBER_DIR")
                       or ROOT.parent / "cog-voice-transcriber").resolve()
TRANSCRIBER = "http://127.0.0.1:8095"


def transcriber_up():
    try:
        with urllib.request.urlopen(TRANSCRIBER + "/health", timeout=2):
            return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def main():
    procs = []

    def stop(*_):
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()

    signal.signal(signal.SIGTERM, lambda *a: (stop(), sys.exit(0)))

    if transcriber_up():
        print("voice-control: using the transcriber API already running on :8095", flush=True)
    else:
        if not (TRANSCRIBER_DIR / "pixi.toml").exists():
            sys.exit(f"voice-control: transcriber not found at {TRANSCRIBER_DIR} "
                     "(set VOICE_CONTROL_TRANSCRIBER_DIR)")
        print(f"voice-control: starting the transcriber API from {TRANSCRIBER_DIR}", flush=True)
        procs.append(subprocess.Popen(
            ["pixi", "run", "--manifest-path", str(TRANSCRIBER_DIR / "pixi.toml"), "serve"],
            cwd=TRANSCRIBER_DIR))
        for _ in range(120):
            if transcriber_up() or procs[0].poll() is not None:
                break
            time.sleep(1)
        if not transcriber_up():
            stop()
            sys.exit("voice-control: the transcriber API did not start")

    procs.append(subprocess.Popen([sys.executable, str(ROOT / "app" / "serve_app.py")], cwd=ROOT))
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    print("voice-control: stopping", flush=True)
    stop()


if __name__ == "__main__":
    main()
