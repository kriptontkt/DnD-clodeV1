#!/usr/bin/env python3
"""Быстрые команды мастера DnD Local — всё за один вызов.

  gm.py turn [--force]   сводка хода: фаза, заявки игроков, статус-блок прошлого ответа,
                         HP/мана, бой (combat.json), хвост скрытого файла. --force — закрыть сбор.
  gm.py note "текст"     дописать в Скрытое_Ведущего.txt с датой (ДО бросков!)
  gm.py header [--extra]  строка-заголовок для reply.md (первая строка ответа; --extra — вступление без смены хода)
  gm.py publish          дождаться, пока сервер заберёт reply.md: «опубликовано» или «отклонено: причина»
  gm.py map              «паутина»: где что лежит в кампании (MAP.md)
  gm.py search ФАЙЛ СЛОВО  абзацы вокруг совпадений (ФАЙЛ — путь или часть имени; до 8 КБ вывода)
  gm.py tail ФАЙЛ [N]      последние N строк файла (по умолчанию 40; до 8 КБ)
  gm.py worldgen [--seed SEED] [--size small|medium|large] [--countries MIN MAX]
                 [--sea normal|water|land|archipelago] [--climate normal|cold|hot|dry|wet]
                 [--danger low|normal|high] [--force] [--summary]
  gm.py world brief | show <id> | set <id> name="…" desc="…" [ruler="…" character="…" resources="…"]
  gm.py world secret <id> "текст"
"""
import json, os, sys, time, urllib.request
from datetime import datetime

if __package__:
    from ._paths import data_dir, server_port
else:
    from _paths import data_dir, server_port


ROOT = data_dir()
HOST = f"http://127.0.0.1:{server_port(ROOT)}"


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
    for h in hosts:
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
    if not os.environ.get("DND_AUTOGM_DATA") and os.path.exists(cj):
        print("\n-- бой (combat.json):")
        os.system(f'{sys.executable} "{os.path.join(ROOT, "tools", "combat.py")}" show')
    try:
        lines = open(hidden_file(), encoding="utf-8").read().splitlines()
        print("\n-- скрытое (хвост):\n" + "\n".join(lines[-14:]))
    except Exception as e:
        print("скрытое:", e)


OUT_LIMIT = 8000   # столько символов максимум выдают search/tail — чтобы не раздувать ход


def find_file(name):
    """Файл кампании по пути или части имени (без учёта регистра). Только внутри папки кампании."""
    root = os.path.realpath(cdir())
    direct = os.path.realpath(os.path.join(root, name))
    if direct.startswith(root + os.sep) and os.path.isfile(direct):
        return direct
    needle = name.lower().replace("\\", "/")
    hits = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith(".")]
        for fn in fns:
            rel = os.path.relpath(os.path.join(dp, fn), root).replace(os.sep, "/")
            if needle in rel.lower() and fn.lower().endswith((".txt", ".md", ".json", ".csv")):
                hits.append(os.path.join(dp, fn))
    if not hits:
        sys.exit(f"файл не найден: {name}")
    hits.sort(key=lambda p: (len(p), p))
    if len(hits) > 1:
        print("(найдено несколько, беру первый: " + ", ".join(os.path.relpath(h, root) for h in hits[:5]) + ")")
    return hits[0]


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def search(name, word, ctx=6):
    path = find_file(name)
    lines = read_lines(path)
    w = word.lower()
    hits = [i for i, l in enumerate(lines) if w in l.lower()]
    print(f"== {os.path.basename(path)} · «{word}» · совпадений: {len(hits)}")
    out, last, size = [], -1, 0
    for i in hits:
        a, b = max(0, i - ctx), min(len(lines), i + ctx + 1)
        a = max(a, last + 1)
        if a >= b:
            continue
        chunk = (["…"] if a > last + 1 and out else []) + [f"{n + 1}: {lines[n]}" for n in range(a, b)]
        size += sum(len(c) + 1 for c in chunk)
        if size > OUT_LIMIT:
            out.append(f"… (обрезано; уточни слово — всего совпадений {len(hits)})")
            break
        out += chunk
        last = b - 1
    print("\n".join(out) if out else "(ничего)")


def tail(name, n=40):
    path = find_file(name)
    lines = read_lines(path)[-max(1, min(int(n), 400)):]
    text = "\n".join(lines)
    if len(text) > OUT_LIMIT:
        text = "…" + text[-OUT_LIMIT:]
    print(f"== {os.path.basename(path)} · последние {len(lines)} строк\n{text}")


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
    elif c == "search" and len(sys.argv) >= 4:
        search(sys.argv[2], " ".join(sys.argv[3:]))
    elif c == "tail" and len(sys.argv) >= 3:
        tail(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 and sys.argv[3].isdigit() else 40)
    elif c == "map":
        print(open(os.path.join(cdir(), "MAP.md"), encoding="utf-8").read())
    elif c == "worldgen":
        import argparse
        parser = argparse.ArgumentParser(prog="gm.py worldgen")
        parser.add_argument("--seed")
        parser.add_argument("--size", choices=["small", "medium", "large"], default="medium")
        parser.add_argument("--force", action="store_true")
        parser.add_argument("--summary", action="store_true")
        parser.add_argument("--countries", type=int, nargs=2, metavar=("MIN", "MAX"))
        parser.add_argument("--sea", choices=["normal", "water", "land", "archipelago"], default="normal")
        parser.add_argument("--climate", choices=["normal", "cold", "hot", "dry", "wet"], default="normal")
        parser.add_argument("--danger", choices=["low", "normal", "high"], default="normal")
        args = parser.parse_args(sys.argv[2:])
        seed = args.seed
        if seed is not None and seed.lstrip("-").isdigit():
            seed = int(seed)
        payload = vars(args) | {"token": host_token(), "seed": seed}
        result = api("worldgen", payload)
        print(json.dumps(result, ensure_ascii=False))
        if not result.get("ok"):
            sys.exit(1)
    elif c == "world":
        try:
            if __package__:
                from .world_ops import WorldError, world_command
            else:
                from world_ops import WorldError, world_command
            world_command(cdir(), sys.argv[2:])
        except WorldError as e:
            sys.exit(f"world: {e}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
