"""MCP-сервер бросков кубика для D&D.

Инструменты:
  roll(expr)            — любое выражение: "d20+5", "2d6+3", "4d6kh3", "d20 adv", "8d6 crit", "2d20kl1-1"
  check(mod, dc, mode)  — проверка/спасбросок d20 против DC: успех/провал, натуральные 1 и 20
  attack(bonus, ac, damage, mode) — атака против КД и урон (крит удваивает кости урона)
  stats(method)         — генерация характеристик персонажа (4d6kh3 ×6 или стандартный набор)

Броски честные: secrets.SystemRandom (системный генератор ОС), без seed.
Запуск: python dice_mcp.py   (stdio — так его подключают Claude Code / Claude Desktop)
"""
import re
import secrets

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

RNG = secrets.SystemRandom()
server = _Server("dice")

MAX_DICE, MAX_SIDES = 100, 1000
TERM_RE = re.compile(r"([+-])?\s*(?:(\d*)d(\d+)(?:(kh|kl|dh|dl)(\d+))?|(\d+))", re.I)


def _roll_term(count, sides, keep=None, keep_n=None, crit=False):
    count = count or 1
    if crit:
        count *= 2
    if not (1 <= count <= MAX_DICE and 2 <= sides <= MAX_SIDES):
        raise ValueError(f"разумные пределы: до {MAX_DICE} костей, от d2 до d{MAX_SIDES}")
    rolls = [RNG.randint(1, sides) for _ in range(count)]
    idx = set(range(count))
    if keep:
        n = max(0, min(keep_n, count))
        high_first = sorted(range(count), key=lambda i: -rolls[i])
        idx = set({"kh": high_first[:n],                      # оставить n лучших
                   "kl": high_first[count - n:],              # оставить n худших
                   "dh": high_first[n:],                      # выбросить n лучших
                   "dl": high_first[:count - n]}[keep])       # выбросить n худших
    shown = ", ".join(str(r) if i in idx else f"~~{r}~~" for i, r in enumerate(rolls))
    return sum(rolls[i] for i in idx), shown, rolls


def evaluate(expr, crit=False):
    """Разбор выражения. Возвращает (итог, расшифровка, натуральный d20 или None)."""
    text = expr.strip().lower().replace(" ", "")
    mode = None
    for word, m in (("adv", "adv"), ("преим", "adv"), ("dis", "dis"), ("помех", "dis")):
        if word in text:
            mode = m
            text = re.sub(word + r"\w*", "", text)
    if "crit" in text or "крит" in text:
        crit = True
        text = re.sub(r"(crit|крит)\w*", "", text)
    text = text.replace("к", "d")
    if mode:  # «d20+5 adv» → «2d20kh1+5»
        text = re.sub(r"(?<!\d)1?d20(?![\d])", "2d20kh1" if mode == "adv" else "2d20kl1", text, count=1)
    pos, total, parts, nat = 0, 0, [], None
    for m in TERM_RE.finditer(text):
        if m.start() != pos:
            raise ValueError(f"не понял выражение «{expr}» около «{text[pos:m.start() + 1]}»")
        pos = m.end()
        sign = -1 if m.group(1) == "-" else 1
        if m.group(3):
            count, sides = int(m.group(2) or 1), int(m.group(3))
            keep, keep_n = (m.group(4) or "").lower() or None, int(m.group(5) or 0)
            value, shown, rolls = _roll_term(count, sides, keep, keep_n, crit)
            if sides == 20 and nat is None and count <= 2:
                nat = value if keep else (rolls[0] if count == 1 else None)
            parts.append(f"{'-' if sign < 0 else '+' if parts else ''}{m.group(0).lstrip('+-')}[{shown}]")
            total += sign * value
        else:
            total += sign * int(m.group(6))
            parts.append(f"{'-' if sign < 0 else '+' if parts else ''}{m.group(6)}")
    if pos != len(text) or not parts:
        raise ValueError(f"не понял выражение «{expr}». Примеры: d20+5, 2d6+3, 4d6kh3, d20 adv")
    return total, " ".join(parts), nat


@server.tool()
def roll(expr: str, reason: str = "") -> str:
    """Бросить кубики. expr — например "d20+5", "2d6+3", "4d6kh3" (оставить 3 лучших),
    "2d20kl1" (худший из двух), "d20+7 adv" / "dis" (преимущество/помеха), "2d8+4 crit" (крит: кости ×2).
    reason — необязательная подпись броска ("атака мечом")."""
    total, detail, nat = evaluate(expr)
    tag = ""
    if nat == 20:
        tag = " · натуральная 20!"
    elif nat == 1:
        tag = " · натуральная 1"
    head = f"🎲 {reason}: " if reason else "🎲 "
    return f"{head}{expr} → {detail} = **{total}**{tag}"


@server.tool()
def check(mod: int, dc: int, mode: str = "normal", reason: str = "") -> str:
    """Проверка или спасбросок: d20 + mod против DC. mode: normal / adv / dis.
    Натуральная 20 и 1 отмечаются (в 5e для проверок они не автоуспех — решает мастер)."""
    expr = f"d20{mod:+d}" + (" adv" if mode == "adv" else " dis" if mode == "dis" else "")
    total, detail, nat = evaluate(expr)
    result = "успех" if total >= dc else "провал"
    extra = " · натуральная 20" if nat == 20 else " · натуральная 1" if nat == 1 else ""
    head = f"🎲 {reason}: " if reason else "🎲 Проверка: "
    return f"{head}{detail} = {total} против DC {dc} → **{result}**{extra}"


@server.tool()
def attack(bonus: int, ac: int, damage: str, mode: str = "normal", reason: str = "") -> str:
    """Атака: d20 + bonus против КД; при попадании бросок урона damage (например "1d8+3").
    Натуральная 20 — крит (кости урона удваиваются), натуральная 1 — промах. mode: normal / adv / dis."""
    expr = f"d20{bonus:+d}" + (" adv" if mode == "adv" else " dis" if mode == "dis" else "")
    total, detail, nat = evaluate(expr)
    crit, fumble = nat == 20, nat == 1
    hit = crit or (not fumble and total >= ac)
    head = f"🎲 {reason}: " if reason else "🎲 Атака: "
    line = f"{head}{detail} = {total} против КД {ac} → " + ("**КРИТ!**" if crit else "**попадание**" if hit else "промах (нат. 1)" if fumble else "промах")
    if hit:
        dmg, ddetail, _ = evaluate(damage, crit=crit)
        line += f"\n💥 Урон{' (крит)' if crit else ''}: {ddetail} = **{max(0, dmg)}**"
    return line


@server.tool()
def stats(method: str = "4d6kh3") -> str:
    """Характеристики нового персонажа. method: "4d6kh3" (6 бросков, 3 лучших из 4),
    "3d6" (классика по-жёсткому) или "standard" (стандартный набор 15,14,13,12,10,8)."""
    if method == "standard":
        return "Стандартный набор: 15, 14, 13, 12, 10, 8 — распредели по характеристикам."
    lines, values = [], []
    for i in range(6):
        total, detail, _ = evaluate(method)
        values.append(total)
        lines.append(f"{i + 1}. {detail} = {total}")
    return "\n".join(lines) + f"\nИтог: {sorted(values, reverse=True)} · сумма {sum(values)}"


if __name__ == "__main__":
    server.run()
