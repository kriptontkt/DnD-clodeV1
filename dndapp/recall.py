"""Подсказки мастеру: куски записей мира, где встречаются имена и места из текущего хода.

Мастер раньше на каждый ход искал по Скрытому_Ведущего.txt (сотни КБ) несколько раз подряд.
Теперь сервер сам находит самые подходящие абзацы и кладёт их в turn.md — обычно поиск не нужен.

Как ищет: из хода берутся «имена» (слова с большой буквы, не в начале фразы, и редкие слова),
каждое сводится к основе (первые буквы — чтобы «Йенна/Йенну/Йенной» совпадали), абзацы файлов
оцениваются по редкости найденных основ (как TF-IDF). Скрытые записи и свежий конец файла — выше.
"""
import math
import os
import re

TEXT_EXT = (".txt", ".md")
BLOCK_MAX = 1400
BUDGET = 6500
WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё\-]{2,}")
CAP_RE = re.compile(r"\b[А-ЯЁA-Z][а-яёa-z]{2,}")
# слова, которые часто пишут с большой буквы, но для поиска бесполезны
STOP = set("""
алгебра игорян мастер ход ходы раунд потом тогда если когда пока где тут там это этот эта эти вот как
так что чтобы она они оно его ему её она мы вы ты я он нет да ещё уже очень даже только просто снова
бля бро хп мана кд итог листопада пацци килька артем антон олег финик модификатор попадание промах преимуществом помехой урон спасбросок
""".split())


def stem(w):
    w = w.lower().replace("ё", "е")
    return w if len(w) <= 4 else w[:4] if len(w) == 5 else w[:5]


def _stems(text):
    return {stem(w) for w in WORD_RE.findall(text) if w.lower() not in STOP}


def _blocks(text):
    """Абзацы (по пустым строкам), мелкие склеены, большие порезаны. -> [(строка, текст)]."""
    out, cur, start = [], [], 1
    lines = text.splitlines()
    for i, ln in enumerate(lines, 1):
        head = bool(re.match(r"^\s*(#|={3,}|-{3,}|[А-ЯЁA-Z0-9 \-—:«»]{6,}$)", ln))
        if (not ln.strip() or head) and cur:
            body = "\n".join(cur).strip()
            if len(body) >= 90 or head:
                out.append((start, body))
                cur, start = [], i
        if not cur:
            start = i
        if ln.strip():
            cur.append(ln.rstrip())
        if sum(len(x) for x in cur) > BLOCK_MAX:
            out.append((start, "\n".join(cur).strip()))
            cur, start = [], i + 1
    if cur:
        out.append((start, "\n".join(cur).strip()))
    return [(s, b) for s, b in out if len(b) >= 40]


class Index:
    def __init__(self):
        self.key = None
        self.items = []      # (rel, line, text, stems, weight)
        self.df = {}

    def build(self, root, files):
        key = tuple((f, os.path.getmtime(os.path.join(root, f)), os.path.getsize(os.path.join(root, f))) for f in files)
        if key == self.key:
            return
        self.key, self.items, self.df = key, [], {}
        for rel in files:
            try:
                with open(os.path.join(root, rel), "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            blocks = _blocks(text)
            secret = bool(re.search(r"скрыт|ведущ|мастер|секрет|hidden|конспект", rel, re.I))
            for n, (line, body) in enumerate(blocks):
                st = _stems(body)
                recent = n / max(1, len(blocks))            # конец файла — самое свежее
                w = (1.35 if secret else 1.0) * (1 + 0.35 * recent)
                self.items.append((rel, line, body, st, w))
                for s in st:
                    self.df[s] = self.df.get(s, 0) + 1

    def search(self, query_terms, budget=BUDGET, top=8, must=()):
        n = max(1, len(self.items))
        # вес основы = вес в ходе × редкость; основы, что есть в каждом третьем абзаце, — шум.
        # Кроме must — имён NPC сцены: главный NPC встречается везде, но именно его записи нужнее всего.
        idf = {t: wq * math.log(1 + n / (1 + self.df[t])) for t, wq in query_terms.items()
               if self.df.get(t) and (self.df[t] <= max(3, n // 3) or t in must)}
        for t in must:
            if t in idf:
                idf[t] = max(idf[t], 3.0)
        if not idf:
            return [], []
        scored = []
        for rel, line, body, st, w in self.items:
            hit = [t for t in idf if t in st]
            if not hit:
                continue
            s = sum(idf[t] for t in hit) * w * (1 + 0.25 * (len(hit) - 1))
            scored.append((s, rel, line, body, hit))
        scored.sort(key=lambda x: -x[0])
        out, used, seen = [], 0, set()
        for s, rel, line, body, hit in scored:
            if len(out) >= top or s < 2.5:
                break
            if (rel, line) in seen:
                continue
            if used + len(body) > budget:
                continue
            seen.add((rel, line))
            out.append((rel, line, body, hit))
            used += len(body)
        return out, sorted(idf, key=lambda t: -idf[t])


def query_terms(texts):
    """{основа: вес}. Имена (с большой буквы не в начале фразы) — вес текста; длинные слова — треть."""
    terms = {}
    for text, w in texts:
        for m in CAP_RE.finditer(text):
            before = text[max(0, m.start() - 3):m.start()].strip()
            if not before or before[-1] in ".!?…:«\"—–-*(\n":
                continue                          # начало фразы — не обязательно имя
            if m.group(0).lower() not in STOP:
                k = stem(m.group(0))
                terms[k] = max(terms.get(k, 0), w)
        for word in WORD_RE.findall(text):        # редкие длинные слова тоже (печать-уговор, гравиброня)
            if len(word) >= 8 and word.lower() not in STOP:
                k = stem(word)
                terms[k] = max(terms.get(k, 0), w * 0.3)
    return terms


INDEX = Index()


def corpus(root):
    """Текстовые файлы мира: скрытое, конспект, лор, правила кампании, ТОЛЬКО последний сейв."""
    files, saves = [], []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith(".") and d not in ("scenes", "backgrounds", "replies")]
        for fn in fns:
            if not fn.lower().endswith(TEXT_EXT) or fn.startswith("."):
                continue
            rel = os.path.relpath(os.path.join(dp, fn), root)
            if re.search(r"Наши_правила|Пример_стиля|ЖУРНАЛ_БРОСКОВ|анкеты", rel, re.I):
                continue                    # общие правила и стиль — не про сюжет
            if re.search(r"save|сейв|сохран", fn, re.I):
                saves.append(rel)
                continue
            files.append(rel)
    if saves:
        files.append(max(saves, key=lambda f: ([int(x) for x in re.findall(r"\d+", os.path.basename(f))],
                                              os.path.getmtime(os.path.join(root, f)))))
    return sorted(files)


def hints(root, texts, skip=(), must=()):
    """Строки раздела turn.md. texts — [(текст, вес)] из текущего хода и последнего ответа.
    skip — имена героев и игроков: они есть почти в каждом абзаце и только мешают."""
    if not root or not os.path.isdir(root):
        return []
    try:
        INDEX.build(root, corpus(root))
    except OSError:
        return []
    q = query_terms(texts)
    for name in skip:
        for part in WORD_RE.findall(str(name)):
            q.pop(stem(part), None)
    must_stems = set()
    for name in must:
        for part in WORD_RE.findall(str(name)):
            k = stem(part)
            must_stems.add(k)
            q[k] = max(q.get(k, 0), 2)
    found, keys = INDEX.search(q, must=must_stems)
    if not found:
        return []
    lines = ["## Из записей мира — по именам этого хода (авто)", "",
             "Сервер сам нашёл абзацы, где встречаются имена/места из заявок и прошлого ответа "
             "(скрытое, конспект, лор, текущий сейв). Обычно этого хватает — искать по файлам вручную "
             "только если нужной детали здесь нет.", "",
             "Ключи: " + ", ".join(keys[:14]), ""]
    for rel, line, body, hit in found:
        lines += [f"### {rel.replace(os.sep, '/')}, строка {line}", "", body, ""]
    return lines
