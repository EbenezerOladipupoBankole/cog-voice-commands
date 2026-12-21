---
type: cog [0.1]
name: cog-voice-commands
description: "Code Cog. Matches a short spoken command against a fixed list and returns the one allowed desktop action, or none; it never runs anything itself. No model in the loop; what it reaches outside the run is declared in the manifest."
version: "0.1.0"
license: Apache-2.0
publisher: OpenTeams
manifest: pixi.toml
manifest_schema: openteams/cog-manifest [0.1]
---

# Voice Commands

## Purpose

The decision step of **Voice Control**, a Dragon-style command mode: you
say “wake up”, then “open WhatsApp”, “open a new tab”, “search for …”, and
your computer does it; “go to sleep” or “mute” makes it ignore you; “wake
up”, “microphone on” or “unmute” brings it back.

This Cog takes **one short utterance as text** (from
[cog-voice-transcriber](../cog-voice-transcriber)) and the listener's
current state, and returns **one decision**: which command from a fixed
list it was, the action that command stands for, and the next state — or
no action and why. It **decides only**: it runs nothing, opens nothing and
reaches nothing outside the run (`reaches = []`).

## Why a code Cog, and why its own boundary

- **Explicit rules, no model.** Matching is anchored phrase patterns plus a
  small, bounded fuzzy match on app and site names (difflib, cutoff 0.8),
  so “open what's app” still works but ordinary talk does not trigger
  anything. The speech model lives in the transcriber; interpretation
  stops at this fixed list.
- **A distinct unit of work with its own Gate.** “Should this utterance
  cause an action on my computer?” is exactly the question that deserves
  independent checks. Keeping it apart from transcription (which must
  never act) and from the runner (which acts) gives each its own contract.
- **Reuse.** Any listener — this page, a hotkey tool, an Op — can ask the
  same question through the same interface.

## States

| State | Microphone | Acted on |
|---|---|---|
| **awake** | on | every command on the list |
| **asleep** (“go to sleep”) | on, ignoring you | only “wake up”, “microphone on”, “unmute” |
| **muted** (“microphone off” / “mute”) | on, ignoring you | only “microphone on”, “unmute”, “wake up” |
| **dictating** (“start dictation”) | on | speech becomes text; only “stop dictation”, “go to sleep”, “microphone off” are commands |
| **off** (the page's button only) | off | nothing; the button turns it back on |

“Microphone off” by voice **mutes** rather than switching the microphone
off: a microphone that is really off could never hear “microphone on”.
Switching it off completely is the button's job, and browsers also need
one click before a page may start the microphone at all.

The page goes to sleep by itself after 2 minutes awake without a command.

## Commands

- **Listening:** wake up · go to sleep / stop listening · microphone off /
  mute · microphone on / unmute · start dictation · stop dictation · what
  can I say

The same phrase said twice (“Go to sleep. Go to sleep.”) counts once.
- **Apps:** open WhatsApp · Chrome · Notepad · File Explorer · Calculator
- **Chrome and the web:** open a new tab · open a new window · open an
  incognito window · open YouTube / Gmail / Google Drive / Google Docs /
  Google Maps / GitHub / LinkedIn / WhatsApp Web / Wikipedia · go to
  *example.com* (also “example dot com”) · search for … / google … /
  look up …

Leading “please / can you / hey” and trailing “please / now / thanks” are
ignored.

## Rules that keep it safe

- **Unclear never acts.** If the text carries an `[unclear …]` marker while
  awake, nothing happens (“didn't catch all of that”).
- **Not on the list, nothing happens.** No spoken words ever become a
  program or a shell command. The only free text that reaches an action is
  a search query (URL-encoded into a fixed Google address) and a web
  address (must match a strict host-name pattern; https only).
- **Talk is not a command.** Utterances over 12 words are never commands.
- **Asleep or muted means resting.** Only a wake command is acted on.

`check_output` (the Cog's own contract checks, reported in `problems`):
nothing but a wake command acted on while asleep or muted; nothing acted on with an
unclear marker while awake; every web address https with a plain host and
no credentials; every app on the list; the state changes only through a
state command.

## Input and output

- **Input** (`context/input-schema.json`): `text` (raw transcript),
  optional `formatted_text` (used as the dictated text), `state`.
- **Output** (`context/output-schema.json`): `heard`, `normalized`,
  `matched`, `command`, `action` {`kind`, `target`, `url`, `label`} or
  null, `next_state`, `reason`.

## The rest of Voice Control (outside this Cog's boundary)

- `desktop/runner.py` — performs ONE decided action on Windows (from WSL
  via /mnt/c, or natively). It checks every action again against its own
  fixed list before acting, never uses a shell with spoken text, and
  refuses anything else (tested with powershell, `file://`, `http://`,
  credentials, Chrome flags smuggled into an address, `javascript:` …).
  `VOICE_CONTROL_DRY_RUN=1` records instead of opening.
- `app/serve_app.py` + `app/index.html` — the local page
  (http://127.0.0.1:8098, loopback only): microphone, voice-activity
  detection, state, recent log, dictation box, help.
- **Hearing:** commands go to the transcriber's fast `base` model first
  (~1 s). Only if `base` is unsure (an `[unclear]` marker in an utterance
  of 8 words or fewer) is the same clip heard again with `small` (~3–4 s).
  Dictation always uses `small`.

**Honesty note:** the runner runs as you, with your permissions. Its list
is a discipline checked by its own code and tests, not an enforced sandbox.

## Not in this version

Sending messages (WhatsApp has no safe way for a program to send them),
closing apps or tabs, going back, typing into other programs, wake-word
detection without the transcriber. Each needs its own safeguards.

## Using it

```bash
pixi run app            # starts the page (+ the transcriber API if needed)
                        # then open http://127.0.0.1:8098
VOICE_CONTROL_DRY_RUN=1 pixi run app      # shows what it would open, opens nothing

pixi run run -- --bundle examples/sample-bundle.json   # one decision, as JSON
pixi run test                                          # deterministic suite
pixi run make-testset && pixi run testset              # spoken clips, dry run
```

Local only: the actions happen on the computer it runs on, so it is not
meant for PowerShift Tapas.

## Where the machinery came from

`src/cog_core.py` and `src/cog_cli.py` are shared cog-smith code-cog
machinery — not edited here; `smith check` verifies them. This Cog's own
code is `src/task_logic.py`; `desktop/`, `app/` and `tools/` are the
surrounding application.
