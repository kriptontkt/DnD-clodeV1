"""📖 Справка по книгам: локальная нейросеть отвечает ТОЛЬКО по отрывкам из ваших книг, со ссылкой на страницу.

Книги лежат в data/книги/:
  игрокам/  — книга игрока, общие правила (справка видна всем, в том числе хосту-игроку);
  мастеру/  — книга мастера, бестиарий и прочее со спойлерами (игрокам справка по ним НЕ отвечает).
Ещё к «игрокам» добавляется папка правил текущей кампании (02_ПРАВИЛА), если она есть.

Как работает: текст книг вынимается один раз (PDF через pypdf, txt/md, docx) и кэшируется в .index.json;
на вопрос ищутся самые подходящие отрывки (по редким словам вопроса, как в recall.py),
и нейросеть получает их с жёстким условием: отвечать только по ним и указывать страницы.
"""
import json
import math
import os
import re
import threading
import time
import zipfile

from . import llm
from .recall import stem

EXT = (".pdf", ".txt", ".md", ".docx")
CHUNK = 1200
BUDGET = 7000
STOP = set("""как что это где когда какой какая какие какое ли или и в во на по за из у к ко от до для при про над под
сколько можно нужно надо если то же бы не нет да мне меня мы нас вы вас он она они его её их чем кто чей
работает работают делать делает бывает есть быть будет the a an of to in is how what""".split())

_lock = threading.Lock()
_state = {"busy": False, "done": 0, "total": 0, "error": "", "t": 0}
_cache = {"key": None, "blocks": [], "df": {}, "books": {}}
_ask_lock = threading.Lock()      # видеокарта одна — вопросы по очереди


def root(data_dir):
    r = os.path.join(data_dir, "книги")
    for sub in ("игрокам", "мастеру"):
        os.makedirs(os.path.join(r, sub), exist_ok=True)
    readme = os.path.join(r, "ПРОЧТИ.txt")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8") as f:
            f.write("Книги для «📖 Справки» (локальная нейросеть: LM Studio или Ollama).\n\n"
                    "игрокам\\  — книга игрока, общие правила: справка отвечает по ним всем.\n"
                    "мастеру\\  — книга мастера, бестиарий, всё со спойлерами: игрокам справка по ним не отвечает.\n\n"
                    "Форматы: PDF с текстом (не сканы-картинки), TXT, MD, DOCX.\n"
                    "После добавления книги программа сама перечитает папку при следующем вопросе.\n")
    return r


def _pdf_pages(path):
    try:
        from pypdf import PdfReader
    except ImportError:
        raise RuntimeError("для PDF нужна библиотека pypdf (pip install pypdf)")
    rd = PdfReader(path)
    for i, pg in enumerate(rd.pages, 1):
        try:
            yield i, pg.extract_text() or ""
        except Exception:
            yield i, ""


def _docx_text(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    return re.sub(r"<[^>]+>", "", xml)


def _pages(path):
    low = path.lower()
    if low.endswith(".pdf"):
        yield from _pdf_pages(path)
        return
    if low.endswith(".md"):
        # markdown — по разделам: «страница» = заголовок раздела (ссылка вида [Книга, «Захват»])
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        heads, cur, buf, n = {}, "", [], 0
        for ln in text.splitlines():
            m = re.match(r"^(#{1,4})\s+(.+?)\s*$", ln)
            if m:
                if "".join(buf).strip():
                    n += 1
                    yield cur or f"часть {n}", "\n".join(buf)
                buf = [ln]
                lvl, title = len(m.group(1)), re.sub(r"[*_`]", "", m.group(2)).strip()
                heads = {k: v for k, v in heads.items() if k < lvl}
                heads[lvl] = title
                parts = [heads[k] for k in sorted(heads) if k >= 2] or [title]
                cur = " › ".join(parts[-2:])[:80]
                continue
            buf.append(ln)
            if sum(len(x) for x in buf) > 3500:
                n += 1
                yield cur or f"часть {n}", "\n".join(buf)
                buf = [f"({cur}, продолжение)"] if cur else []
        if "".join(buf).strip():
            yield cur or f"часть {n + 1}", "\n".join(buf)
        return
    if low.endswith(".docx"):
        text = _docx_text(path)
    else:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    # у текстов «страница» — кусок примерно на 3000 знаков (чтобы ссылка была полезной)
    parts, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        if len(cur) + len(para) > 3000 and cur:
            parts.append(cur)
            cur = ""
        cur += para + "\n\n"
    if cur.strip():
        parts.append(cur)
    for i, p in enumerate(parts, 1):
        yield i, p


def _split(text):
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= CHUNK * 1.3:
        return [text] if len(text) > 60 else []
    out, cur = [], ""
    for para in re.split(r"\n(?=\S)", text):
        if len(cur) + len(para) > CHUNK and cur:
            out.append(cur.strip())
            cur = cur[-200:]          # перехлёст, чтобы правило не разрезалось пополам
        cur += para + "\n"
    if cur.strip():
        out.append(cur.strip())
    return [o for o in out if len(o) > 60]


def _sources(data_dir, campaign_dir):
    r = root(data_dir)
    out = []
    for sub, who in (("игрокам", "all"), ("мастеру", "gm")):
        base = os.path.join(r, sub)
        for dp, _dns, fns in os.walk(base):
            for fn in sorted(fns):
                if fn.lower().endswith(EXT) and not fn.startswith("."):
                    out.append((os.path.join(dp, fn), who, os.path.splitext(fn)[0]))
    rules = os.path.join(campaign_dir or "", "02_ПРАВИЛА")
    if campaign_dir and os.path.isdir(rules):
        for fn in sorted(os.listdir(rules)):
            # правила кампании — да; инструкции ведущему («…ИИ_ведущий…», «мастер») и примеры стиля — нет
            if fn.lower().endswith(EXT) and not re.search(r"стил|пример|ведущ|мастер", fn, re.I) and not re.search(r"\bИИ\b|_ИИ|ИИ_", fn):
                out.append((os.path.join(rules, fn), "all", os.path.splitext(fn)[0]))
    return out


def _load_cache(r):
    try:
        with open(os.path.join(r, ".index.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_cache(r, cache):
    tmp = os.path.join(r, ".index.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(r, ".index.json"))


def build(data_dir, campaign_dir):
    """Вынуть текст новых/изменённых книг (медленно для больших PDF — в фоне) и собрать индекс."""
    with _lock:
        if _state["busy"]:
            return
        _state.update(busy=True, done=0, error="", t=time.time())
    try:
        r = root(data_dir)
        src = _sources(data_dir, campaign_dir)
        key = tuple((p, os.path.getmtime(p), os.path.getsize(p)) for p, _w, _n in src)
        if key == _cache["key"]:
            return
        cache = _load_cache(r)
        files = cache.get("files", {})
        _state["total"] = len(src)
        for i, (path, who, name) in enumerate(src):
            st = os.stat(path)
            ent = files.get(path)
            if not ent or ent.get("m") != st.st_mtime or ent.get("s") != st.st_size:
                try:
                    pages = [[n, t] for n, t in _pages(path)]
                    ent = {"m": st.st_mtime, "s": st.st_size, "pages": pages, "err": ""}
                except Exception as e:
                    ent = {"m": st.st_mtime, "s": st.st_size, "pages": [], "err": str(e)[:200]}
                files[path] = ent
                _save_cache(r, {"files": files})
            _state["done"] = i + 1
        blocks, df, books = [], {}, {}
        for path, who, name in src:
            ent = files.get(path) or {}
            chars = sum(len(t) for _n, t in ent.get("pages", []))
            books[name] = {"who": who, "pages": len(ent.get("pages", [])), "chars": chars,
                           "scan": bool(ent.get("pages")) and chars < 200 * max(1, len(ent["pages"])) / 10,
                           "err": ent.get("err", "")}
            for n, t in ent.get("pages", []):
                lab = {stem(w) for w in re.findall(r"[A-Za-zА-Яа-яЁё]{3,}", str(n))} if isinstance(n, str) else set()
                for piece in _split(t):
                    st_ = {stem(w) for w in re.findall(r"[A-Za-zА-Яа-яЁё]{3,}", piece)}
                    blocks.append((name, who, n, piece, st_, lab))
                    for s in st_:
                        df[s] = df.get(s, 0) + 1
        _cache.update(key=key, blocks=blocks, df=df, books=books)
    except Exception as e:
        _state["error"] = str(e)[:200]
    finally:
        _state["busy"] = False


def build_async(data_dir, campaign_dir):
    if not _state["busy"]:
        threading.Thread(target=build, args=(data_dir, campaign_dir), name="books", daemon=True).start()


# как говорят за столом → как написано в книгах (русский SRD 5.2)
SYNONYMS = [(r"атак\w* по возможност\w*", "провоцированная атака"), (r"\bхп\b|здоровь\w*", "хиты"),
            (r"\bкд\b|класс\w* брон\w*", "класс доспеха"), (r"\bсейв\w*", "спасбросок"),
            (r"\bперс\w*\b", "персонаж"), (r"\bскилл\w*|навык\w*", "навык"), (r"\bмастер\b", "мастер"),
            (r"\bхил\w*", "лечение хиты"), (r"\bкрит\w*", "критическое попадание")]


def expand(question):
    q = question.lower()
    for pat, rep in SYNONYMS:          # разговорное слово заменяем книжным (чтобы «возможности» не тянуло всё подряд)
        q = re.sub(pat, rep, q)
    return q


def search(question, gm=False, top=6, budget=BUDGET):
    question = expand(question)
    words = [w for w in re.findall(r"[A-Za-zА-Яа-яЁё]{3,}", question) if w.lower() not in STOP]
    q = {stem(w) for w in words}
    blocks = [b for b in _cache["blocks"] if gm or b[1] == "all"]
    n = max(1, len(blocks))
    idf = {t: math.log(1 + n / (1 + _cache["df"].get(t, 0))) for t in q if _cache["df"].get(t)}
    if not idf:
        return []
    scored = []
    low_q = " ".join(w.lower() for w in words)
    for name, who, page, text, st, lab in blocks:
        hit = [t for t in idf if t in st]
        if hit:
            s = sum(idf[t] for t in hit) * (1 + 0.3 * (len(hit) - 1))
            head = [t for t in idf if t in lab]               # слово вопроса в заголовке раздела — это он и есть
            if head:
                s *= 1 + 1.5 * len(head) / len(idf)
            tl = text.lower()
            if len(words) > 1 and low_q in tl:                # вся фраза целиком
                s *= 1.6
            pairs = sum(1 for a, b in zip(words, words[1:]) if f"{a.lower()} {b.lower()}"[:-2] in tl)
            if pairs:                                         # соседние слова вопроса рядом и в тексте
                s *= 1 + 0.5 * pairs
            scored.append((s, name, page, text))
    scored.sort(key=lambda x: -x[0])
    out, used = [], 0
    for s, name, page, text in scored:
        if len(out) >= top or used + len(text) > budget:
            continue
        out.append({"book": name, "page": page, "text": text})
        used += len(text)
    return out


def ref(page):
    return f"с. {page}" if isinstance(page, int) else f"«{page}»"


SYSTEM = ("Ты — справочник по правилам настольной игры D&D для игроков. Отвечай по-русски, коротко и по делу. "
          "Используй ТОЛЬКО отрывки из книг ниже. После каждого правила или цифры ставь ссылку в квадратных скобках — "
          "ту, что стоит над отрывком, например [Книга, с. 12] или [Книга, «Захват»]. Если в отрывках нет ответа — так и скажи: «В книгах не нашёл» — и ничего не выдумывай. "
          "Не пересказывай сюжет кампании и не раскрывай секреты.")


def ask(question, data_dir, campaign_dir, gm=False, llm_url=None):
    """{'answer','sources','ms','model'} или исключение llm.LLMError / ValueError."""
    question = (question or "").strip()[:500]
    if len(question) < 3:
        raise ValueError("Задайте вопрос")
    build(data_dir, campaign_dir)            # быстро, если ничего не изменилось
    if _state["error"]:
        raise ValueError("Книги не прочитались: " + _state["error"])
    if not _cache["blocks"]:
        raise ValueError("Книг пока нет: положите PDF/TXT в папку data\\книги\\игрокам")
    found = search(question, gm=gm)
    if not found:
        return {"answer": "В книгах не нашёл ничего по этим словам — попробуйте спросить иначе.", "sources": [],
                "ms": 0, "model": ""}
    ctx = "\n\n".join(f"--- [{f['book']}, {ref(f['page'])}]\n{f['text']}" for f in found)
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Отрывки из книг:\n{ctx}\n\nВопрос игрока: {question}"}]
    with _ask_lock:
        text, ms, model = llm.chat(msgs, url=llm_url and llm_url.rstrip("/"))
    src = []
    for f in found:
        if {"book": f["book"], "page": f["page"]} not in src:
            src.append({"book": f["book"], "page": f["page"]})
    return {"answer": text, "sources": src, "ms": ms,
            "model": model or ""}


def status(data_dir, campaign_dir, gm=False, llm_url=None):
    build_async(data_dir, campaign_dir)
    url, model = llm.find(llm_url)
    books = [{"name": k, **v} for k, v in _cache["books"].items() if gm or v["who"] == "all"]
    return {"server": bool(url), "model": model or "", "books": books, "indexing": _state["busy"],
            "done": _state["done"], "total": _state["total"], "error": _state["error"]}
