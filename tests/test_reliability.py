"""Сейвы, протокол reply.md, заметки с версиями (перенесено с сайта DnD local на SQLite).
Run: python -m unittest discover -s tests -v. Всё во временной папке — реальные кампании не трогаются."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch, Mock

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import game as app  # noqa: E402
from dndapp.store import Store  # noqa: E402

REAL_WRITE_TURN = app.write_turn_file


class ShutdownTests(unittest.TestCase):
    def test_shutdown_waits_for_reply_watcher_before_final_export(self):
        with tempfile.TemporaryDirectory() as root:
            web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
            entered = threading.Event()
            output = StringIO()

            def process_reply(_signature):
                entered.set()
                if not app._stopping.wait(5):
                    return "failed", ""
                with app.lock:
                    app.board_public()  # Real SQLite read from the watcher during shutdown.
                    app.add_message("gm", "Последний синтетический ответ")
                return "published", ""

            with patch.object(app, "process_reply_file", side_effect=process_reply), redirect_stdout(output):
                app.start(root, web)
                try:
                    workers = app._background[:]
                    with open(app.REPLY_FILE, "w", encoding="utf-8") as f:
                        f.write("synthetic")
                    os.utime(app.REPLY_FILE, (time.time() - 3, time.time() - 3))
                    self.assertTrue(entered.wait(5))
                    app.shutdown()
                    self.assertTrue(all(not worker.is_alive() for worker in workers))
                    self.assertIsNone(app.store)
                    with open(os.path.join(app.cdir(), "session.json"), encoding="utf-8") as f:
                        self.assertEqual(json.load(f)["messages"][-1]["text"],
                                         "Последний синтетический ответ")
                finally:
                    app.shutdown()
            self.assertNotIn("Cannot operate on a closed database", output.getvalue())


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        self.camp = os.path.join(root, "campaigns", "Тест кампания")
        os.makedirs(self.camp)
        with open(os.path.join(root, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Тест кампания", "host_key": "k"}, f, ensure_ascii=False)
        app.configure(root, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
        self.addCleanup(app.store.close)
        values = {
            "players": {"host-token": {"id": "h", "name": "Хост", "host": True},
                        "p-token": {"id": "p", "name": "Игрок", "host": False},
                        "q-token": {"id": "q", "name": "Второй", "host": False}},
            "state": app.new_state(), "busy": {"api": False},
            "blocked_saves": set(),
            "config": {"host_key": "k", "mode": "manual", "api_key": "", "model": "t", "system": "",
                       "campaign": "Тест кампания"},
            "write_turn_file": Mock(), "broadcast_state": Mock(), "send_all": Mock(), "write_status": Mock(),
        }
        for name, value in values.items():
            p = patch.object(app, name, value)
            p.start()
            self.addCleanup(p.stop)

    def sess(self, *suffix):
        return os.path.join(self.camp, "session.json" + "".join(suffix))

    def put(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()


class SaveTests(Base):
    def test_missing_session_is_new_game(self):
        self.assertIsNone(app.load_campaign("Тест кампания"))
        self.assertEqual(app.state["round"], 1)
        self.assertEqual(app.state["messages"], [])

    def test_corrupt_session_loads_backup_and_keeps_corrupt_copy(self):
        self.put(self.sess(), '{"round": 9, "mess')
        self.put(self.sess(".bak1"), "{broken")
        self.put(self.sess(".bak2"), json.dumps({"round": 7, "phase": "collect", "messages": [], "next_id": 5}))
        note = app.load_campaign("Тест кампания")
        self.assertEqual(app.state["round"], 7)
        self.assertIn("bak2", note)
        self.assertIn("bak2", app.state["gm_error"])
        corrupt = [f for f in os.listdir(self.camp) if ".corrupt-" in f]
        self.assertEqual(len(corrupt), 1)
        self.assertEqual(self.read(os.path.join(self.camp, corrupt[0])), '{"round": 9, "mess')

    def test_all_corrupt_refuses_and_touches_nothing(self):
        files = {self.sess(): "{x", self.sess(".bak1"): "[1,2]", self.sess(".bak2"): ""}
        for p, t in files.items():
            self.put(p, t)
        app.state.update(round=3)
        with self.assertRaises(app.SessionLoadError):
            app.load_campaign("Тест кампания")
        for p, t in files.items():
            self.assertEqual(self.read(p), t)
        self.assertEqual(sorted(os.listdir(self.camp)), sorted(os.path.basename(p) for p in files))
        self.assertEqual(app.state["round"], 3)          # текущая игра не тронута

    def test_campaign_api_reports_corrupt_save(self):
        other = os.path.join(app.CAMP, "Другая")
        os.makedirs(other)
        self.put(os.path.join(other, "session.json"), "{oops")
        with patch.object(app, "save_config", Mock()), self.assertRaises(app.ApiError) as err:
            app.handle_api("campaign", {"token": "host-token", "name": "Другая"})
        self.assertEqual(err.exception.code, 409)
        self.assertEqual(app.config["campaign"], "Тест кампания")
        self.assertEqual(self.read(os.path.join(other, "session.json")), "{oops")

    def test_interrupted_write_keeps_old_file(self):
        self.put(self.sess(), '{"round": 2}')
        with patch.object(app, "_replace", side_effect=OSError("диск отвалился")):
            with self.assertRaises(OSError):
                app.write_json(self.sess(), {"round": 99})
        self.assertEqual(json.loads(self.read(self.sess())), {"round": 2})
        self.assertFalse([f for f in os.listdir(self.camp) if f.endswith(".tmp")])

    def test_save_goes_to_sqlite_and_export_to_session_json(self):
        app.state.update(round=4)
        app.state["messages"].append({"id": 1, "kind": "ooc", "author": "x", "text": "привет", "round": 4})
        app.save()
        self.assertFalse(os.path.exists(self.sess()))        # каждый ход session.json больше не переписывается
        st = Store(os.path.join(self.tmp.name, "game.sqlite3"))
        self.addCleanup(st.close)
        self.assertEqual(st.load("Тест кампания")["round"], 4)
        app.export_session()
        self.assertEqual(json.loads(self.read(self.sess()))["messages"][0]["text"], "привет")

    def test_store_keeps_existing_campaign_over_session_json(self):
        app.state.update(round=8)
        app.save()
        self.put(self.sess(), json.dumps({"round": 2, "phase": "collect", "messages": []}))
        app.load_campaign("Тест кампания")
        self.assertEqual(app.state["round"], 8)              # база главнее экспорта

    def test_blocked_campaign_is_never_overwritten(self):
        self.put(self.sess(), "{x")
        app.blocked_saves.add("Тест кампания")
        app.save()
        self.assertEqual(self.read(self.sess()), "{x")
        with self.assertRaises(OSError):
            app.save(strict=True)


class ReplyTests(Base):
    def setUp(self):
        super().setUp()
        app.save()
        app.state.update(round=5, phase="gm", pending_turn="ХОД 5", next_id=10)
        self.notify = patch.object(app, "notify_host", Mock()).start()
        self.addCleanup(patch.stopall)

    def run_reply(self, text):
        self.put(app.REPLY_FILE, text)
        st = os.stat(app.REPLY_FILE)
        return app.process_reply_file((st.st_mtime_ns, st.st_size))

    def last(self):
        return json.loads(self.read(os.path.join(app.REPLIES, "last.json")))

    def test_header_matches_publishes_and_archives(self):
        res, _ = self.run_reply(app.reply_header() + "\nТекст мастера.\n")
        self.assertEqual(res, "published")
        gm = [m for m in app.state["messages"] if m["kind"] == "gm"]
        self.assertEqual(gm[-1]["text"], "Текст мастера.")         # заголовок вырезан
        self.assertEqual((app.state["round"], app.state["phase"]), (6, "collect"))
        self.assertFalse(os.path.exists(app.REPLY_FILE))
        arch = os.listdir(os.path.join(app.REPLIES, "archive", "Тест кампания"))
        self.assertTrue(arch[0].startswith("0005_"))
        self.assertEqual(self.last()["status"], "published")
        self.assertEqual(self.last()["answered_round"], 5)
        self.assertEqual(Store(os.path.join(self.tmp.name, "game.sqlite3")).load("Тест кампания")["round"], 6)

    def test_wrong_round_is_rejected(self):
        res, why = self.run_reply('<!-- dnd-reply campaign="Тест кампания" round="4" -->\nСтарый ответ')
        self.assertEqual(res, "rejected")
        self.assertIn("ход 4", why)
        self.assertEqual((app.state["round"], app.state["phase"]), (5, "gm"))
        self.assertIn("отклонён", app.state["gm_error"])
        rej = os.listdir(os.path.join(app.REPLIES, "rejected"))
        self.assertTrue(rej[0].endswith("_Тест кампания_4.md"))
        self.notify.assert_called()
        self.assertEqual(self.last()["status"], "rejected")

    def test_wrong_campaign_is_rejected(self):
        res, why = self.run_reply('<!-- dnd-reply campaign="Другая" round="5" -->\nТекст')
        self.assertEqual(res, "rejected")
        self.assertIn("Другая", why)
        self.assertFalse([m for m in app.state["messages"] if m["kind"] == "gm"])

    def test_missing_header(self):
        res, _ = self.run_reply("Просто текст")
        self.assertEqual(res, "rejected")
        app.config["reply_require_header"] = False
        res, _ = self.run_reply("Просто текст")
        self.assertEqual(res, "published")
        self.assertTrue(os.listdir(os.path.join(app.REPLIES, "archive", "Тест кампания")))

    def test_collect_phase_needs_extra_kind(self):
        app.state.update(phase="collect", pending_turn=None)
        res, _ = self.run_reply(app.reply_header() + "\nВступление")
        self.assertEqual(res, "rejected")
        res, _ = self.run_reply(app.reply_header(extra=True) + "\nВступление")
        self.assertEqual(res, "published")
        self.assertEqual((app.state["round"], app.state["phase"]), (5, "collect"))   # ход не сдвинут

    def test_failed_save_keeps_reply_and_state(self):
        before = json.dumps(app.state, sort_keys=True)
        with patch.object(app.store, "save", side_effect=OSError("нет места")):
            res, why = self.run_reply(app.reply_header() + "\nТекст")
        self.assertEqual(res, "failed")
        self.assertTrue(os.path.exists(app.REPLY_FILE))
        self.assertEqual(json.dumps(app.state, sort_keys=True), before)
        app.send_all.assert_not_called()

    def test_bom_and_crlf_header(self):
        res, _ = self.run_reply("﻿" + app.reply_header() + "\r\nТекст\r\n")
        self.assertEqual(res, "published")

    def test_turn_file_shows_header(self):
        REAL_WRITE_TURN()
        text = self.read(app.TURN_FILE)
        self.assertIn('<!-- dnd-reply campaign="Тест кампания" round="5" -->', text)
        self.assertIn('kind="extra"', text)


class NotesTests(Base):
    def notes(self, token, **d):
        return app.handle_api("notes", {"token": token, **d})

    def test_versions_and_conflict(self):
        self.assertEqual(self.notes("p-token")["version"], 0)
        r = self.notes("p-token", kind="shared", text="план А", base_version=0, campaign="Тест кампания")
        self.assertEqual(r["version"], 1)
        with self.assertRaises(app.ApiError) as err:
            self.notes("q-token", kind="shared", text="план Б", base_version=0, campaign="Тест кампания")
        self.assertEqual(err.exception.code, 409)
        self.assertEqual(err.exception.extra["text"], "план А")
        self.assertEqual(err.exception.extra["version"], 1)
        self.assertEqual(err.exception.extra["by"], "Игрок")
        self.assertEqual(self.notes("q-token", kind="shared", text="план А+Б", base_version=1)["version"], 2)

    def test_campaign_changed(self):
        with self.assertRaises(app.ApiError) as err:
            self.notes("p-token", kind="shared", text="x", base_version=0, campaign="Старая")
        self.assertEqual(err.exception.code, 409)
        self.assertTrue(err.exception.extra["campaign_changed"])

    def test_append_bumps_version(self):
        self.notes("p-token", kind="shared", text="раз", base_version=0)
        r = self.notes("q-token", append="📌 два")
        self.assertEqual(r["version"], 2)
        got = self.notes("p-token")
        self.assertEqual(got["shared"], "раз\n\n📌 два")
        self.assertEqual(got["version"], 2)

    def test_personal_notes_versioned_separately(self):
        self.notes("p-token", kind="mine", text="моё", base_version=0)
        with self.assertRaises(app.ApiError):
            self.notes("p-token", kind="mine", text="старое", base_version=0)
        self.assertEqual(self.notes("p-token")["mine_version"], 1)
        self.assertEqual(self.notes("q-token")["mine_version"], 0)

    def test_old_notes_file_without_version(self):
        self.put(os.path.join(self.camp, "notes.json"),
                 json.dumps({"shared": "старое", "personal": {"Игрок": "лично"}}, ensure_ascii=False))
        got = self.notes("p-token")
        self.assertEqual((got["shared"], got["version"], got["mine"], got["mine_version"]), ("старое", 0, "лично", 0))
        self.assertEqual(self.notes("p-token", kind="shared", text="новое", base_version=0)["version"], 1)

    def test_corrupt_notes_not_overwritten(self):
        path = os.path.join(self.camp, "notes.json")
        self.put(path, "{bad")
        with self.assertRaises(app.ApiError) as err:
            self.notes("p-token", kind="shared", text="x", base_version=0)
        self.assertEqual(err.exception.code, 500)
        self.assertEqual(self.read(path), "{bad")


if __name__ == "__main__":
    unittest.main()
