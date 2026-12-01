"""Рассылка событий подключённым игрокам по WebSocket.

У каждого события — номер (seq). Последние события хранятся в памяти, поэтому после обрыва
связи клиент говорит «у меня было до №512» и получает только пропущенное, а не всю историю.
Если сервер перезапускался (другая epoch) или пропущено слишком много — клиент получает полный снимок.
"""
import collections
import json
import secrets
import threading

# Эти события можно доиграть после обрыва. Остальные (typing, fun, state) — мгновенные:
# вместо старых state клиенту после переподключения шлётся свежий.
REPLAYABLE = {"msg", "msg_update", "del", "react", "vote", "notes", "party", "reset", "init", "journal", "chronicle", "world"}


class Sub:
    __slots__ = ("token", "send", "id")

    def __init__(self, token, send):
        self.token = token
        self.send = send          # функция (seq, event, text) — потокобезопасная
        self.id = secrets.token_hex(4)


class Hub:
    def __init__(self, keep=3000):
        self.lock = threading.RLock()
        self.epoch = secrets.token_hex(4)
        self.seq = 0
        self.buf = collections.deque(maxlen=keep)   # (seq, token или None, event, text)
        self.subs = []
        self.dropped = 0   # seq последнего события, вытесненного из памяти

    def tokens(self):
        with self.lock:
            return {s.token for s in self.subs}

    def push(self, event, data, token=None):
        """Отправить событие всем (token=None) или одному игроку."""
        text = json.dumps(data, ensure_ascii=False)
        with self.lock:
            self.seq += 1
            seq = self.seq
            if event in REPLAYABLE:
                if len(self.buf) == self.buf.maxlen:
                    self.dropped = self.buf[0][0]
                self.buf.append((seq, token, event, text))
            targets = [s for s in self.subs if token is None or s.token == token]
        for s in targets:
            s.send(seq, event, text)
        return seq

    def mark(self, event):
        """Отметка в истории без рассылки: после неё догрузка невозможна, только полный снимок."""
        with self.lock:
            self.seq += 1
            if len(self.buf) == self.buf.maxlen:
                self.dropped = self.buf[0][0]
            self.buf.append((self.seq, None, event, ""))

    def add(self, sub):
        with self.lock:
            self.subs.append(sub)

    def remove(self, sub):
        with self.lock:
            try:
                self.subs.remove(sub)
            except ValueError:
                pass

    def missed(self, token, since, epoch):
        """Пропущенные события для игрока или None, если нужен полный снимок."""
        with self.lock:
            if epoch != self.epoch or since <= 0 or since > self.seq:
                return None
            if since < self.dropped:
                return None   # часть пропущенного уже вытеснена из памяти
            out = [(s, e, t) for s, tok, e, t in self.buf if s > since and (tok is None or tok == token)]
            if any(e in ("init", "reset") for _, e, _ in out):
                return None   # сменилась кампания или сброс — проще прислать всё заново
            return out
