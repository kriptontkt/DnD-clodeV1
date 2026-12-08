# -*- coding: utf-8 -*-
"""DnD Clode — запуск программы.

  DnD.exe                      — лаунчер: «Вести игру» или «Подключиться»
  DnD.exe --server [--port N]  — только сервер, без окна (как старый сайт: игроки заходят браузером)
  python app.py ...            — то же из исходников
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from dndapp import game, paths
from dndapp.discovery import Announcer, Listener
from dndapp.web import ServerThread


def _guard_window_js(window):
    from webview.errors import JavascriptException

    evaluate_js = window.evaluate_js

    def guarded(script, callback=None):
        try:
            return evaluate_js(script, callback)
        except JavascriptException as exc:
            detail = str(exc)
            if "_returnValuesCallbacks" not in script or "is not a function" not in detail:
                raise
            print("pywebview: callback ответа API уже недоступен")
            return None

    window.evaluate_js = guarded


class _Tee:
    """Печать и в консоль (если она есть), и в журнал app.log."""

    def __init__(self, *streams):
        self.streams = [x for x in streams if x is not None]

    def write(self, text):
        for x in self.streams:
            try:
                x.write(text)
                x.flush()
            except Exception:
                pass
        return len(text)

    def flush(self):
        pass

    def reconfigure(self, **kw):
        pass


def _log_path():
    """Журнал рядом с программой (dist\\DnD\\app.log или в папке проекта), иначе в %APPDATA%\\DnDClode."""
    for d in (paths.app_dir(), paths.settings_dir()):
        p = os.path.join(d, "app.log")
        try:
            if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
                os.replace(p, p + ".old")
            with open(p, "a", encoding="utf-8"):
                pass
            return p
        except OSError:
            continue
    return None


def _fix_console():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    lp = _log_path()
    if not lp:
        return
    log = open(lp, "a", encoding="utf-8", buffering=1)
    log.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} запуск {paths.VERSION} · Python {sys.version.split()[0]} · "
              f"{'exe' if getattr(sys, 'frozen', False) else 'исходники'} ====\n")
    sys.stdout = _Tee(sys.stdout, log)
    sys.stderr = _Tee(sys.stderr, log)

    def hook(exc_type, exc, tb):
        import traceback
        sys.stderr.write("НЕОБРАБОТАННАЯ ОШИБКА:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))
    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


OUR_IMAGES = ("python.exe", "pythonw.exe", "dnd.exe")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _image_of(pid):
    """Имя exe процесса (Windows) или '' если процесса нет."""
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=5, creationflags=NO_WINDOW).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    first = out.splitlines()[0] if out else ""
    return first.split('","')[0].strip('"').lower() if first.startswith('"') else ""


def _port_owners(port):
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=5,
                             creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].rsplit(":", 1)[-1] == str(port) \
                and parts[4].isdigit():
            pids.add(int(parts[4]))
    return pids


def stop_old_servers(data_dir, port):
    """Перед запуском гасим прошлый сервер DnD Clode — того, кто слушает наш порт.
    Чужие программы (не python/pythonw/DnD.exe) не трогаем."""
    if os.name != "nt":
        return
    pids = _port_owners(port)   # все, кто слушает наш порт (на Windows их бывает несколько сразу)
    pids.discard(os.getpid())
    killed = []
    for pid in pids:
        if _image_of(pid) in OUR_IMAGES:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=10,
                           creationflags=NO_WINDOW)
            killed.append(pid)
    if killed:
        print("Остановлен прошлый сервер, PID:", ", ".join(map(str, killed)))
        time.sleep(0.8)


class Host:
    """Запущенный хост: игра + веб-сервер + объявление в сети."""

    def __init__(self, data_dir, port):
        self.data_dir, self.port = data_dir, port
        self.server = self.announcer = None

    def start(self):
        paths.ensure_data(self.data_dir)
        stop_old_servers(self.data_dir, self.port)
        game.start(self.data_dir, os.path.join(paths.resource_dir(), "web"), self.port)
        self.server = ServerThread(port=self.port)
        self.server.start()
        self.server.ready.wait(10)
        if self.server.error:
            raise OSError(f"порт {self.port} занят ({self.server.error}). Закройте старый сервер или выберите другой порт.")

        def info():
            with game.lock:
                return {"port": self.port, "campaign": game.config.get("campaign", ""),
                        "host": socket.gethostname(), "players": len(game.online_tokens())}
        self.announcer = Announcer(info, game.local_ips)
        self.announcer.start()

    def stop(self):
        if self.announcer:
            self.announcer.stop()
        if self.server:
            self.server.stop()
        game.shutdown()


def normalize_addr(addr, default_port=8765):
    a = (addr or "").strip().replace("http://", "").replace("https://", "").strip("/")
    if not a:
        return None
    if ":" not in a:
        a = f"{a}:{default_port}"
    return f"http://{a}/"


class LauncherApi:
    """Методы, которые вызывает launcher.html (window.pywebview.api.*)."""

    def __init__(self):
        self._settings = paths.load_settings()
        self._window = None
        self._board_window = None
        self._host = None
        self.tray = None
        self._listener = Listener()
        self._listener.start()

    def info(self):
        s = self._settings
        src = paths.find_dnd_local()
        lst = paths.list_import(src, s["data_dir"]) if src else []
        return {"version": paths.VERSION, "data_dir": s["data_dir"], "port": s["port"],
                "recent": s.get("recent", [])[:5], "import_src": src,
                "import_list": lst}

    def pick_folder(self):
        import webview
        r = self._window.create_file_dialog(webview.FileDialog.FOLDER, directory=self._settings["data_dir"])
        return r[0] if r else None

    def set_data_dir(self, d):
        self._settings["data_dir"] = d
        paths.save_settings(self._settings)
        return self.info()

    def pick_import(self):
        import webview
        r = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if not r:
            return None
        src = r[0]
        if not os.path.isdir(os.path.join(src, "campaigns")) and os.path.isdir(os.path.join(src, "DnD local", "campaigns")):
            src = os.path.join(src, "DnD local")
        return {"src": src, "list": paths.list_import(src, self._settings["data_dir"])}

    def import_campaigns(self, src, names, overwrite):
        return paths.import_campaigns(src, self._settings["data_dir"], names, bool(overwrite))

    def hosts(self):
        return self._listener.hosts()

    def host(self, port):
        try:
            port = int(port or 8765)
            self._settings["port"] = port
            paths.save_settings(self._settings)
            self._host = Host(self._settings["data_dir"], port)
            self._host.start()
        except Exception as e:
            self._host = None
            return {"ok": False, "error": str(e)}
        self._window.set_title(f"DnD Clode — хост · {game.config.get('campaign', '')}")
        if self.tray:
            self.tray.set_title(f"DnD Clode — хост · {game.config.get('campaign', '')}")
        self._window.load_url(game.host_url())
        return {"ok": True}

    def join(self, addr, skip_update=False):
        url = normalize_addr(addr)
        if not url:
            return {"ok": False, "error": "Введите адрес хоста"}
        try:
            urllib.request.urlopen(url + "favicon.ico", timeout=4).read()
        except Exception as e:
            return {"ok": False, "error": f"Хост {url} не отвечает ({e}). Проверьте адрес, сеть (Radmin/Hamachi) и что хост нажал «Начать»."}
        if not skip_update:
            try:   # у хоста программа новее — предложить скачать её прямо с хоста
                v = json.loads(urllib.request.urlopen(url + "version", timeout=4).read().decode("utf-8"))
                if paths.version_tuple(v.get("version")) > paths.version_tuple(paths.VERSION):
                    return {"ok": False, "update": {"version": v.get("version"), "mine": paths.VERSION,
                                                     "url": url + "download" if v.get("download") else ""}}
            except Exception:
                pass   # старый хост без /version — просто играем
        short = url.replace("http://", "").strip("/")
        rec = [short] + [r for r in self._settings.get("recent", []) if r != short]
        self._settings["recent"] = rec[:5]
        paths.save_settings(self._settings)
        self._window.set_title(f"DnD Clode — {short}")
        if self.tray:
            self.tray.set_title(f"DnD Clode — игра у {short}")
        self._window.load_url(url)
        return {"ok": True}

    def download(self, url):
        """Скачать новую версию программы с хоста — открывается в обычном браузере."""
        import webbrowser
        webbrowser.open(url)
        return {"ok": True}

    def attention(self, text=""):
        """Мигнуть кнопкой программы в панели задач (Windows), если окно не активно."""
        if sys.platform != "win32" or not self._window:
            return {"ok": False}
        try:
            import ctypes
            from ctypes import wintypes

            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                            ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, self._window.title)
            if not hwnd or user32.GetForegroundWindow() == hwnd:
                return {"ok": False}
            if self.tray:          # значок у часов: красная точка и всплывающее уведомление
                self.tray.mark(True)
                self.tray.notify(text or "Мастер ответил", "Откройте DnD Clode — ответ уже в чате")
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 0, 0)   # мигать, пока не откроют
            user32.FlashWindowEx(ctypes.byref(info))
            return {"ok": True}
        except Exception as e:
            print("Мигание окна:", e)
            return {"ok": False}

    def open_board(self, url):
        """Поле боя отдельным окном — например, на второй монитор."""
        import webview
        if self._board_window:
            try:
                self._board_window.show()
                return {"ok": True}
            except Exception:
                self._board_window = None
        self._board_window = webview.create_window("DnD Clode — поле боя", url=url, width=1280, height=860,
                                                   background_color="#0e0c12", js_api=self)
        _guard_window_js(self._board_window)
        self._board_window.events.closed += lambda: setattr(self, "_board_window", None)
        return {"ok": True}

    def tray_status(self):
        if self._host:
            st = game.state or {}
            phase = {"collect": "игроки пишут", "gm": "ждём мастера"}.get(st.get("phase"), st.get("phase") or "")
            return f"Хост · {game.config.get('campaign', '')} · ход {st.get('round', '?')} · {phase} · онлайн {len(game.online_tokens())}"
        return "Не в игре" if not self._window or "—" not in (self._window.title or "") else "Игрок"

    def tray_address(self):
        if not self._host:
            return ""
        ips = game.local_ips() or []
        return f"{ips[0]}:{self._settings['port']}" if ips else ""

    def shutdown(self):
        if self.tray:
            self.tray.stop()
        if self._host:
            self._host.stop()
            self._host = None


def run_window():
    import webview
    api = LauncherApi()
    window = webview.create_window(
        "DnD Clode", url=os.path.join(paths.resource_dir(), "web", "launcher.html"), js_api=api,
        width=1280, height=840, min_size=(760, 560), background_color="#15131a", text_select=True)
    api._window = window
    _guard_window_js(window)
    try:                                                      # значок у часов (Windows, если есть pystray)
        from dndapp.tray import Tray

        def show():
            window.restore()
            window.show()
        api.tray = Tray("DnD Clode", on_open=show, on_quit=window.destroy, status=api.tray_status,
                        address=api.tray_address)
        if not api.tray.start():
            api.tray = None
        else:
            window.events.restored += lambda: api.tray and api.tray.mark(False)
            window.events.shown += lambda: api.tray and api.tray.mark(False)
    except Exception as e:
        print("Трей:", e)
        api.tray = None
    storage = os.path.join(paths.settings_dir(), "webview")   # токен игрока и настройки чата сохраняются
    try:
        webview.start(private_mode=False, storage_path=storage, debug=bool(os.environ.get("DND_DEBUG")))
    finally:
        api.shutdown()


def run_server(port, data_dir):
    host = Host(data_dir, port)
    host.start()
    print("=" * 62)
    print(" DnD Clode — сервер запущен. Не закрывайте это окно во время игры.")
    print("=" * 62)
    print(f"\n ХОСТ, ссылка с правами ведущего:\n   {game.host_url()}\n")
    print(" ИГРОКИ: программа DnD Clode найдёт игру сама, или браузером по адресу:")
    for ip in game.local_ips() or ["<ваш-IP>"]:
        print(f"   http://{ip}:{port}/")
    print(f"\n Папка игры: {data_dir}\n Остановить: Ctrl+C\n")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        host.stop()
        print("Сервер остановлен, игра сохранена.")


def main():
    _fix_console()
    ap = argparse.ArgumentParser(description="DnD Clode")
    ap.add_argument("--server", action="store_true", help="только сервер, без окна")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--data", default="")
    a = ap.parse_args()
    try:
        if a.server:
            s = paths.load_settings()
            run_server(a.port or s["port"], a.data or s["data_dir"])
        else:
            run_window()
    except SystemExit:
        raise
    except BaseException:
        sys.excepthook(*sys.exc_info())
        sys.exit(1)
    print("Программа закрыта.")


if __name__ == "__main__":
    main()
