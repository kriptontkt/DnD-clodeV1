#!/usr/bin/env python3
"""Быстрые команды мастера DnD Local — всё за один вызов.

  gm.py turn [--force]   сводка хода: фаза, заявки игроков, статус-блок прошлого ответа,
                         HP/мана, бой (combat.json), хвост скрытого файла. --force — закрыть сбор.
  gm.py note "текст"     дописать в Скрытое_Ведущего.txt с датой (ДО бросков!)
  gm.py header [--extra]  строка-заголовок для reply.md (первая строка ответа; --extra — вступление без смены хода)
  gm.py publish          дождаться, пока сервер заберёт reply.md: «опубликовано» или «отклонено: причина»
  gm.py map              «паутина»: где что лежит в кампании (MAP.md)
"""
import json, os, sys, time, urllib.request
from datetime import datetime

ROOT = os.environ.get("DND_AUTOGM_DATA") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def _port():
    try:
        return str(json.load(open(os.path.join(ROOT, "status.json"), encoding="utf-8"))["port"])
    except Exception:
        return os.environ.get("PORT", "8765")


HOST = "http://127.0.0.1:" + _port()


def cfg():
    return json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))


def cdir():
    return os.path.join(ROOT, "campaigns", cfg()["campaign"])


def hidden_file():
    d = os.path.join(cdir(), "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ")
    for f in sorted(os.listdir(d)):
        if f.startswith("Скрытое") and f.endswith(".txt"):
            return os.path.join(d, f)
    return os.path.join(d, "Скрытое_Ведущего.txt")


def session():
    """Ход и фаза. DnD Clode пишет их в status.json (сейв живёт в базе), старый сайт — в session.json."""
    st = os.path.join(ROOT, "status.json")
    if os.path.exists(st):
        s = json.load(open(st, encoding="utf-8"))
        if s.get("campaign") == cfg()["campaign"]:
            s.setdefault("messages", [])
            return s
    return json.load(open(os.path.join(cdir(), "session.json"), encoding="utf-8"))


def host_token():
    for t, p in json.load(open(os.path.join(ROOT, "players.json"), encoding="utf-8")).items():
        if p.get("host"):
            return t


def api(path, data):
    hosts = [HOST]
    try:
        hosts += [l.rstrip("/") for l in cfg().get("links", [])]
    except Exception:
        pass
    for h in hosts + ["http://192.168.0.8:8000"]:
        try:
            req = urllib.request.Request(f"{h}/api/{path}", json.dumps(data).encode(),
                                         {"Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=4).read() or b"{}")
        except Exception as e:
            err = e
    return {"error": str(err)}


def turn(force=False):
    s = session()
    rnd, phase = s["round"], s["phase"]
    acts = [m for m in s["messages"] if m["kind"] == "action" and m.get("round") == rnd]
    if force and phase == "collect" and acts:
        print("force:", api("force", {"token": host_token()}))
        time.sleep(1.2)
        s = session()
        rnd, phase = s["round"], s["phase"]
    print(f"== {cfg()['campaign']} · ход {rnd} · фаза {phase} · готовы: {s['ready'] if isinstance(s.get('ready'), int) else len(s.get('ready', []))}")
    turns = [m for m in s["messages"] if m["kind"] == "turn"]
    if phase == "gm" and turns:
        print("\n-- ЗАЯВКИ (на них ответ):\n" + turns[-1]["text"])
    else:
        print("\n-- заявки этого хода:")
        for m in acts:
            print(f"  {m['author']}: {m['text']}")
        if not acts:
            print("  (пока нет)")
    gms = [m for m in s["messages"] if m["kind"] == "gm"]
    if gms:
        t = gms[-1]["text"]
        i = t.find("📅")
        print("\n-- конец прошлого ответа мастера:\n" + (t[i:] if i >= 0 else t[-900:]))
    try:
        p = json.load(open(os.path.join(cdir(), "party.json"), encoding="utf-8"))
        print("\n-- party.json: " + p.get("title", ""))
        for m in p.get("members", []):
            bars = " · ".join(f"{b['label']} {b['cur']}/{b['max']}" for b in m.get("bars", []))
            print(f"  {m['name']}: {bars} · {m.get('text', '')}")
    except Exception as e:
        print("party.json:", e)
    cj = os.path.join(cdir(), "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ", "combat.json")
    if os.path.exists(cj):
        print("\n-- бой (combat.json):")
        os.system(f'{sys.executable} "{os.path.join(ROOT, "tools", "combat.py")}" show')
    try:
        lines = open(hidden_file(), encoding="utf-8").read().splitlines()
        print("\n-- скрытое (хвост):\n" + "\n".join(lines[-14:]))
    except Exception as e:
        print("скрытое:", e)


def note(text):
    with open(hidden_file(), "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%d.%m.%Y, %H:%M')}] {text}\n")
    print("записано в", os.path.basename(hidden_file()))


def header(extra=False):
    s = session()
    print(f'<!-- dnd-reply campaign="{cfg()["campaign"]}" round="{s["round"]}"'
          + (' kind="extra"' if extra else "") + " -->")
    if s["phase"] != "gm" and not extra:
        print("(внимание: ход ещё не передан мастеру — такой ответ сервер отклонит)", file=sys.stderr)


def publish():
    rp = os.path.join(ROOT, "reply.md")
    lp = os.path.join(ROOT, "replies", "last.json")
    before = os.path.getmtime(lp) if os.path.exists(lp) else 0
    for _ in range(24):
        if not os.path.exists(rp) and os.path.exists(lp) and os.path.getmtime(lp) > before:
            break
        time.sleep(0.5)
    if os.path.exists(lp) and os.path.getmtime(lp) > before:
        r = json.load(open(lp, encoding="utf-8"))
        if r.get("status") == "published":
            print(f"опубликовано (ответ на ход {r.get('answered_round', '?')}); сейчас ход {r['round']} · фаза {r['phase']}")
        else:
            print(f"{'отклонено' if r.get('status') == 'rejected' else 'ошибка'}: {r.get('reason')}"
                  + (f" · файл {r['file']}" if r.get("file") else ""))
    elif os.path.exists(rp):
        print("reply.md ещё лежит — сервер не забрал (запущен ли он? прошла ли секунда?)")
    else:
        print("reply.md забран, но итога нет — старый сервер без replies/last.json? Перезапустите сервер.")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    c = sys.argv[1]
    if c == "turn":
        turn("--force" in sys.argv)
    elif c == "note":
        note(" ".join(sys.argv[2:]))
    elif c == "header":
        header("--extra" in sys.argv)
    elif c == "publish":
        publish()
    elif c == "map":
        print(open(os.path.join(cdir(), "MAP.md"), encoding="utf-8").read())
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
