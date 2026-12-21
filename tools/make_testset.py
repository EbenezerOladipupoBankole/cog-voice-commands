"""Generate the command test-set clips from testset/commands.json.

    pixi run make-testset

espeak-ng speaks each invented phrase (system espeak-ng, or the copy
unpacked without sudo in ../cog-voice-transcriber/.tools). Noise is
synthetic and seeded. Writes testset/audio/ (gitignored). Stdlib only.
"""
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "testset" / "commands.json"
OUT = ROOT / "testset" / "audio"
LOCAL = Path(os.environ.get("VOICE_CONTROL_TRANSCRIBER_DIR")
             or ROOT.parent / "cog-voice-transcriber") / ".tools" / "root"
LIB = LOCAL / "usr" / "lib" / "x86_64-linux-gnu"


def espeak():
    exe = shutil.which("espeak-ng")
    if exe:
        return exe, None
    local = LOCAL / "usr" / "bin" / "espeak-ng"
    if local.exists():
        return str(local), dict(os.environ, ESPEAK_DATA_PATH=str(LIB),
                                LD_LIBRARY_PATH=f"{LIB}:{LIB / 'pulseaudio'}")
    sys.exit("make_testset: espeak-ng not found")


def speak(text, voice, wpm):
    exe, env = espeak()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "s.wav"
        subprocess.run([exe, "-v", voice, "-s", str(wpm), "-w", str(out), text],
                       check=True, env=env)
        with wave.open(str(out)) as w:
            rate = w.getframerate()
            pcm = list(struct.unpack(f"<{w.getnframes()}h", w.readframes(w.getnframes())))
    return rate, pcm


def main():
    spec = json.loads(SPEC.read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    for i, clip in enumerate(spec["clips"]):
        rng = random.Random(100 + i)
        if clip["say"]:
            rate, pcm = speak(clip["say"], spec["voice"], spec["rate_wpm"])
        else:
            rate, pcm = 22050, [0] * (22050 * 2)
        pad = [0] * int(rate * 0.4)
        pcm = pad + pcm + pad
        if clip.get("snr_db") is not None:
            sig = (sum(x * x for x in pcm) / len(pcm)) ** 0.5
            sd = sig / (10 ** (clip["snr_db"] / 20))
            pcm = [x + rng.gauss(0, sd) for x in pcm]
        elif not clip["say"]:
            pcm = [rng.gauss(0, 30) for _ in pcm]          # near-silent room noise
        pcm = [max(-32768, min(32767, int(x))) for x in pcm]
        path = OUT / f"{clip['id']}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
            w.writeframes(struct.pack(f"<{len(pcm)}h", *pcm))
        print(f"{clip['id']:<16} {len(pcm) / rate:4.1f} s  {clip['say']!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
