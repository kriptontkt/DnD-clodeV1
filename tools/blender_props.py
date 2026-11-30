"""Декорации поля боя для DnD Clode — модели и рендер в Blender (5.x).

Запуск Blender из корня проекта (или задайте DND_CLODE_TOOLS для поиска скриптов):
    exec(open("tools/blender_props.py", encoding="utf-8").read())
    render_all()                 # все декорации
    render_all(["stalag"])       # только выбранные
Картинки: web/assets/props/<имя>.png, 256×256, вид сверху, тень вправо-вниз, прозрачный фон.
Кадр = 1,3 клетки (клетка = 1 м в сцене). Масштаб на поле — SPRITE_K в web/board.js.
Сцена не сбрасывается к заводским настройкам (это выключает аддоны) — удаляются только свои объекты.
"""
import math
import os
import random

import bpy
from mathutils import Vector, Matrix

HERE = os.path.abspath(os.environ.get("DND_CLODE_TOOLS", "tools"))
if not os.path.isdir(HERE) and "__file__" in globals():
    HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "web", "assets", "props")
KEEP = {"PropCam", "PropSun", "ShadowCatcher"}
R = random.Random(7)


def setup():
    os.makedirs(OUT, exist_ok=True)
    sc = bpy.context.scene
    for o in list(sc.objects):
        if o.name not in KEEP:
            bpy.data.objects.remove(o, do_unlink=True)
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = 40
    sc.cycles.use_denoising = True
    sc.render.film_transparent = True
    sc.render.resolution_x = sc.render.resolution_y = 256
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    try:
        sc.view_settings.view_transform = 'AgX'
        sc.view_settings.look = 'AgX - Punchy'
    except Exception:
        sc.view_settings.view_transform = 'Standard'
    if not sc.world:
        sc.world = bpy.data.worlds.new("PropsWorld")
    nt = sc.world.node_tree
    if nt:
        bg = next((n for n in nt.nodes if n.bl_idname == 'ShaderNodeBackground'), None) or nt.nodes.new('ShaderNodeBackground')
        out = next((n for n in nt.nodes if n.bl_idname == 'ShaderNodeOutputWorld'), None) or nt.nodes.new('ShaderNodeOutputWorld')
        nt.links.new(bg.outputs[0], out.inputs[0])
        bg.inputs[0].default_value = (0.78, 0.82, 0.9, 1)
        bg.inputs[1].default_value = 0.45
    cam = bpy.data.objects.get("PropCam")
    if not cam:
        cam = bpy.data.objects.new("PropCam", bpy.data.cameras.new("PropCam"))
        sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = 1.3
    cam.location = (0, 0, 10)
    cam.rotation_euler = (0, 0, 0)
    sun = bpy.data.objects.get("PropSun")
    if not sun:
        sun = bpy.data.objects.new("PropSun", bpy.data.lights.new("PropSun", 'SUN'))
        sc.collection.objects.link(sun)
    sun.data.energy = 2.8
    sun.data.angle = math.radians(8)
    sun.rotation_mode = 'QUATERNION'
    sun.rotation_quaternion = Vector((0.55, -0.55, -2.4)).normalized().to_track_quat('-Z', 'Y')
    if not bpy.data.objects.get("ShadowCatcher"):
        bpy.ops.mesh.primitive_plane_add(size=4, location=(0, 0, 0))
        g = bpy.context.active_object
        g.name = "ShadowCatcher"
        g.is_shadow_catcher = True


# ---------- помощники ----------
def mat(name, col, rough=0.8, metal=0.0, emit=None, emit_strength=6.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    p = next(n for n in m.node_tree.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled')
    p.inputs['Base Color'].default_value = (*col, 1)
    p.inputs['Roughness'].default_value = rough
    p.inputs['Metallic'].default_value = metal
    if emit:
        p.inputs['Emission Color'].default_value = (*emit, 1)
        p.inputs['Emission Strength'].default_value = emit_strength
    return m


def clear():
    for o in list(bpy.context.scene.objects):
        if o.name not in KEEP:
            bpy.data.objects.remove(o, do_unlink=True)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)


def finish(o, m, flat=True, jitter=0.0):
    o.data.materials.clear()
    o.data.materials.append(m)
    if jitter:
        for v in o.data.vertices:
            v.co += Vector((R.uniform(-1, 1), R.uniform(-1, 1), R.uniform(-1, 1))) * jitter
    for p in o.data.polygons:
        p.use_smooth = not flat
    return o


def ico(loc, r, m, sub=1, scale=(1, 1, 1), jitter=0.0):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=sub, radius=r, location=loc)
    o = bpy.context.active_object
    o.scale = scale
    return finish(o, m, jitter=jitter * r)


def cyl(loc, r, d, m, rot=(0, 0, 0), v=8, r2=None):
    if r2 is None:
        bpy.ops.mesh.primitive_cylinder_add(vertices=v, radius=r, depth=d, location=loc, rotation=rot)
    else:
        bpy.ops.mesh.primitive_cone_add(vertices=v, radius1=r, radius2=r2, depth=d, location=loc, rotation=rot)
    return finish(bpy.context.active_object, m)


def box(loc, size, m, rot=(0, 0, 0), bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    if bevel:
        md = o.modifiers.new("b", 'BEVEL')
        md.width = bevel
        md.segments = 1
    return finish(o, m)


def leaves():
    return [mat("leaf1", (0.12, 0.30, 0.08)), mat("leaf2", (0.18, 0.40, 0.10)), mat("leaf3", (0.24, 0.48, 0.13))]


def bark():
    return mat("bark", (0.24, 0.15, 0.08))


def stone():
    return mat("stone", (0.52, 0.5, 0.48))


# ---------- модели ----------
def b_tree():
    cyl((0, 0, 0.25), 0.06, 0.5, bark())
    ls = leaves()
    for i in range(7):
        a = i / 7 * 6.283 + R.uniform(-.3, .3)
        d = 0.0 if i == 0 else R.uniform(0.12, 0.2)
        ico((math.cos(a) * d, math.sin(a) * d, R.uniform(0.55, 0.72)), R.uniform(0.2, 0.28), ls[i % 3], jitter=0.12)


def b_pine():
    cyl((0, 0, 0.15), 0.05, 0.3, bark())
    ls = [mat("pine1", (0.07, 0.22, 0.12)), mat("pine2", (0.10, 0.28, 0.15)), mat("pine3", (0.14, 0.35, 0.19))]
    for k, (r, z) in enumerate([(0.46, 0.35), (0.34, 0.6), (0.2, 0.85)]):
        cyl((0, 0, z), r, 0.35, ls[k], v=9, r2=0.02)
        bpy.context.active_object.rotation_euler.z = k * 0.4


def b_palm():
    trunk = mat("palmtrunk", (0.35, 0.25, 0.14))
    for i in range(5):
        cyl((i * 0.03, 0, 0.1 + i * 0.18), 0.05 - i * 0.004, 0.2, trunk)
    fr = mat("frond", (0.22, 0.50, 0.12))
    for i in range(7):
        a = i / 7 * 6.283
        o = cyl((0.12 + math.cos(a) * 0.24, math.sin(a) * 0.24, 0.92), 0.09, 0.5, fr, rot=(0, math.radians(80), a), v=4, r2=0.0)
        o.scale = (1, 0.35, 1)


def b_deadtree():
    bk = mat("deadbark", (0.30, 0.26, 0.23))
    cyl((0, 0, 0.3), 0.1, 0.6, bk, r2=0.06, v=7)
    for i in range(6):
        a = i / 6 * 6.283 + R.uniform(-.3, .3)
        cyl((math.cos(a) * 0.2, math.sin(a) * 0.2, 0.52 + R.uniform(0, .1)), 0.045, 0.5, bk, rot=(0, math.radians(70), a), r2=0.012, v=6)
        b2 = a + R.uniform(.4, .8)
        cyl((math.cos(a) * 0.36 + math.cos(b2) * 0.08, math.sin(a) * 0.36 + math.sin(b2) * 0.08, 0.6), 0.02, 0.22, bk,
            rot=(0, math.radians(75), b2), r2=0.004, v=5)


def b_bush():
    ls = leaves()
    for i in range(6):
        a = i / 6 * 6.283
        ico((math.cos(a) * 0.16, math.sin(a) * 0.16, 0.14), R.uniform(0.12, 0.17), ls[i % 3], jitter=0.15)
    ico((0, 0, 0.2), 0.16, ls[2], jitter=0.15)


def b_reeds():
    m1, m2 = mat("reed1", (0.45, 0.48, 0.18)), mat("reed2", (0.55, 0.45, 0.2))
    for i in range(22):
        x, y = R.uniform(-.35, .35), R.uniform(-.35, .35)
        cyl((x, y, 0.3), 0.012, 0.6, m1 if i % 3 else m2, rot=(R.uniform(-.3, .3), R.uniform(-.3, .3), 0), v=5)


def _rock(r, col, z=0.6, rough=0.85, n=1):
    m = mat("rock%.2f" % sum(col), col, rough)
    for i in range(n):
        off = (R.uniform(-.12, .12), R.uniform(-.12, .12), 0) if i else (0, 0, 0)
        rr = r * (1 if i == 0 else R.uniform(.45, .65))
        ico((off[0], off[1], rr * z * 0.7), rr, m, sub=2, scale=(1, R.uniform(.8, 1), z), jitter=0.22)


def b_rock():
    _rock(0.2, (0.42, 0.41, 0.43), n=2)


def b_boulder():
    _rock(0.4, (0.40, 0.39, 0.41), z=0.75, n=3)


def b_icerock():
    _rock(0.38, (0.62, 0.82, 0.92), z=0.8, rough=0.15, n=3)


def b_cliff():
    m = mat("cliff", (0.27, 0.26, 0.29))
    for i in range(5):
        o = box((R.uniform(-.15, .15), R.uniform(-.15, .15), 0.3 + i * 0.08),
                (R.uniform(.55, .7), R.uniform(.55, .7), .6 - i * .08), m, rot=(0, 0, R.uniform(0, 1)))
        finish(o, m, jitter=0.04)


def b_log():
    m, e = bark(), mat("logend", (0.62, 0.45, 0.25))
    cyl((0, 0, 0.12), 0.12, 0.85, m, rot=(0, math.radians(90), 0.5), v=10)
    for s in (-1, 1):
        cyl((s * 0.43 * math.cos(0.5), s * 0.43 * math.sin(0.5), 0.12), 0.105, 0.02, e, rot=(0, math.radians(90), 0.5), v=10)


def b_stump():
    cyl((0, 0, 0.1), 0.2, 0.2, bark(), v=10)
    cyl((0, 0, 0.205), 0.18, 0.01, mat("logend", (0.62, 0.45, 0.25)), v=10)


def b_cactus():
    m, m2 = mat("cactus", (0.20, 0.45, 0.18)), mat("cactus2", (0.28, 0.55, 0.22))
    cyl((0, 0, 0.35), 0.15, 0.7, m, v=10)
    ico((0, 0, 0.7), 0.15, m2, sub=2)
    for s, h in ((-1, 0.5), (1, 0.38)):
        cyl((s * 0.27, 0, h), 0.09, 0.3, m, v=8)
        ico((s * 0.27, 0, h + 0.15), 0.09, m2, sub=2)
        cyl((s * 0.15, 0, h - 0.12), 0.08, 0.22, m, rot=(0, math.radians(90), 0), v=8)
    ico((0, 0, 0.84), 0.05, mat("cflower", (0.9, 0.35, 0.5)))


def b_crate():
    w, d = mat("crate", (0.55, 0.38, 0.18)), mat("crateedge", (0.32, 0.2, 0.09))
    box((0, 0, 0.3), (0.62, 0.62, 0.6), w, bevel=0.02)
    for s in (-1, 1):
        box((s * 0.29, 0, 0.61), (0.05, 0.62, 0.03), d)
        box((0, s * 0.29, 0.61), (0.62, 0.05, 0.03), d)
    box((0, 0, 0.61), (0.85, 0.05, 0.025), d, rot=(0, 0, math.radians(45)))


def b_barrel():
    w, b = mat("barrel", (0.42, 0.27, 0.13)), mat("band", (0.25, 0.25, 0.27), 0.4, 0.8)
    cyl((0, 0, 0.3), 0.27, 0.6, w, v=14)
    for z in (0.12, 0.48):
        cyl((0, 0, z), 0.285, 0.04, b, v=14)
    cyl((0, 0, 0.6), 0.2, 0.01, mat("barreltop", (0.5, 0.33, 0.16)), v=14)


def b_pillar():
    s, s2 = stone(), mat("stonecap", (0.6, 0.58, 0.56))
    cyl((0, 0, 0.45), 0.3, 0.9, s, v=12)
    cyl((0, 0, 0.93), 0.38, 0.08, s2, v=12)
    cyl((0, 0, 0.99), 0.33, 0.05, s2, v=12)
    for i in range(12):
        a = i / 12 * 6.283
        cyl((math.cos(a) * 0.3, math.sin(a) * 0.3, 0.45), 0.025, 0.88, mat("flute", (0.42, 0.4, 0.39)), v=5)


def b_statue():
    s, s2 = stone(), mat("stone2", (0.62, 0.6, 0.58))
    box((0, 0, 0.15), (0.7, 0.7, 0.3), s, bevel=0.02)
    cyl((0, 0, 0.55), 0.14, 0.5, s2, v=8, r2=0.1)
    ico((0, 0, 0.9), 0.11, s2)
    for k in (-1, 1):
        cyl((k * 0.18, 0, 0.62), 0.04, 0.35, s2, rot=(0, k * 0.4, 0), v=6)


def b_ruin():
    s = mat("ruin", (0.45, 0.42, 0.37))
    for i in range(4):
        box((-0.3 + i * 0.18, -0.3, 0.15 + (i % 2) * 0.1), (0.17, 0.16, 0.3 + (i % 2) * 0.2), s)
    for i in range(3):
        box((-0.3, -0.12 + i * 0.18, 0.12), (0.16, 0.17, 0.24 - i * 0.05), s)
    box((0.2, 0.2, 0.05), (0.2, 0.14, 0.1), s, rot=(0, 0, 0.6))


def b_grave():
    box((0, 0.05, 0.25), (0.36, 0.1, 0.5), mat("grave", (0.5, 0.49, 0.5)), bevel=0.03)
    box((0, -0.15, 0.03), (0.4, 0.45, 0.06), mat("dirt", (0.25, 0.19, 0.13)))


def b_tent():
    cyl((0, 0, 0.35), 0.62, 0.7, mat("tent", (0.55, 0.18, 0.12)), v=4, r2=0.01)
    bpy.context.active_object.rotation_euler.z = math.radians(45)


def b_fire():
    for a in (0, 1.05, 2.1):
        cyl((0, 0, 0.06), 0.04, 0.5, bark(), rot=(0, math.radians(85), a), v=6)
    for i in range(9):
        a = i / 9 * 6.283
        ico((math.cos(a) * 0.32, math.sin(a) * 0.32, 0.04), 0.07, stone(), jitter=0.2)
    cyl((0, 0, 0.2), 0.14, 0.35, mat("flame", (1.0, 0.45, 0.1), emit=(1.0, 0.42, 0.08)), v=6, r2=0.0)
    cyl((0.03, 0.02, 0.18), 0.07, 0.25, mat("flame2", (1.0, 0.85, 0.3), emit=(1.0, 0.8, 0.25)), v=6, r2=0.0)


def b_well():
    for i in range(12):
        a = i / 12 * 6.283
        box((math.cos(a) * 0.32, math.sin(a) * 0.32, 0.18), (0.17, 0.12, 0.36), stone(), rot=(0, 0, a))
    cyl((0, 0, 0.12), 0.26, 0.02, mat("water", (0.05, 0.15, 0.25), 0.05), v=16)


def b_table():
    w = mat("table", (0.45, 0.3, 0.16))
    box((0, 0, 0.4), (0.8, 0.55, 0.05), w, bevel=0.01)
    for sx in (-1, 1):
        for sy in (-1, 1):
            box((sx * 0.33, sy * 0.21, 0.2), (0.05, 0.05, 0.4), w)
    cyl((0.15, 0.05, 0.45), 0.05, 0.08, mat("mug", (0.6, 0.6, 0.62), 0.3, 0.7), v=8)


def b_mast():
    w = mat("mast", (0.35, 0.23, 0.12))
    cyl((0, 0, 0.75), 0.11, 1.5, w, v=10)
    cyl((0, 0, 1.3), 0.05, 1.2, w, rot=(0, math.radians(90), 0), v=8)
    box((0, 0.04, 1.05), (1.0, 0.03, 0.4), mat("sail", (0.85, 0.82, 0.72)))


def b_boat():
    w, w2 = mat("boat", (0.38, 0.25, 0.12)), mat("boatin", (0.55, 0.4, 0.22))
    ico((0, 0, 0.0), 0.45, w, sub=2, scale=(1, 0.42, 0.35))
    ico((0, 0, 0.05), 0.4, w2, sub=2, scale=(1, 0.36, 0.25))
    box((0, 0, 0.12), (0.06, 0.36, 0.03), w)
    for o in bpy.context.scene.objects:
        if o.name not in KEEP:
            o.rotation_euler.z += 0.5


def b_bones():
    b = mat("bone", (0.85, 0.82, 0.72), 0.5)
    for i in range(5):
        cyl((R.uniform(-.25, .25), R.uniform(-.25, .25), 0.02), 0.02, R.uniform(.2, .35), b,
            rot=(0, math.radians(90), R.uniform(0, 3)), v=6)
    ico((0.1, -0.1, 0.07), 0.08, b, sub=2, scale=(1, 1.2, 0.9))


def b_stalag():
    """Сталагмиты: группа каменных конусов с потёками."""
    ms = [mat("stal1", (0.36, 0.31, 0.27)), mat("stal2", (0.46, 0.41, 0.36)), mat("stal3", (0.56, 0.51, 0.45))]
    spots = [(0, 0, 0.32, 1.0), (0.2, 0.12, 0.17, 0.6), (-0.16, 0.18, 0.13, 0.45), (0.08, -0.22, 0.12, 0.4)]
    for i, (x, y, r, h) in enumerate(spots):
        cyl((x, y, h / 2), r, h, ms[i % 3], v=8, r2=0.015)
        o = bpy.context.active_object
        finish(o, ms[i % 3], jitter=0.015)
        cyl((x, y, 0.03), r * 1.25, 0.06, ms[0], v=8, r2=r)


def b_shroom():
    """Светящиеся грибы: шляпки светятся бирюзой."""
    stem = mat("shstem", (0.8, 0.78, 0.7))
    cap = mat("shcap", (0.25, 0.75, 0.7), 0.5, emit=(0.2, 0.9, 0.8), emit_strength=2.5)
    cap2 = mat("shcap2", (0.45, 0.5, 0.9), 0.5, emit=(0.4, 0.5, 1.0), emit_strength=2.0)
    for i in range(7):
        a, d = i / 7 * 6.283 + R.uniform(-.3, .3), R.uniform(0.05, 0.3)
        x, y, hh, rr = math.cos(a) * d, math.sin(a) * d, R.uniform(.08, .2), R.uniform(.05, .11)
        cyl((x, y, hh / 2), rr * 0.3, hh, stem, v=6)
        ico((x, y, hh), rr, cap if i % 3 else cap2, sub=2, scale=(1, 1, 0.45))


# ---------- интерактивные предметы и мелочи тракта ----------
def _wood(n="plank", c=(0.48, 0.31, 0.15)):
    return mat(n, c, 0.75)


def _iron():
    return mat("iron", (0.22, 0.22, 0.24), 0.35, 0.9)


def _gold():
    return mat("goldc", (0.95, 0.68, 0.18), 0.25, 1.0, emit=(1.0, 0.7, 0.2), emit_strength=0.6)


def _tilt(deg=50, fit=1.15):
    """Высокие вещи (шкаф, стойка) — наклоном к камере, чтобы сверху читался фасад; вписать в клетку."""
    bpy.context.view_layer.update()     # иначе matrix_world устарел после правки location
    objs = [o for o in bpy.context.scene.objects if o.name not in KEEP and o.parent is None]
    M = Matrix.Rotation(math.radians(-deg), 4, 'X')
    for o in objs:
        o.matrix_world = M @ o.matrix_world
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    k = min(1.0, fit / max(hi.x - lo.x, hi.y - lo.y))
    c = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    S = Matrix.Scale(k, 4)
    for o in objs:
        o.matrix_world = S @ Matrix.Translation(-c) @ o.matrix_world


def _chest_body():
    w, i = _wood("chest", (0.5, 0.3, 0.13)), _iron()
    box((0, 0, 0.17), (0.7, 0.46, 0.34), w, bevel=0.015)
    for x in (-0.27, 0.27):
        box((x, 0, 0.18), (0.05, 0.48, 0.36), i)
    return w, i


def b_chest():
    w, i = _chest_body()
    cyl((0, 0, 0.34), 0.23, 0.7, w, rot=(0, math.radians(90), 0), v=16).scale = (1, 1, 0.75)
    for x in (-0.27, 0.27):
        cyl((x, 0, 0.345), 0.245, 0.05, i, rot=(0, math.radians(90), 0), v=16).scale = (1, 1, 0.76)
    box((0, -0.245, 0.33), (0.1, 0.04, 0.12), _gold(), bevel=0.01)
    _tilt(35, 0.95)


def b_chest_open():
    w, i = _chest_body()
    box((0, 0, 0.30), (0.62, 0.38, 0.04), _gold())
    g = _gold()
    for k in range(14):
        cyl((R.uniform(-0.25, 0.25), R.uniform(-0.15, 0.15), 0.33 + R.uniform(0, 0.03)), 0.045, 0.012, g,
            rot=(R.uniform(-0.4, 0.4), R.uniform(-0.4, 0.4), 0), v=10)
    ico((0.12, 0.05, 0.36), 0.05, mat("gem", (0.1, 0.5, 0.9), 0.05, emit=(0.2, 0.6, 1.0), emit_strength=2.0), sub=1)
    lid = box((0, 0.3, 0.42), (0.7, 0.12, 0.46), w, bevel=0.015)
    lid.rotation_euler.x = math.radians(-15)
    for x in (-0.27, 0.27):
        box((x, 0.31, 0.42), (0.05, 0.13, 0.47), i).rotation_euler.x = math.radians(-15)
    _tilt(35, 0.95)


def _cabinet(open_):
    w, d = _wood("cab", (0.42, 0.26, 0.12)), _wood("cabdark", (0.26, 0.15, 0.07))
    box((0, 0.05, 0.6), (0.8, 0.34, 1.2), d, bevel=0.02)          # корпус
    box((0, 0.05, 1.22), (0.88, 0.4, 0.06), w, bevel=0.01)        # карниз
    if not open_:
        for s in (-1, 1):
            box((s * 0.195, -0.125, 0.6), (0.37, 0.03, 1.08), w, bevel=0.01)
            box((s * 0.05, -0.15, 0.62), (0.03, 0.03, 0.12), _gold())
        box((0, -0.145, 0.62), (0.08, 0.02, 0.1), _iron())
    else:
        inner = mat("cabin", (0.14, 0.08, 0.04), 0.9)
        box((0, 0.06, 0.6), (0.72, 0.3, 1.08), inner)
        for z in (0.35, 0.7, 1.0):
            box((0, -0.02, z), (0.72, 0.26, 0.03), w)
        cyl((-0.2, -0.05, 0.43), 0.05, 0.13, mat("potr", (0.8, 0.1, 0.1), 0.1, emit=(1, .1, .1), emit_strength=1.5), v=10)
        cyl((-0.08, -0.05, 0.43), 0.05, 0.13, mat("potb", (0.1, 0.3, 0.9), 0.1, emit=(.2, .4, 1), emit_strength=1.5), v=10)
        box((0.15, -0.04, 0.78), (0.3, 0.2, 0.12), mat("book", (0.5, 0.12, 0.1)))
        box((0.12, -0.05, 1.07), (0.2, 0.14, 0.1), mat("scroll", (0.85, 0.8, 0.62)))
        for s in (-1, 1):
            o = box((s * 0.36, -0.28, 0.6), (0.03, 0.37, 1.08), w, bevel=0.01)
            o.location.x = s * 0.47; o.location.y = -0.24; o.rotation_euler.z = s * math.radians(-30)


def b_cabinet():
    _cabinet(False)
    _tilt(50)


def b_cabinet_open():
    _cabinet(True)
    _tilt(50)


def b_cart():
    w, d, i = _wood("cart", (0.52, 0.34, 0.16)), _wood("cartd", (0.32, 0.2, 0.09)), _iron()
    box((0, 0.05, 0.42), (0.6, 0.98, 0.06), w, bevel=0.01)                     # кузов
    for s in (-1, 1):
        box((s * 0.3, 0.05, 0.52), (0.04, 0.98, 0.18), d)
    box((0, 0.54, 0.52), (0.6, 0.04, 0.18), d)
    for s in (-1, 1):                                                           # колёса
        cyl((s * 0.38, 0.1, 0.3), 0.3, 0.06, d, rot=(0, math.radians(90), 0), v=16)
        cyl((s * 0.38, 0.1, 0.3), 0.31, 0.03, i, rot=(0, math.radians(90), 0), v=16)
        box((s * 0.07, -0.66, 0.38), (0.04, 0.6, 0.04), d)                      # оглобли
    tarp = mat("tarp", (0.72, 0.66, 0.5), 0.95)
    for k, (x, y) in enumerate([(-0.15, 0.3), (0.13, 0.32), (0, 0.0), (-0.14, -0.25)]):
        ico((x, y, 0.6), 0.17, tarp if k % 2 else mat("sack", (0.62, 0.52, 0.34), 0.95), sub=2, scale=(1, 1.2, 0.8), jitter=0.06)
    box((0.14, -0.22, 0.56), (0.2, 0.2, 0.2), mat("crate", (0.55, 0.38, 0.18)), bevel=0.01)
    for o in bpy.context.scene.objects:
        if o.name not in KEEP:
            o.location = Matrix.Rotation(math.radians(-25), 4, 'Z') @ o.location
            o.rotation_euler.z -= math.radians(25)
    _tilt(20, 1.2)


def b_haybale():
    h, h2 = mat("hay", (0.82, 0.66, 0.28), 0.95), mat("hay2", (0.62, 0.47, 0.18), 0.95)
    cyl((0, 0, 0.3), 0.34, 0.6, h, v=24)
    for r in (0.27, 0.19, 0.11):
        cyl((0, 0, 0.601), r, 0.004, h2 if r != 0.19 else h, v=24)
    for _ in range(14):
        a = R.uniform(0, 6.28)
        box((math.cos(a) * 0.3, math.sin(a) * 0.3, 0.6), (0.02, 0.18, 0.01), h, rot=(0, 0, a + R.uniform(-0.6, 0.6)))
    _tilt(30, 1.0)


def b_sacks():
    for k, (x, y, z, r) in enumerate([(-0.15, -0.08, 0.14, 0.2), (0.17, -0.05, 0.14, 0.2), (0.0, 0.2, 0.13, 0.19), (0.02, 0.02, 0.34, 0.18)]):
        m = mat("sack%d" % (k % 2), (0.62, 0.52, 0.34) if k % 2 else (0.55, 0.45, 0.3), 0.95)
        ico((x, y, z), r, m, sub=2, scale=(1.1, 0.9, 0.8), jitter=0.08)
        cyl((x, y, z + r * 0.75), 0.05, 0.06, mat("rope", (0.4, 0.3, 0.15)), v=8)
    for _ in range(7):
        ico((R.uniform(-0.3, 0.3), R.uniform(-0.3, -0.2), 0.02), 0.025, mat("grain", (0.85, 0.75, 0.4)), sub=1)


def b_signpost():
    w, sg = _wood("post", (0.4, 0.27, 0.13)), _wood("sign", (0.66, 0.5, 0.28))
    cyl((0, 0, 0.6), 0.05, 1.2, w, v=8)
    for a, z in ((15, 1.05), (165, 0.88), (-60, 0.72)):
        r = math.radians(a)
        box((math.cos(r) * 0.24, math.sin(r) * 0.24, z), (0.5, 0.035, 0.13), sg, rot=(0, 0, r), bevel=0.008)
        box((math.cos(r) * 0.5, math.sin(r) * 0.5, z), (0.09, 0.035, 0.09), sg, rot=(0, 0, r + math.radians(45)))
    _tilt(55, 1.1)


def b_fence():
    w = _wood("fence", (0.45, 0.32, 0.18))
    for x in (-0.42, 0, 0.42):
        box((x, 0, 0.3), (0.07, 0.07, 0.6), w)
    for z in (0.22, 0.45):
        box((0, 0, z), (0.95, 0.05, 0.07), w, rot=(0, R.uniform(-0.05, 0.05), 0))
    for x in (-0.3, -0.15, 0.15, 0.3):
        box((x, 0.03, 0.28), (0.09, 0.03, 0.5), w)
    _tilt(55, 1.1)


def b_rack():
    w, i = _wood("rack", (0.4, 0.26, 0.12)), _iron()
    for x in (-0.36, 0.36):
        box((x, 0.05, 0.5), (0.06, 0.06, 1.0), w)
    for z in (0.3, 0.8):
        box((0, 0.05, z), (0.78, 0.05, 0.05), w)
    for k, x in enumerate((-0.24, -0.08, 0.08, 0.24)):
        if k % 2:
            box((x, -0.02, 0.5), (0.04, 0.015, 0.8), mat("blade", (0.75, 0.77, 0.8), 0.2, 1.0))
            box((x, -0.02, 0.12), (0.14, 0.03, 0.03), _gold())
        else:
            cyl((x, -0.02, 0.55), 0.015, 1.05, w, v=6)
            cyl((x, -0.02, 1.12), 0.04, 0.14, mat("blade", (0.75, 0.77, 0.8), 0.2, 1.0), v=4, r2=0.0)
    box((0, -0.06, 0.6), (0.3, 0.03, 0.34), mat("shield", (0.55, 0.12, 0.1), 0.6)).rotation_euler.x = 0.1
    _tilt(50)


BUILDERS = {k[2:]: v for k, v in dict(globals()).items() if k.startswith("b_")}


def render(name):
    sc = bpy.context.scene
    sc.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)
    return sc.render.filepath


def render_all(names=None):
    setup()
    done = []
    for n in names or sorted(BUILDERS):
        clear()
        R.seed(sum(map(ord, n)))
        BUILDERS[n]()
        render(n)
        done.append(n)
    clear()
    return done
