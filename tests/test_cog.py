"""Deterministic suite for cog-voice-commands (kind: code).

No model, no network, nothing opened: the runner is exercised in dry-run
mode and through its argv builder only. Runs under cog-smith's interpreter
(`smith check --tests`) as well as the Cog's own.
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "desktop"))
sys.path.insert(0, str(ROOT / "app"))

import cog_core     # noqa: E402
import task_logic   # noqa: E402
import runner       # noqa: E402
from task_logic import decide  # noqa: E402


def cmd(text, state="awake"):
    return decide(text, state)["command"]


class TestManifest(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(cog_core.MANIFEST["kind"], "code")
        self.assertEqual(cog_core.MANIFEST.get("requires") or [], [])
        self.assertEqual(cog_core.MANIFEST.get("reaches"), [])

    def test_prohibitions(self):
        for p in ("run_unlisted_actions", "run_spoken_text_as_command",
                  "send_messages", "store_audio"):
            self.assertIn(p, cog_core.MANIFEST["prohibits"])

    def test_interface_tasks_exist_in_pixi(self):
        pixi = (ROOT / "pixi.toml").read_text()
        for i in cog_core.MANIFEST["interfaces"]:
            self.assertIn(f"\n{i['task']} = ", "\n" + pixi)

    def test_exactly_one_default_interface(self):
        self.assertEqual(sum(bool(i.get("default")) for i in cog_core.MANIFEST["interfaces"]), 1)

    def test_sample_bundle(self):
        env = cog_core.invoke(json.loads((ROOT / "examples" / "sample-bundle.json").read_text()))
        self.assertTrue(env["ok"], env)
        self.assertEqual(env["problems"], [])
        self.assertEqual(env["payload"]["command"], "open_app:whatsapp")
        self.assertNotIn("model", env["binding"])


class TestStates(unittest.TestCase):
    def test_wake_up_wakes(self):
        d = decide("Wake up.", "asleep")
        self.assertEqual((d["command"], d["next_state"]), ("wake_up", "awake"))

    def test_asleep_ignores_everything_else(self):
        for text in ("Open WhatsApp.", "Search for cats", "go to sleep",
                     "start dictation", "microphone off", "hello there"):
            with self.subTest(text=text):
                d = decide(text, "asleep")
                self.assertFalse(d["matched"])
                self.assertIsNone(d["action"])
                self.assertEqual(d["next_state"], "asleep")

    def test_sleep_and_mic_off(self):
        self.assertEqual(decide("Go to sleep.", "awake")["next_state"], "asleep")
        self.assertEqual(decide("Stop listening", "awake")["next_state"], "asleep")
        for t in ("Microphone off.", "mic off", "Turn off the microphone", "Mute."):
            self.assertEqual(decide(t, "awake")["next_state"], "muted", t)

    def test_voice_can_unmute(self):
        for t in ("Microphone on.", "mic on", "Unmute.", "Turn on the microphone",
                  "unmute the microphone", "Wake up."):
            with self.subTest(text=t):
                d = decide(t, "muted")
                self.assertEqual(d["next_state"], "awake")
                self.assertTrue(d["matched"])

    def test_muted_ignores_everything_else(self):
        for t in ("Open WhatsApp.", "search for cats", "go to sleep", "start dictation"):
            with self.subTest(text=t):
                d = decide(t, "muted")
                self.assertIsNone(d["action"])
                self.assertEqual(d["next_state"], "muted")

    def test_microphone_on_also_wakes_from_sleep(self):
        self.assertEqual(decide("Microphone on.", "asleep")["next_state"], "awake")

    def test_microphone_on_while_awake_changes_nothing(self):
        d = decide("Microphone on.", "awake")
        self.assertIsNone(d["action"])
        self.assertEqual(d["next_state"], "awake")

    def test_a_repeated_phrase_counts_once(self):
        # seen live: "Good sleep. Good sleep."
        self.assertEqual(decide("Go to sleep. Go to sleep.", "awake")["next_state"], "asleep")
        self.assertEqual(decide("Good sleep. Good sleep.", "awake")["next_state"], "asleep")
        self.assertEqual(decide("Wake up! Wake up!", "asleep")["next_state"], "awake")
        self.assertIsNone(decide("Open WhatsApp. Go to sleep.", "awake")["action"])

    def test_dictation_mode(self):
        self.assertEqual(decide("Start dictation.", "awake")["next_state"], "dictating")
        d = decide("Dear team comma see you Friday full stop", "dictating",
                   formatted_text="Dear team, see you Friday.")
        self.assertEqual(d["action"]["kind"], "dictation_text")
        self.assertEqual(d["action"]["label"], "Dear team, see you Friday.")
        self.assertEqual(d["next_state"], "dictating")
        # commands are NOT acted on while dictating — they are text
        self.assertEqual(decide("open whatsapp", "dictating")["action"]["kind"], "dictation_text")
        self.assertEqual(decide("Stop dictation.", "dictating")["next_state"], "awake")
        self.assertEqual(decide("Go to sleep.", "dictating")["next_state"], "asleep")
        self.assertEqual(decide("Mute.", "dictating")["next_state"], "muted")

    def test_already_awake(self):
        d = decide("wake up", "awake")
        self.assertIsNone(d["action"])
        self.assertEqual(d["next_state"], "awake")


class TestCommands(unittest.TestCase):
    def test_apps(self):
        cases = {"Open WhatsApp.": "whatsapp", "open what's app please": "whatsapp",
                 "Can you open WhatsApp": "whatsapp", "Launch Chrome": "chrome",
                 "open google chrome": "chrome", "Open Notepad": "notepad",
                 "open note pad": "notepad", "Open file explorer": "file_explorer",
                 "open my files": "file_explorer", "Open the calculator": "calculator",
                 "start calculator": "calculator", "open whatsap": "whatsapp"}
        for text, app in cases.items():
            with self.subTest(text=text):
                self.assertEqual(cmd(text), f"open_app:{app}")

    def test_chrome(self):
        for t in ("Open a new tab.", "New tab", "open a chrome tab", "Open a new Chrome tab",
                  "open a new tab in chrome", "open new tab in google chrome"):
            self.assertEqual(cmd(t), "chrome_new_tab", t)
        for t in ("Open a new window", "new chrome window"):
            self.assertEqual(cmd(t), "chrome_new_window", t)
        for t in ("Open an incognito window", "open a private tab", "incognito"):
            self.assertEqual(cmd(t), "chrome_incognito", t)

    def test_sites(self):
        d = decide("Open YouTube.", "awake")
        self.assertEqual((d["command"], d["action"]["url"]),
                         ("open_site:youtube", "https://www.youtube.com/"))
        self.assertEqual(cmd("go to gmail"), "open_site:gmail")
        self.assertEqual(cmd("open whatsapp web"), "open_site:whatsapp web")
        self.assertEqual(cmd("open youtub"), "open_site:youtube")
        self.assertEqual(cmd("open google"), "open_site:google")

    def test_domains(self):
        self.assertEqual(decide("go to github dot com", "awake")["action"]["url"], "https://github.com/")
        self.assertEqual(decide("Go to bbc.co.uk.", "awake")["action"]["url"], "https://bbc.co.uk/")

    def test_search(self):
        d = decide("Search for bicycle repair near me.", "awake")
        self.assertEqual(d["action"]["url"],
                         "https://www.google.com/search?q=bicycle+repair+near+me")
        self.assertEqual(cmd("Google jollof rice recipe"), "search")
        self.assertEqual(cmd("look up the weather in Lagos"), "search")

    def test_search_text_cannot_escape_the_address(self):
        d = decide("search for a&b=c \"quoted\" & del /q", "awake")
        url = d["action"]["url"]
        self.assertTrue(url.startswith("https://www.google.com/search?q="))
        self.assertNotIn(" ", url)
        self.assertNotIn("&b=", url)
        self.assertTrue(runner.safe_url(url))

    def test_help(self):
        self.assertEqual(decide("What can I say?", "awake")["action"]["kind"], "help")


class TestNothingHappens(unittest.TestCase):
    def test_ordinary_talk(self):
        for t in ("I think we should open the window a bit later.", "Open the window.",
                  "The tab at the restaurant was huge", "let's go to the market",
                  "what's up", "I'll message you tomorrow", "open sesame",
                  "delete all my files", "shut down the computer", "run rm -rf"):
            with self.subTest(text=t):
                d = decide(t, "awake")
                self.assertIsNone(d["action"], d)

    def test_unclear_never_acts(self):
        d = decide("Open [unclear 0:00\u20130:01].", "awake")
        self.assertIsNone(d["action"])
        self.assertIn("didn\u2019t catch", d["reason"])
        self.assertIsNone(decide("[unclear 0:00\u20130:01] WhatsApp", "awake")["action"])

    def test_long_sentences_are_not_commands(self):
        d = decide("open whatsapp " + "and then I was thinking " * 4, "awake")
        self.assertIsNone(d["action"])

    def test_empty(self):
        self.assertIsNone(decide("", "awake")["action"])
        self.assertIsNone(decide("", "dictating")["action"])


class TestContractChecks(unittest.TestCase):
    def payload(self, text="Open YouTube", state="awake"):
        return cog_core.invoke({"text": text, "state": state})["payload"]

    def checks(self, p):
        return [x["check"] for x in task_logic.check_output(p, {})]

    def test_clean(self):
        self.assertEqual(self.checks(self.payload()), [])

    def test_unsafe_url_is_caught(self):
        p = self.payload()
        p["action"]["url"] = "https://user:pw@evil.example.com/"
        self.assertIn("url", self.checks(p))

    def test_acting_while_asleep_is_caught(self):
        p = self.payload()
        p["state_before"] = "asleep"
        self.assertIn("asleep", self.checks(p))

    def test_state_change_without_state_command_is_caught(self):
        p = self.payload()
        p["next_state"] = "off"
        self.assertIn("state", self.checks(p))

    def test_schema_rejects_unknown_state(self):
        env = cog_core.invoke({"text": "x", "state": "sleepwalking"})
        self.assertFalse(env["ok"])
        self.assertEqual(env["error"]["code"], "invalid-input")


class TestRunner(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"VOICE_CONTROL_DRY_RUN": "1",
                                         "VOICE_CONTROL_CHROME": __file__})
        p.start()
        self.addCleanup(p.stop)
        runner.DRY_RUN_LOG.clear()
        real = subprocess.Popen

        def no_popen(*a, **k):
            raise AssertionError("dry run must not start a program")
        q = mock.patch.object(subprocess, "Popen", no_popen)
        q.start()
        self.addCleanup(q.stop)

    def test_every_decided_action_is_runnable(self):
        for text in ("open whatsapp", "open chrome", "open notepad", "open file explorer",
                     "open calculator", "open a new tab", "open a new window",
                     "open an incognito window", "open youtube", "go to github.com",
                     "search for cats"):
            with self.subTest(text=text):
                r = runner.perform(decide(text, "awake")["action"])
                self.assertTrue(r["done"], r)
        self.assertEqual(len(runner.DRY_RUN_LOG), 11)

    def test_whatsapp_uses_a_fixed_link(self):
        runner.perform({"kind": "launch_app", "target": "whatsapp", "label": "WhatsApp"})
        self.assertEqual(runner.DRY_RUN_LOG[-1][-4:], ["/c", "start", "", "whatsapp:"])

    def test_urls_go_to_chrome_as_one_argument(self):
        runner.perform({"kind": "open_url", "url": "https://www.google.com/search?q=a+b", "label": "x"})
        self.assertEqual(runner.DRY_RUN_LOG[-1], [__file__, "https://www.google.com/search?q=a+b"])

    def test_runner_refuses_what_is_not_on_its_list(self):
        bad = [
            {"kind": "launch_app", "target": "powershell"},
            {"kind": "launch_app", "target": "cmd /c del"},
            {"kind": "chrome", "target": "--remote-debugging-port=9222"},
            {"kind": "open_url", "url": "http://example.com/"},
            {"kind": "open_url", "url": "file:///C:/Windows/System32"},
            {"kind": "open_url", "url": "https://user:pw@example.com/"},
            {"kind": "open_url", "url": "https://example.com/ --incognito"},
            {"kind": "open_url", "url": "https://localhost:8080/"},
            {"kind": "open_url", "url": "javascript:alert(1)"},
            {"kind": "shell", "target": "anything"},
            None,
        ]
        for action in bad:
            with self.subTest(action=action):
                self.assertFalse(runner.perform(action)["done"])
        self.assertEqual(runner.DRY_RUN_LOG, [])

    def test_state_actions_are_not_performed_by_the_runner(self):
        self.assertFalse(runner.perform(decide("go to sleep", "awake")["action"])["done"])


class TestPipeline(unittest.TestCase):
    """app/serve_app.handle_utterance with a stub transcriber and runner."""

    def setUp(self):
        import serve_app
        self.app = serve_app
        self.performed = []

    def reply(self, raw, state="awake", status="transcribed", formatted=None, careful=None):
        """`raw` is what base hears; `careful` (if given) what small hears."""
        def fake_transcribe(wav, model):
            text = careful if (model == "small" and careful is not None) else raw
            return {"ok": True, "payload": {
                "status": status, "raw_transcript": text,
                "formatted_transcript": formatted or text,
                "unclear_spans": [1] if "[unclear" in text else []}}

        def fake_perform(action):
            self.performed.append(action)
            return {"done": True, "detail": "ok"}
        return self.app.handle_utterance(b"RIFF", state, fake_transcribe, fake_perform)

    def test_command_is_performed(self):
        r = self.reply("Open WhatsApp.")
        self.assertEqual(r["decision"]["command"], "open_app:whatsapp")
        self.assertEqual(len(self.performed), 1)

    def test_asleep_performs_nothing(self):
        self.reply("Open WhatsApp.", state="asleep")
        self.assertEqual(self.performed, [])

    def test_no_clear_speech_performs_nothing(self):
        r = self.reply("[unclear 0:00\u20130:02]", status="no_clear_speech")
        self.assertEqual(self.performed, [])
        self.assertIsNone(r["decision"]["action"])

    def test_state_changes_are_not_sent_to_the_runner(self):
        r = self.reply("Go to sleep.")
        self.assertEqual(r["decision"]["next_state"], "asleep")
        self.assertEqual(self.performed, [])

    def test_dictation_uses_the_formatted_text(self):
        r = self.reply("hello comma world", state="dictating", formatted="Hello, world")
        self.assertEqual(r["decision"]["action"]["label"], "Hello, world")
        self.assertEqual(self.performed, [])

    def test_an_unsure_command_is_heard_again_with_small(self):
        r = self.reply("Open [unclear 0:00\u20130:01] new Chrome tab.",
                       careful="Open a new Chrome tab.")
        self.assertEqual(r["models"], ["base", "small"])
        self.assertEqual(r["decision"]["command"], "chrome_new_tab")
        self.assertEqual(len(self.performed), 1)

    def test_a_clear_command_is_heard_once(self):
        r = self.reply("Open WhatsApp.", careful="SHOULD NOT BE USED")
        self.assertEqual(r["models"], ["base"])

    def test_still_unclear_after_retry_does_nothing(self):
        r = self.reply("[unclear 0:00\u20130:01] WhatsApp.",
                       careful="[unclear 0:00\u20130:01] WhatsApp.")
        self.assertEqual(r["models"], ["base", "small"])
        self.assertEqual(self.performed, [])

    def test_clear_talk_is_not_heard_again(self):
        r = self.reply("I think we should open the window later.")
        self.assertEqual(r["models"], ["base"])

    def test_dictation_uses_small_once(self):
        r = self.reply("hello", state="dictating")
        self.assertEqual(r["models"], ["small"])

    def test_transcriber_failure_is_reported(self):
        r = self.app.handle_utterance(b"x", "awake",
                                      lambda w, s: {"ok": False, "error": {"detail": "boom"}})
        self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()
