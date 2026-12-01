#!/usr/bin/env python3
"""Движок поля и листов для мастера (DnD Clode). Запуск из корня проекта или папки данных:

  python tools/engine.py stage <<'EOF'      броски/урон В ЧЕРНОВИК (игроки увидят после публикации ответа)
  atk Алгебра "Латник 1" +9 1d8+3
  save "Латник 1-3" ЛОВ 16 4d10 half label=Звезда
  EOF
  python tools/engine.py now "move Скаль F7"  сразу, без черновика (игроки видят сразу)
  python tools/engine.py stage show            что лежит в черновике
  python tools/engine.py stage drop            выбросить черновик
  python tools/engine.py board                 поле боя текстом
  python tools/engine.py help                  список команд
"""
import json
import os
import sys
import urllib.error
import urllib.request

if __package__:
    from ._paths import data_dir, server_port
else:
    from _paths import data_dir, server_port


ROOT = data_dir()


def host_token():
    for t, p in json.load(open(os.path.join(ROOT, "players.json"), encoding="utf-8")).items():
        if p.get("host"):
            return t
    sys.exit("нет хоста в players.json — хост должен хоть раз войти в игру")


def api(path, **data):
    req = urllib.request.Request(f"http://127.0.0.1:{server_port(ROOT)}/api/{path}",
                                 json.dumps({"token": host_token(), **data}).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error")
        except Exception:
            msg = str(e)
        sys.exit("ОШИБКА: " + str(msg))
    except OSError as e:
        sys.exit(f"сервер не отвечает (запущена ли программа?): {e}")


def text_arg(args):
    if args:
        return "\n".join(args)
    return sys.stdin.read()


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    a = sys.argv[1:]
    if not a or a[0] in ("help", "-h", "--help"):
        print(__doc__)
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dndapp", "engine", "board.py")
        if not os.path.isfile(src):
            src = os.path.join(os.path.dirname(ROOT), "dndapp", "engine", "board.py")
        if os.path.exists(src):
            doc = open(src, encoding="utf-8").read().split('"""')[1]
            print(doc)
        return
    cmd = a[0]
    if cmd == "stage" and a[1:2] == ["show"]:
        r = api("stage")
        print("\n".join(r["summary"]) or "(поля нет)")
        for m in r["party"]:
            print(m.get("name"), "·", ", ".join(f"{b.get('label')} {b.get('cur')}/{b.get('max')}" for b in m.get("bars", [])))
        return
    if cmd == "stage" and a[1:2] == ["drop"]:
        api("stage", drop=True)
        print("черновик выброшен")
        return
    if cmd in ("stage", "now"):
        r = api("engine", cmd=text_arg(a[1:]), stage=(cmd == "stage"))
        print("\n".join(r.get("out", [])) or "(готово)")
        return
    if cmd == "board":
        r = api("stage")
        print("\n".join(r["summary"]) or "(поля нет)")
        return
    sys.exit(f"не знаю «{cmd}» — python tools/engine.py help")


if __name__ == "__main__":
    main()
