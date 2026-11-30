"""Кубы: честный генератор (SystemRandom) и строки 🎲 в формате игры.

Выражения: 2d6+4, d20+9, 1d8+3+2d10, 4d6kh3 (лучшие 3), 2d20kl1 (худший).
На крите кубики урона бросаются вдвое (модификаторы — нет).
"""
import random
import re

RNG = random.SystemRandom()
TERM = re.compile(r"([+-]?)\s*(?:(\d*)\s*[dдк]\s*(\d+)(?:\s*(kh|kl)\s*(\d+))?|(\d+))", re.I)
MAX_DICE = 200


class DiceError(ValueError):
    pass


def roll(expr, crit=False, rng=None):
    """'2d6+4' → (итог, детали «6 + 1 + 4»). Бросает DiceError на непонятное выражение."""
    if rng is None:
        rng = RNG
    s = str(expr or "").replace(" ", "")
    if not s:
        raise DiceError("пустой бросок")
    pos, total, parts, n_dice = 0, 0, [], 0
    for m in TERM.finditer(s):
        if m.start() != pos:
            raise DiceError(f"не понял бросок «{expr}»")
        pos = m.end()
        sign = -1 if m.group(1) == "-" else 1
        if m.group(3):
            n = int(m.group(2) or 1) * (2 if crit else 1)
            sides = int(m.group(3))
            if not (1 <= n <= MAX_DICE and 2 <= sides <= 1000):
                raise DiceError(f"слишком большой бросок «{expr}»")
            n_dice += n
            rolls = [rng.randint(1, sides) for _ in range(n)]
            keep = rolls
            if m.group(4):
                k = max(1, min(n, int(m.group(5))))
                keep = sorted(rolls, reverse=m.group(4).lower() == "kh")[:k]
            total += sign * sum(keep)
            shown = [str(r) for r in rolls] if keep is rolls else [f"{r}" for r in rolls]
            parts.append(("−" if sign < 0 else "") + " + ".join(shown))
        else:
            v = int(m.group(6))
            total += sign * v
            parts.append(("−" if sign < 0 else "") + str(v))
    if pos != len(s):
        raise DiceError(f"не понял бросок «{expr}»")
    if n_dice > MAX_DICE:
        raise DiceError("слишком много кубиков")
    return total, " + ".join(parts).replace("+ −", "− ")


def d20(mod=0, adv=False, dis=False, rng=None):
    """Проверка d20. → (натуральный, итог, текст «d20: 18 и 12 → 18 · модификатор +5 · итого 23»)."""
    if rng is None:
        rng = RNG
    a = rng.randint(1, 20)
    if adv != dis:
        b = rng.randint(1, 20)
        nat = max(a, b) if adv else min(a, b)
        dtext = f"d20: {a} и {b} → {nat}"
    else:
        nat = a
        dtext = f"d20: {a}"
    tot = nat + mod
    return nat, tot, f"{dtext} · модификатор {mod:+d} · итого {tot}"


def mod_of(score):
    """Модификатор характеристики: 16 → +3."""
    try:
        return (int(score) - 10) // 2
    except (TypeError, ValueError):
        return 0
