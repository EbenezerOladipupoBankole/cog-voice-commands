# Voice Commands

Dragon-style voice control for your desktop. Say **“wake up”**, then
**“open WhatsApp”**, **“open a new tab”** or **“search for …”**, and your
computer does it. Say **“go to sleep”** or **“mute”** to make it ignore
you, and **“wake up”**, **“microphone on”** or **“unmute”** to bring it
back.

Only commands on a fixed list are ever acted on. Anything unclear, or not
on the list, does nothing.

## How it works

```
microphone (browser page) → short clip
  → cog-voice-transcriber (speech to text, runs locally)
  → this cog: which command on the list was it? (decides only)
  → local runner: opens that one app or page on Windows
```

- **This cog** (`src/task_logic.py`) is a cog-smith *code* cog. It matches
  the text against the command list and returns one decision. It runs
  nothing itself.
- **The runner** (`desktop/runner.py`) performs the decided action, after
  checking it again against its own list. Spoken words never become a
  program or a shell command.
- **The page** (`app/`) listens, shows the state and what it heard, and has
  a dictation box.

## What you can say

| | |
|---|---|
| Listening | wake up · go to sleep · microphone off / mute · microphone on / unmute · start dictation · stop dictation · what can I say |
| Apps | open WhatsApp · Chrome · Notepad · File Explorer · Calculator |
| Chrome and the web | open a new tab · open a new window · open an incognito window · open YouTube / Gmail / GitHub / … · go to example.com · search for … |

It goes back to sleep by itself after 2 minutes without a command.

“Microphone off” by voice **mutes**: the microphone keeps listening, but
only for “microphone on” / “unmute”. To switch it off completely, use the
page's button. Browsers need one click before a page can start the
microphone, so the first start is always the button.

## Requirements

- Windows with WSL (Ubuntu), or Windows itself, with Chrome installed
- [pixi](https://pixi.sh)
- [cog-voice-transcriber](https://github.com/EbenezerOladipupoBankole/cog-voice-transcriber)
  cloned **next to this folder** (it does the speech-to-text), with its
  model weights fetched once:

  ```bash
  cd ../cog-voice-transcriber
  pixi install
  pixi run fetch-model -- --size all
  ```

## Run it

```bash
pixi install
pixi run app
```

Then open **http://127.0.0.1:8098** in Chrome or Edge, click
**Turn microphone on**, and allow the microphone.

`pixi run app` also starts the transcriber if it is not already running.
To try it without opening anything, use dry-run mode:

```bash
VOICE_CONTROL_DRY_RUN=1 pixi run app
```

## Speed

About 1 second per command when the fast speech model hears it clearly.
When it is unsure of a word, the same clip is heard again with a more
accurate model (about 4–5 seconds), because an unclear word is never acted
on.

## Privacy

Everything runs on your own computer. Audio is held in memory for one
command and then dropped; nothing is saved, logged or sent anywhere. The
page listens only on 127.0.0.1.

## Tests

```bash
pixi run test                              # 47 unit tests, no model needed
pixi run make-testset && pixi run testset  # spoken test clips, dry run
```

The spoken test clips are invented phrases generated with espeak-ng
(synthetic speech, no real person's voice).

## Not in this version

Sending messages, closing apps or tabs, going back, typing into other
programs.

More detail on the rules, states and safety checks: [COG.md](COG.md).

## License

Apache-2.0. See [LICENSING.md](LICENSING.md).
