"""Автопоиск хоста в локальной сети и в Radmin VPN / Hamachi.

Хост раз в 2 секунды рассылает маленький UDP-пакет «здесь идёт игра» на широковещательные адреса
всех своих сетей. Лаунчер у гостя слушает этот порт и показывает найденные игры — IP вводить не нужно.
Tailscale широковещание не пропускает — там адрес вводится вручную, как раньше.
"""
import json
import socket
import threading
import time

DISCOVERY_PORT = 8766
MAGIC = "dnd-clode"


def _broadcasts(ip):
    parts = ip.split(".")
    out = {"255.255.255.255", ".".join(parts[:3] + ["255"])}
    if parts[0] in ("25", "26"):          # Hamachi 25.x, Radmin VPN 26.x — сеть /8
        out.add(parts[0] + ".255.255.255")
    return out


class Announcer(threading.Thread):
    def __init__(self, info_fn, ips_fn, every=2.0):
        super().__init__(daemon=True, name="announce")
        self.info_fn, self.ips_fn, self.every = info_fn, ips_fn, every
        self.stop_flag = threading.Event()

    def run(self):
        while not self.stop_flag.is_set():
            try:
                payload = json.dumps({"app": MAGIC, "v": 1, **self.info_fn()}, ensure_ascii=False).encode("utf-8")
                for ip in self.ips_fn():
                    try:
                        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                            s.bind((ip, 0))                  # пакет уйдёт именно через эту сеть
                            for b in _broadcasts(ip):
                                try:
                                    s.sendto(payload, (b, DISCOVERY_PORT))
                                except OSError:
                                    pass
                    except OSError:
                        pass
            except Exception as e:   # поиск — удобство, игра от него не зависит
                print("Автопоиск: ", e)
            self.stop_flag.wait(self.every)

    def stop(self):
        self.stop_flag.set()


class Listener(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="discover")
        self.found = {}
        self.lock = threading.Lock()
        self.error = None

    def run(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", DISCOVERY_PORT))
        except OSError as e:
            self.error = str(e)
            return
        while True:
            try:
                data, (ip, _) = s.recvfrom(4096)
                info = json.loads(data.decode("utf-8"))
                if info.get("app") != MAGIC:
                    continue
                port = int(info.get("port") or 0)
                if not port:
                    continue
                with self.lock:
                    self.found[(ip, port)] = {**info, "ip": ip, "port": port, "ts": time.time()}
            except (OSError, ValueError):
                continue

    def hosts(self, fresh=7.0):
        now = time.time()
        with self.lock:
            items = [v for v in self.found.values() if now - v["ts"] < fresh]
        # один хост может прийти по нескольким сетям — показываем все адреса, локальную сеть первой
        items.sort(key=lambda v: (v.get("host", ""), not v["ip"].startswith("192.168."), v["ip"]))
        return [{k: v[k] for k in ("ip", "port", "host", "campaign", "players") if k in v} for v in items]
