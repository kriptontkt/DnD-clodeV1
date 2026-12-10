"""📖 Справка по книгам: чтение, поиск, разделение «игрокам/мастеру», вызов нейросети (подставной сервер).
Run: python -m unittest discover -s tests -v"""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import books, llm  # noqa: E402


class FakeLLM(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def _j(self, o):
        b = json.dumps(o, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._j({"data": [{"id": "nomic-embed"}, {"id": "test-model"}]})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeLLM.seen.append(d["messages"][-1]["content"])
        self._j({"model": "test-model", "choices": [{"message": {"content": "<think>…</think>Захват — проверка Атлетики [Книга игрока, с. 1]."}}]})


class Books(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), FakeLLM)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        books._cache.update(key=None, blocks=[], df={}, books={})
        self.d = tempfile.mkdtemp()
        r = books.root(self.d)
        with open(os.path.join(r, "игрокам", "Книга игрока.txt"), "w", encoding="utf-8") as f:
            f.write("Захват. Чтобы схватить существо, совершите проверку Силы (Атлетика).\n\n" + "Прочее. " * 50)
        with open(os.path.join(r, "мастеру", "Книга мастера.txt"), "w", encoding="utf-8") as f:
            f.write("Секрет: захват щупальцами в подземелье наносит 3к6, если герой не заметил ловушку заранее.")
        self.camp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.camp, "02_ПРАВИЛА"))
        for name, text in (("Правила_кампании.txt", "Магия: захват воздухом стоит 2 маны, держится до конца следующего хода."),
                           ("Наши_правила_ИИ_ведущий.txt", "Ведущему: захват никогда не прощать, всегда бросать проверку Силы.")):
            with open(os.path.join(self.camp, "02_ПРАВИЛА", name), "w", encoding="utf-8") as f:
                f.write(text)

    def test_answer_only_from_player_books(self):
        FakeLLM.seen.clear()
        r = books.ask("Как работает захват?", self.d, self.camp, llm_url=self.url)
        self.assertEqual(r["answer"], "Захват — проверка Атлетики [Книга игрока, с. 1].")
        ctx = FakeLLM.seen[-1]
        self.assertIn("Атлетика", ctx)
        self.assertIn("2 маны", ctx)                    # правила кампании — игрокам можно
        self.assertNotIn("Секрет", ctx)                 # книга мастера — нет
        self.assertNotIn("Ведущему", ctx)               # инструкции ведущему — нет
        self.assertIn({"book": "Книга игрока", "page": 1}, r["sources"])

    def test_status_skips_embedding_models(self):
        llm._found.update(t=0)
        st = books.status(self.d, self.camp, llm_url=self.url)
        self.assertTrue(st["server"])
        self.assertEqual(st["model"], "test-model")

    def test_no_server_is_clear_error(self):
        with self.assertRaises(llm.LLMError):
            llm.chat([{"role": "user", "content": "x"}], url="http://127.0.0.1:9/v1")


if __name__ == "__main__":
    unittest.main()
