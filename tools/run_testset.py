"""Run the command test set end to end, in DRY RUN (nothing is opened):
clip -> transcriber API (base model, 127.0.0.1:8095) -> this Cog -> runner.

    pixi run testset          # needs the transcriber API: pixi run serve there

Reports, per clip: what was heard, the command decided, pass/fail, and the
time taken (transcribe + decide).
"""
import json
import os
import sys
import time
from pathlib import Path

os.environ["VOICE_CONTROL_DRY_RUN"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import serve_app  # noqa: E402

SPEC = ROOT / "testset" / "commands.json"
AUDIO = ROOT / "testset" / "audio"


def main():
    spec = json.loads(SPEC.read_text())
    try:
        w = open(AUDIO / "wake_up.wav", "rb").read()
        serve_app.transcribe(w, "base"); serve_app.transcribe(w, "small")  # warm up
    except FileNotFoundError:
        sys.exit("run `pixi run make-testset` first")
    except Exception as e:
        sys.exit(f"transcriber API not reachable at {serve_app.TRANSCRIBER} ({e}); "
                 "start it with `pixi run serve` in cog-voice-transcriber")
    rows = []
    for clip in spec["clips"]:
        wav = (AUDIO / f"{clip['id']}.wav").read_bytes()
        t = time.monotonic()
        r = serve_app.handle_utterance(wav, clip["state"])
        took = time.monotonic() - t
        got = r["decision"]["command"] if r.get("ok") else f"ERROR {r.get('detail')}"
        if clip["expect"] is None:
            ok = r.get("ok") and r["decision"]["action"] is None
        else:
            ok = got == clip["expect"]
        performed = (r.get("performed") or {}).get("detail", "")
        rows.append((clip["id"], clip["state"], "PASS" if ok else "FAIL", f"{took:4.2f}",
                     "+".join(r.get("models") or []),
                     (r.get("heard") or "")[:46], str(got if got else "-"), performed))
    head = ("clip", "state", "result", "s", "model", "heard", "decided", "runner (dry run)")
    w = [max(len(str(x[i])) for x in rows + [head]) for i in range(len(head))]
    for row in [head] + rows:
        print("  ".join(str(c).ljust(n) for c, n in zip(row, w)).rstrip())
    passed = sum(r[2] == "PASS" for r in rows)
    times = [float(r[3]) for r in rows]
    print(f"\n{passed}/{len(rows)} passed; time per clip {min(times):.2f}–{max(times):.2f} s "
          f"(median {sorted(times)[len(times) // 2]:.2f} s)")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
