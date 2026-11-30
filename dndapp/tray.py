"""Значок программы у часов (трей Windows): открыть окно, адрес для друзей, ход и фаза, выход,
и всплывающее уведомление «Мастер ответил», когда окно свёрнуто.

Работает через pystray + Pillow. Если их нет (или не Windows) — просто ничего не делает: программа без трея
работает как раньше.
"""
import subprocess
import sys
import threading


def make_icon(size=64, dot=False):
    """Золотой d20 на тёмном круге; dot — красная точка «есть новое»."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = size / 64
    d.ellipse((2 * s, 2 * s, 62 * s, 62 * s), fill=(26, 20, 36, 255), outline=(217, 166, 50, 255), width=max(1, int(3 * s)))
    hexa = [(32 * s, 9 * s), (52 * s, 20 * s), (52 * s, 44 * s), (32 * s, 55 * s), (12 * s, 44 * s), (12 * s, 20 * s)]
    d.polygon(hexa, fill=(201, 149, 42, 255), outline=(255, 230, 160, 255))
    d.polygon([(32 * s, 18 * s), (44 * s, 40 * s), (20 * s, 40 * s)], fill=(240, 200, 100, 255), outline=(120, 80, 20, 255))
    for a, b in (((32, 9), (32, 18)), ((52, 20), (44, 40)), ((12, 20), (20, 40)), ((44, 40), (52, 44)),
                 ((20, 40), (12, 44)), ((44, 40), (32, 55)), ((20, 40), (32, 55))):
        d.line(((a[0] * s, a[1] * s), (b[0] * s, b[1] * s)), fill=(120, 80, 20, 255), width=max(1, int(s)))
    if dot:
        d.ellipse((42 * s, 2 * s, 62 * s, 22 * s), fill=(255, 80, 70, 255), outline=(26, 20, 36, 255), width=max(1, int(2 * s)))
    return im


class Tray:
    def __init__(self, title="DnD Clode", on_open=None, on_quit=None, status=None, address=None):
        self.on_open, self.on_quit, self.status, self.address = on_open, on_quit, status, address
        self.icon = None
        self.title = title
        self._imgs = {}

    def start(self):
        if sys.platform != "win32":
            return False
        try:
            import pystray
        except Exception as e:      # нет pystray — без трея
            print("Трей недоступен:", e)
            return False
        M = pystray.MenuItem
        menu = pystray.Menu(
            M("Открыть DnD Clode", lambda *_: self._open(), default=True),
            M(lambda _i: self._status_text(), None, enabled=False),
            M(lambda _i: "Скопировать адрес для друзей" + (f" ({self.address()})" if self.address and self.address() else ""),
              lambda *_: self._copy(), visible=lambda _i: bool(self.address and self.address())),
            pystray.Menu.SEPARATOR,
            M("Выход", lambda *_: self._quit()),
        )
        try:
            self._imgs = {False: make_icon(), True: make_icon(dot=True)}
            self.icon = pystray.Icon("dndclode", self._imgs[False], self.title, menu)
            threading.Thread(target=self.icon.run, name="tray", daemon=True).start()
            return True
        except Exception as e:
            print("Трей не запустился:", e)
            self.icon = None
            return False

    def _status_text(self):
        try:
            return (self.status() if self.status else "") or "DnD Clode"
        except Exception:
            return "DnD Clode"

    def _open(self):
        self.mark(False)
        if self.on_open:
            try:
                self.on_open()
            except Exception as e:
                print("Трей, открыть:", e)

    def _copy(self):
        a = self.address() if self.address else ""
        if a:
            try:
                subprocess.run("clip", input=a.encode("utf-16le"), check=False, creationflags=0x08000000)
                self.notify("Адрес скопирован", f"{a} — отправьте друзьям (Radmin/Hamachi/LAN)")
            except Exception as e:
                print("Трей, копирование:", e)

    def _quit(self):
        if self.on_quit:
            try:
                self.on_quit()
            except Exception as e:
                print("Трей, выход:", e)
        self.stop()

    def set_title(self, t):
        self.title = t
        if self.icon:
            try:
                self.icon.title = t[:120]
            except Exception:
                pass

    def mark(self, on):
        """Красная точка на значке — пришёл ответ, а окно свёрнуто."""
        if self.icon and self._imgs:
            try:
                self.icon.icon = self._imgs[bool(on)]
            except Exception:
                pass

    def notify(self, title, text):
        if self.icon:
            try:
                self.icon.notify(text[:240] or " ", title[:60])
            except Exception as e:
                print("Трей, уведомление:", e)

    def stop(self):
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass
            self.icon = None
