"""Фигурки для фишек поля боя (DnD Clode) — низкополигональные миниатюры в Blender 5.x.

Запуск Blender из корня проекта:
    ns = {}; exec(open("tools/blender_tokens.py", encoding="utf-8").read(), ns)
    ns["render_tokens"]()              # все
    ns["render_tokens"](["knight"])    # выбранные
Картинки: web/assets/tokens/<имя>.png, 256×256, вид спереди-сверху, прозрачный фон.
На поле: add them "Латник" icon=knight → в кружке фишки рисуется эта фигурка.
"""
import math
import os

import bpy
from mathutils import Vector

HERE = os.path.abspath(os.environ.get("DND_CLODE_TOOLS", "tools"))
if not os.path.isdir(HERE) and "__file__" in globals():
    HERE = os.path.dirname(os.path.abspath(__file__))
_PROPS = os.path.join(HERE, "blender_props.py")
exec(open(_PROPS, encoding="utf-8").read(), globals())          # mat, cyl, ico, box, clear, R, KEEP…
TOK_OUT = os.path.join(os.path.dirname(HERE), "web", "assets", "tokens")   # noqa: F821
KEEP.update({"TokCam", "TokKey", "TokRim"})                                 # noqa: F821


def setup_tokens():
    setup()                                    # noqa: F821  общие настройки рендера
    os.makedirs(TOK_OUT, exist_ok=True)
    sc = bpy.context.scene
    sc.render.resolution_x = sc.render.resolution_y = 256
    cam = bpy.data.objects.get("TokCam")
    if not cam:
        cam = bpy.data.objects.new("TokCam", bpy.data.cameras.new("TokCam"))
        sc.collection.objects.link(cam)
    cam.data.type = 'PERSP'
    cam.data.lens = 50
    cam.location = (0, -2.25, 1.55)
    d = Vector((0, 0, 0.6)) - cam.location
    cam.rotation_mode = 'QUATERNION'
    cam.rotation_quaternion = d.to_track_quat('-Z', 'Y')
    sc.camera = cam
    for name, energy, loc in (("TokKey", 180, (-2.2, -2.6, 3.2)), ("TokRim", 160, (2.4, 2.2, 2.4))):
        l = bpy.data.objects.get(name)
        if not l:
            l = bpy.data.objects.new(name, bpy.data.lights.new(name, 'AREA'))
            sc.collection.objects.link(l)
        l.data.energy = energy
        l.data.size = 2.5
        l.location = loc
        dd = Vector((0, 0, 0.6)) - Vector(loc)
        l.rotation_mode = 'QUATERNION'
        l.rotation_quaternion = dd.to_track_quat('-Z', 'Y')
    g = bpy.data.objects.get("ShadowCatcher")
    if g:
        g.hide_render = True                    # фигурки — без земли и тени


def finish_tokens():
    bpy.context.scene.camera = bpy.data.objects.get("PropCam")
    g = bpy.data.objects.get("ShadowCatcher")
    if g:
        g.hide_render = False
    for n in ("TokKey", "TokRim"):
        o = bpy.data.objects.get(n)
        if o:
            o.hide_render = True


def lights_on():
    for n in ("TokKey", "TokRim"):
        o = bpy.data.objects.get(n)
        if o:
            o.hide_render = False


# ---------- части тела ----------
SKIN = (0.78, 0.6, 0.48)


def humanoid(body_col, skin=SKIN, h=1.0, bulk=1.0, robe=False, head=True, arms=True):
    """Стоящая фигура: ноги, туловище, руки, голова. Возвращает высоту плеч и головы."""
    b = mat(f"body{body_col}", body_col)
    sk = mat(f"skin{skin}", skin, 0.6)
    if robe:
        cyl((0, 0, 0.32 * h), 0.3 * bulk, 0.64 * h, b, v=10, r2=0.17 * bulk)
    else:
        for s in (-1, 1):
            cyl((s * 0.09 * bulk, 0, 0.2 * h), 0.065 * bulk, 0.4 * h, b, v=7)
    cyl((0, 0, 0.58 * h), 0.19 * bulk, 0.38 * h, b, v=9, r2=0.15 * bulk)
    if arms:
        for s in (-1, 1):
            cyl((s * 0.23 * bulk, 0, 0.56 * h), 0.055 * bulk, 0.34 * h, b, rot=(0, s * 0.2, 0), v=7)
            ico((s * 0.26 * bulk, 0, 0.38 * h), 0.055 * bulk, sk)
    if head:
        ico((0, 0, 0.88 * h), 0.12 * bulk ** 0.5, sk, sub=2)
    return 0.72 * h, 0.88 * h


def sword(x, z, col=(0.75, 0.76, 0.8)):
    box((x, -0.05, z + 0.28), (0.035, 0.012, 0.5), mat("blade", col, 0.25, 0.9))
    box((x, -0.05, z + 0.02), (0.14, 0.03, 0.03), mat("guard", (0.6, 0.45, 0.15), 0.4, 0.8))


def eyes(z, col=(1.0, 0.2, 0.1), y=-0.1, sep=0.045, strength=8):
    m = mat(f"eye{col}", col, emit=col, emit_strength=strength)
    for s in (-1, 1):
        ico((s * sep, y, z), 0.022, m, sub=1)


def turn(deg):
    """Повернуть всю фигуру вокруг вертикали (четвероногих — боком к камере)."""
    a = math.radians(deg)
    for o in bpy.context.scene.objects:
        if o.name in KEEP:                                                            # noqa: F821
            continue
        x, y = o.location.x, o.location.y
        o.location.x, o.location.y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
        o.rotation_euler.z += a


# ---------- фигуры ----------
def t_knight():
    humanoid((0.62, 0.64, 0.7))
    steel = mat("steel", (0.7, 0.72, 0.78), 0.3, 0.9)
    ico((0, 0, 0.9), 0.14, steel, sub=2, scale=(1, 1, 1.15))
    box((0, -0.12, 0.88), (0.16, 0.02, 0.035), mat("visor", (0.05, 0.05, 0.06)))
    box((0, 0, 1.08), (0.02, 0.16, 0.08), mat("plume", (0.7, 0.1, 0.1)))
    sword(0.27, 0.36)
    sh = cyl((-0.3, -0.06, 0.55), 0.2, 0.04, mat("shield", (0.15, 0.25, 0.55), 0.5), rot=(math.radians(90), 0, 0.25), v=16)
    cyl((-0.3, -0.085, 0.55), 0.07, 0.03, mat("shieldboss", (0.85, 0.7, 0.2), 0.3, 0.9), rot=(math.radians(90), 0, 0.25), v=12)


def t_soldier():
    humanoid((0.45, 0.42, 0.4))
    steel = mat("steel", (0.7, 0.72, 0.78), 0.3, 0.9)
    cyl((0, 0, 0.97), 0.13, 0.1, steel, v=12, r2=0.05)
    box((-0.29, -0.08, 0.5), (0.34, 0.05, 0.6), mat("tower", (0.55, 0.12, 0.1), 0.6), rot=(0, 0, 0.2))
    cyl((0.27, -0.02, 0.75), 0.018, 1.3, mat("spear", (0.4, 0.28, 0.15)), v=6)
    cyl((0.27, -0.02, 1.45), 0.04, 0.16, steel, v=6, r2=0.0)


def t_skeleton():
    bone = mat("bone", (0.88, 0.85, 0.75), 0.5)
    for s in (-1, 1):
        cyl((s * 0.08, 0, 0.22), 0.025, 0.44, bone, v=6)
        cyl((s * 0.21, 0, 0.58), 0.022, 0.36, bone, rot=(0, s * 0.25, 0), v=6)
    cyl((0, 0, 0.6), 0.025, 0.4, bone, v=6)
    for i in range(4):
        bpy.ops.mesh.primitive_torus_add(major_radius=0.12 - i * 0.012, minor_radius=0.014, location=(0, 0, 0.5 + i * 0.07))
        finish(bpy.context.active_object, bone)                                     # noqa: F821
    cyl((0, 0, 0.42), 0.1, 0.05, bone, v=8)
    ico((0, 0, 0.9), 0.12, bone, sub=2, scale=(0.9, 1, 1))
    for s in (-1, 1):
        ico((s * 0.045, -0.095, 0.92), 0.035, mat("socket", (0.02, 0.02, 0.02)))
    eyes(0.92, (0.4, 0.9, 1.0), y=-0.12)
    sword(0.25, 0.3, (0.5, 0.45, 0.4))


def t_zombie():
    humanoid((0.35, 0.28, 0.2), skin=(0.45, 0.55, 0.35), arms=False)
    sk = mat("zskin", (0.45, 0.55, 0.35), 0.7)
    for s in (-1, 1):
        cyl((s * 0.2, -0.17, 0.66), 0.05, 0.36, sk, rot=(math.radians(80), 0, s * 0.15), v=7)
    eyes(0.9, (0.9, 0.9, 0.3), y=-0.11, strength=3)
    box((0.1, -0.15, 0.58), (0.12, 0.02, 0.18), mat("rag", (0.25, 0.2, 0.15)))


def t_mage():
    humanoid((0.18, 0.22, 0.55), robe=True)
    hat = mat("mhat", (0.15, 0.18, 0.48))
    cyl((0, 0, 0.98), 0.24, 0.04, hat, v=16)
    cyl((0.02, 0, 1.18), 0.13, 0.42, hat, v=10, r2=0.0)
    cyl((0.3, -0.04, 0.6), 0.022, 1.2, mat("staff", (0.35, 0.22, 0.12)), v=6)
    ico((0.3, -0.04, 1.24), 0.08, mat("orb", (0.4, 0.7, 1.0), emit=(0.3, 0.65, 1.0), emit_strength=12), sub=2)
    box((0, -0.11, 0.62), (0.05, 0.02, 0.3), mat("trim", (0.85, 0.7, 0.25), 0.3, 0.8))


def t_priest():
    humanoid((0.88, 0.86, 0.8), robe=True)
    gold = mat("gold", (0.9, 0.72, 0.25), 0.3, 0.9)
    cyl((0, 0, 1.06), 0.1, 0.22, gold, v=4, r2=0.04)
    box((0, -0.115, 0.6), (0.08, 0.02, 0.42), mat("stole", (0.7, 0.15, 0.15)))
    cyl((-0.3, -0.04, 0.6), 0.022, 1.2, gold, v=6)
    cyl((-0.3, -0.04, 1.26), 0.11, 0.03, mat("sun", (1, 0.85, 0.3), emit=(1, 0.8, 0.3), emit_strength=8),
        rot=(math.radians(90), 0, 0), v=12)


def t_ogre():
    humanoid((0.42, 0.3, 0.18), skin=(0.48, 0.55, 0.3), h=1.15, bulk=1.6)
    sk = mat("oskin", (0.48, 0.55, 0.3), 0.7)
    ico((0, -0.02, 0.62), 0.3, sk, sub=2, scale=(1.1, 0.9, 1))
    eyes(1.0, (1.0, 0.8, 0.2), y=-0.17, sep=0.06, strength=4)
    cyl((0.38, -0.12, 0.6), 0.05, 0.75, mat("club", (0.35, 0.22, 0.1)), rot=(0.3, 0.4, 0), v=7, r2=0.11)


def t_dragon():
    red, belly = mat("dred", (0.6, 0.1, 0.08), 0.5), mat("dbelly", (0.85, 0.6, 0.3), 0.6)
    ico((0, 0.05, 0.42), 0.35, red, sub=2, scale=(0.75, 1.2, 0.7))
    ico((0, -0.08, 0.36), 0.25, belly, sub=2, scale=(0.6, 1.0, 0.6))
    cyl((0, -0.32, 0.72), 0.1, 0.5, red, rot=(math.radians(-35), 0, 0), v=8, r2=0.07)
    ico((0, -0.48, 0.98), 0.14, red, sub=2, scale=(0.8, 1.4, 0.7))
    for s in (-1, 1):
        cyl((s * 0.06, -0.42, 1.1), 0.025, 0.18, mat("horn", (0.85, 0.8, 0.7)), rot=(-0.6, s * 0.3, 0), v=5, r2=0.0)
    eyes(1.02, (1.0, 0.85, 0.1), y=-0.6, sep=0.06)
    wing = mat("dwing", (0.45, 0.07, 0.07), 0.6)
    for s in (-1, 1):
        cyl((s * 0.5, 0.1, 0.78), 0.45, 0.02, wing, rot=(0, s * math.radians(-60), 0), v=3)
    cyl((0, 0.55, 0.28), 0.12, 0.6, red, rot=(math.radians(70), 0, 0), v=7, r2=0.0)
    for s in (-1, 1):
        for fy in (-0.18, 0.28):
            cyl((s * 0.2, fy, 0.12), 0.06, 0.24, red, v=6)


def t_wolf():
    fur, dark = mat("wfur", (0.45, 0.43, 0.42), 0.8), mat("wdark", (0.25, 0.24, 0.24))
    ico((0, 0.05, 0.4), 0.22, fur, sub=2, scale=(0.75, 1.5, 0.75))
    ico((0, -0.32, 0.55), 0.13, fur, sub=2, scale=(0.9, 1.2, 0.9))
    cyl((0, -0.46, 0.52), 0.06, 0.14, dark, rot=(math.radians(90), 0, 0), v=6)
    for s in (-1, 1):
        cyl((s * 0.07, -0.3, 0.7), 0.04, 0.1, fur, v=4, r2=0.0)
        for fy in (-0.2, 0.25):
            cyl((s * 0.1, fy, 0.15), 0.035, 0.3, fur, v=6)
    cyl((0, 0.42, 0.45), 0.05, 0.3, fur, rot=(math.radians(55), 0, 0), v=6, r2=0.02)
    eyes(0.6, (1.0, 0.85, 0.2), y=-0.43, sep=0.05, strength=5)
    turn(-60)


def t_goblin():
    humanoid((0.35, 0.28, 0.16), skin=(0.42, 0.6, 0.25), h=0.72)
    sk = mat("gskin", (0.42, 0.6, 0.25), 0.6)
    for s in (-1, 1):
        cyl((s * 0.14, 0, 0.66), 0.05, 0.16, sk, rot=(0, s * math.radians(80), 0), v=4, r2=0.0)
    eyes(0.65, (1.0, 0.9, 0.1), y=-0.09, sep=0.04, strength=4)
    box((0.2, -0.05, 0.38), (0.025, 0.01, 0.22), mat("blade", (0.75, 0.76, 0.8), 0.25, 0.9))


def t_archer():
    humanoid((0.22, 0.35, 0.18))
    hood = mat("hood", (0.2, 0.32, 0.16))
    ico((0, 0.02, 0.92), 0.15, hood, sub=2, scale=(1, 1.1, 1.1))
    bpy.ops.mesh.primitive_torus_add(major_radius=0.32, minor_radius=0.018, location=(-0.28, -0.05, 0.62),
                                     rotation=(0, math.radians(90), 0))
    o = bpy.context.active_object
    finish(o, mat("bow", (0.4, 0.25, 0.12)))                                          # noqa: F821
    o.scale = (1, 0.45, 1)
    cyl((0.12, 0.12, 0.7), 0.06, 0.32, mat("quiver", (0.35, 0.2, 0.1)), rot=(0.3, 0, 0), v=8)


def t_cultist():
    humanoid((0.35, 0.05, 0.08), robe=True)
    hood = mat("chood", (0.3, 0.04, 0.06))
    cyl((0, 0.02, 0.95), 0.15, 0.32, hood, v=8, r2=0.02)
    eyes(0.9, (1.0, 0.15, 0.1), y=-0.12, sep=0.04)
    box((0.22, -0.12, 0.5), (0.02, 0.01, 0.18), mat("dagger", (0.75, 0.76, 0.8), 0.25, 0.9))


def t_ghost():
    g = mat("ghost", (0.75, 0.88, 1.0), 0.3, emit=(0.55, 0.75, 1.0), emit_strength=1.6)
    cyl((0, 0, 0.45), 0.28, 0.8, g, v=12, r2=0.14)
    ico((0, 0, 0.95), 0.16, g, sub=2)
    for s in (-1, 1):
        cyl((s * 0.27, -0.08, 0.62), 0.05, 0.38, g, rot=(math.radians(40), s * 0.5, 0), v=6, r2=0.02)
    eyes(0.97, (0.05, 0.05, 0.1), y=-0.15, sep=0.05, strength=0)


def t_beast():
    """Большая кошка (пантера/рысь)."""
    fur, dark = mat("pfur", (0.12, 0.11, 0.13), 0.6), mat("pnose", (0.3, 0.2, 0.2))
    ico((0, 0.05, 0.38), 0.22, fur, sub=2, scale=(0.7, 1.6, 0.7))
    ico((0, -0.33, 0.52), 0.13, fur, sub=2)
    cyl((0, -0.44, 0.5), 0.05, 0.08, dark, rot=(math.radians(90), 0, 0), v=6)
    for s in (-1, 1):
        cyl((s * 0.08, -0.3, 0.66), 0.045, 0.09, fur, v=3, r2=0.0)
        for fy in (-0.2, 0.28):
            cyl((s * 0.1, fy, 0.14), 0.04, 0.28, fur, v=6)
    cyl((0, 0.5, 0.42), 0.035, 0.5, fur, rot=(math.radians(40), 0, 0), v=6, r2=0.02)
    eyes(0.56, (0.6, 1.0, 0.3), y=-0.43, sep=0.05, strength=6)
    turn(-60)


TOKENS = {k[2:]: v for k, v in dict(globals()).items() if k.startswith("t_")}


def render_tokens(names=None):
    setup_tokens()
    lights_on()
    sc = bpy.context.scene
    done = []
    try:
        for n in names or sorted(TOKENS):
            clear()                                                                   # noqa: F821
            R.seed(sum(map(ord, n)))                                                  # noqa: F821
            TOKENS[n]()
            sc.render.filepath = os.path.join(TOK_OUT, n + ".png")
            bpy.ops.render.render(write_still=True)
            done.append(n)
    finally:
        clear()                                                                       # noqa: F821
        finish_tokens()
    return done
