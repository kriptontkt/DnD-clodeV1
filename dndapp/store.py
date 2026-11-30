"""Хранилище игры в SQLite.

Одна база на всю папку данных: data/game.sqlite3.
- messages: сообщения чата, по одной строке на сообщение (дописываются, а не перезаписывается
  весь сейв, как было с session.json на 800 КБ);
- meta: маленькое состояние кампании (ход, фаза, готовность, ожидающий ход).
Запись — одной транзакцией. Режим WAL: чтение не мешает записи, сбой питания не портит базу.
"""
import json
import os
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(
    camp TEXT PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages(
    camp TEXT NOT NULL,
    seq  INTEGER NOT NULL,
    id   TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY(camp, id)
);
CREATE INDEX IF NOT EXISTS messages_order ON messages(camp, seq);
CREATE TABLE IF NOT EXISTS kv(
    camp TEXT NOT NULL,
    k    TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY(camp, k)
);
CREATE TABLE IF NOT EXISTS info(
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
"""
SCHEMA_VERSION = "1"


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


class Store:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT OR IGNORE INTO info(k, v) VALUES('schema', ?)", (SCHEMA_VERSION,))
        self.lock = threading.RLock()
        self._cache = {}   # camp -> {id: (seq, json)} — что уже лежит в базе

    # ---------- чтение ----------
    def has(self, camp):
        with self.lock:
            return self.db.execute("SELECT 1 FROM meta WHERE camp=?", (camp,)).fetchone() is not None

    def load(self, camp):
        """Состояние кампании (как раньше session.json) или None, если её в базе нет."""
        with self.lock:
            row = self.db.execute("SELECT body FROM meta WHERE camp=?", (camp,)).fetchone()
            if not row:
                return None
            state = json.loads(row[0])
            msgs, cache = [], {}
            for seq, mid, body in self.db.execute(
                    "SELECT seq, id, body FROM messages WHERE camp=? ORDER BY seq", (camp,)):
                msgs.append(json.loads(body))
                cache[mid] = (seq, body)
            state["messages"] = msgs
            self._cache[camp] = cache
            return state

    def campaigns(self):
        with self.lock:
            return [r[0] for r in self.db.execute("SELECT camp FROM meta ORDER BY camp")]

    # ---------- запись ----------
    def save(self, camp, state):
        """Записать изменения одной транзакцией: мету и только изменившиеся сообщения."""
        with self.lock:
            cache = self._cache.setdefault(camp, {})
            meta = {k: v for k, v in state.items() if k != "messages"}
            fresh = {}
            for i, m in enumerate(state.get("messages", [])):
                # id сообщений растут по порядку — по ним и сортируем; удаление не сдвигает остальные
                seq = m["id"] if isinstance(m.get("id"), int) else i
                fresh[str(m["id"])] = (seq, _dump(m))
            cur = self.db.cursor()
            cur.execute("BEGIN IMMEDIATE")
            try:
                cur.execute("INSERT INTO meta(camp, body) VALUES(?, ?) "
                            "ON CONFLICT(camp) DO UPDATE SET body=excluded.body", (camp, _dump(meta)))
                for mid in [k for k in cache if k not in fresh]:
                    cur.execute("DELETE FROM messages WHERE camp=? AND id=?", (camp, mid))
                for mid, (seq, body) in fresh.items():
                    if cache.get(mid) != (seq, body):
                        cur.execute("INSERT INTO messages(camp, seq, id, body) VALUES(?, ?, ?, ?) "
                                    "ON CONFLICT(camp, id) DO UPDATE SET seq=excluded.seq, body=excluded.body",
                                    (camp, seq, mid, body))
                cur.execute("COMMIT")
            except BaseException:
                cur.execute("ROLLBACK")
                raise
            self._cache[camp] = fresh

    def get(self, camp, key, default=None):
        """Отдельный кусок состояния кампании (поле боя и т.п.)."""
        with self.lock:
            row = self.db.execute("SELECT body FROM kv WHERE camp=? AND k=?", (camp, key)).fetchone()
            return json.loads(row[0]) if row else default

    def put(self, camp, key, value):
        with self.lock:
            self.db.execute("INSERT INTO kv(camp, k, body) VALUES(?, ?, ?) "
                            "ON CONFLICT(camp, k) DO UPDATE SET body=excluded.body", (camp, key, _dump(value)))

    def forget(self, camp):
        """Удалить кампанию из базы (для повторного импорта из папки)."""
        with self.lock:
            cur = self.db.cursor()
            cur.execute("BEGIN IMMEDIATE")
            cur.execute("DELETE FROM meta WHERE camp=?", (camp,))
            cur.execute("DELETE FROM messages WHERE camp=?", (camp,))
            cur.execute("DELETE FROM kv WHERE camp=?", (camp,))
            cur.execute("COMMIT")
            self._cache.pop(camp, None)

    def close(self):
        with self.lock:
            try:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            self.db.close()
