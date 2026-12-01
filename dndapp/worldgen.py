"""Seeded world geography. Coordinates are grid cell centres in a north-down map."""
from collections import deque
from heapq import heappop, heappush
import math
import random

SIZES = {"small": (48, 32, 5), "medium": (72, 48, 8), "large": (104, 68, 12)}
SEA_LEVELS = {"normal": 0, "water": 15, "land": -13, "archipelago": 4}
CLIMATES = {"normal": (0, 0), "cold": (-.23, 0), "hot": (.23, 0),
            "dry": (0, -.23), "wet": (0, .23)}
DANGERS = {"low": (3, -1), "normal": (5, 0), "high": (8, 1)}
CULTURES = (
    ("северное", ("скар", "хель", "брюн", "фьель", "крэг"), ("хольм", "стад", "вик")),
    ("певучее", ("аэ", "лио", "сэли", "эри", "ави"), ("вель", "эль", "иана")),
    ("восточное", ("су", "джай", "таш", "зай", "кум"), ("абад", "стан", "ир")),
    ("гортанное", ("гхар", "урх", "кха", "друх", "брог"), ("грим", "дург", "акх")),
    ("приморское", ("мэй", "коа", "ану", "кео", "наи"), ("моа", "нуи", "лоа")),
)
GOVERNMENTS = ("монархия", "республика", "союз городов", "княжество", "совет старейшин")
POIS = ("руины", "подземелье", "башня", "деревня", "святилище", "логово")
RESOURCES = {"forest": "лес", "steppe": "зерно", "desert": "соль", "tundra": "мех",
             "swamp": "травы", "jungle": "пряности", "snow": "руда", "plains": "лошади"}
BIOMES = {"forest": "лес", "steppe": "степь", "desert": "пустыня", "tundra": "тундра",
          "swamp": "болото", "jungle": "джунгли", "snow": "снег", "plains": "равнина"}


def generate(seed, size="medium", *, countries=None, sea="normal", climate="normal", danger="normal"):
    width, height, count = SIZES[size]
    rng = random.Random(seed)
    bounds = [count, count] if countries is None else countries
    if (not isinstance(bounds, (list, tuple)) or len(bounds) != 2
            or any(type(n) is not int for n in bounds) or not 5 <= bounds[0] <= bounds[1] <= 12):
        raise ValueError("Число стран: диапазон от 5 до 12")
    if bounds[0] != bounds[1]:
        count = rng.randint(*bounds)
    else:
        count = bounds[0]
    if not isinstance(sea, str) or sea not in SEA_LEVELS:
        raise ValueError("Уровень моря: normal, water, land или archipelago")
    if not isinstance(climate, str) or climate not in CLIMATES:
        raise ValueError("Климат: normal, cold, hot, dry или wet")
    if not isinstance(danger, str) or danger not in DANGERS:
        raise ValueError("Опасность: low, normal или high")
    sea_height = SEA_LEVELS[sea]
    heat, moisture = CLIMATES[climate]
    poi_density, poi_risk = DANGERS[danger]
    total = width * height
    phases = [rng.uniform(0, math.tau) for _ in range(8)]
    coast = [(.23,.44,.22,.34),(.69,.43,.27,.31),(.53,.85,.12,.12),(.91,.78,.065,.10)]
    if sea == "archipelago":
        coast = [(x, y, .12, .135) for y in (.22, .50, .78) for x in (.17, .49, .81)]
    masses = [(x + rng.uniform(-.035, .035), y + rng.uniform(-.035, .035), rx, ry)
              for x, y, rx, ry in coast]
    neighbours = []
    cells = []
    for i in range(total):
        x, y = i % width, i // width
        neighbours.append([j for j in (i-width if y else -1, i-1 if x else -1,
                                       i+1 if x+1 < width else -1, i+width if y+1 < height else -1) if j >= 0])
        u, v = x / (width - 1), y / (height - 1)
        base = max(1 - ((u-cx)/rx)**2 - ((v-cy)/ry)**2 for cx,cy,rx,ry in masses)
        noise = .21*math.sin(u*34+v*16+phases[0]) + .14*math.cos(v*41-u*18+phases[1])
        ridge = .24*math.sin(u*22+v*19+phases[2])
        elevation = round((base + noise + ridge) * 100) - sea_height if 0 < x < width-1 and 0 < y < height-1 else -100
        temperature = 1 - abs(v-.5)*1.8 - max(0,elevation)*.005 + .12*math.sin(u*14+phases[3]) + heat
        wet = .5 + .27*math.sin(u*24+v*16+phases[4]) + .19*math.cos(v*39+phases[5]) + moisture
        biome = ("snow" if temperature < .11 else "tundra" if temperature < .23 else
                 "jungle" if temperature > .58 and wet > .67 else "swamp" if wet > .73 and elevation < 28 else
                 "desert" if temperature > .44 and wet < .29 else "forest" if wet > .53 else
                 "steppe" if wet < .43 else "plains")
        relief = "mountain" if elevation > 89 else "hill" if elevation > 54 else "plain"
        cells.append([elevation, biome if elevation > 0 else "sea", relief if elevation > 0 else "sea", None])
    land = {i for i,c in enumerate(cells) if c[0] > 0}
    remaining = set(land)
    groups = []
    while remaining:
        initial = min(remaining)
        remaining.remove(initial)
        queue = deque([initial])
        group = [initial]
        while queue:
            for j in neighbours[queue.popleft()]:
                if j in remaining:
                    remaining.remove(j)
                    queue.append(j)
                    group.append(j)
        groups.append(sorted(group))
    groups = sorted(groups, key=lambda g: (-len(g),g[0]))
    groups = [g for g in groups if len(g) >= 12][:(count if sea == "archipelago" else 4)]
    land = set().union(*groups)
    for i in range(total):
        if i not in land:
            cells[i] = [min(0,cells[i][0]), "sea", "sea", None]

    used = set()
    def name(culture, suffix=None):
        _, stems, endings = culture
        while True:
            text = ("".join(rng.choice(stems) for _ in range(rng.choice((1, 2)))) +
                    (suffix if suffix is not None else rng.choice(endings))).capitalize()
            if text not in used:
                used.add(text)
                return text
    def xy(i):
        return [i % width, i // width]
    def dist(a,b):
        return abs(a%width-b%width)+abs(a//width-b//width)
    def feature(i, prefix, culture, desc):
        x,y = xy(i)
        return {"x":x,"y":y,"name":name(culture) + " " + prefix if prefix else name(culture),
                "desc":desc,"desc_source":"template"}

    courses, lake_cells, mountains = [], [], []
    river_cells = set()
    sources = sorted(land, key=lambda i: (-cells[i][0],i))
    for source in sources:
        if len(courses) >= count+2:
            break
        if cells[source][2] != "mountain" or any(dist(source, i) < 6 for i in mountains):
            continue
        mountains.append(source)
        course = [source]
        while course[-1] in land:
            i = course[-1]
            lower = [j for j in neighbours[i] if cells[j][0] < cells[i][0]]
            if not lower:
                break
            course.append(min(lower,key=lambda j:(cells[j][0],j)))
        if len(course) < 3:
            continue
        mouth=course[-1]
        if mouth in land:
            if cells[mouth][2] == "mountain" or any(j not in land for j in neighbours[mouth]):
                continue
            if cells[mouth][2] != "lake":
                cells[mouth][1:3]=["lake","lake"]
                lake_cells.append(mouth)
        river_cells.update(course[:-1])
        courses.append(course)

    dry={i for i in land if cells[i][2]!="lake"}
    capitals=[]
    def choose(group):
        candidates=[i for i in group if i in dry and cells[i][2]!="mountain" and i not in capitals]
        if not candidates:
            candidates = [i for i in group if i in dry and i not in capitals]
        return max(candidates, key=lambda i:(min((dist(i,c) for c in capitals),default=0)+rng.random()*3,-i))
    for group in groups:
        capitals.append(choose(group))
    while len(capitals)<count:
        capitals.append(choose(sorted(dry)))
    def cost(a,b):
        return (1+{"plain":0,"hill":2,"mountain":7,"lake":12}[cells[b][2]]
                +3*(cells[b][1]=="swamp")+3*((a in river_cells) != (b in river_cells)))
    frontier=[]
    owners={}
    for owner,i in enumerate(capitals):
        heappush(frontier,(0,owner,i))
    while frontier:
        effort,owner,i=heappop(frontier)
        if i in owners:
            continue
        owners[i]=owner
        cells[i][3]=owner
        for j in neighbours[i]:
            if j in land and j not in owners:
                heappush(frontier,(effort+cost(i,j),owner,j))
    borders=set()
    for i in sorted(land):
        for j in neighbours[i]:
            if j in land and owners[i]!=owners[j]:
                borders.add(tuple(sorted((owners[i],owners[j]))))
    countries=[]
    towns=[]
    occupied=set(capitals)
    culture_order=list(CULTURES)
    rng.shuffle(culture_order)
    country_cultures=[]
    country_endings={culture[0]: list(culture[2]) for culture in CULTURES}
    for endings in country_endings.values():
        rng.shuffle(endings)
    for owner,capital in enumerate(capitals):
        culture=culture_order[owner % len(culture_order)]
        country_cultures.append(culture)
        ending=country_endings[culture[0]].pop()
        country_name=name(culture, ending)
        gov=rng.choice(GOVERNMENTS)
        biome=cells[capital][1]
        resources=RESOURCES[biome]
        home=feature(capital,"",culture,f"Столица государства {country_name}. Рядом добывают или выращивают: {resources}.")
        home.update(country=owner,kind="capital",world_id=f"capital-{owner}")
        members=[home]
        positions=[capital]
        candidates=[i for i in sorted(dry) if owners[i]==owner and i not in occupied]
        for _ in range(min(len(candidates),rng.randint(2,6))):
            i=max(candidates,key=lambda j:(min(dist(j,t) for t in positions)+rng.random()*1.5,-j))
            candidates.remove(i)
            positions.append(i)
            occupied.add(i)
            town=feature(i,"",culture,f"Город государства {country_name}. Окрестности: {BIOMES[cells[i][1]]}.")
            town.update(country=owner,kind="city",world_id=f"city-{owner}-{len(members)}")
            members.append(town)
        towns.append(positions)
        countries.append({"id":owner,"world_id":f"country-{owner}","name":country_name,"government":gov,"culture":list(culture[1]),
                          "culture_style":culture[0],"name_ending":ending,
                          "capital":home,"cities":members[1:],"relations":[],
                          "color":f"hsl({round(owner*137.508)%360} 55% 58%)",
                          "biome":biome,"resource":resources,"desc_source":"template"})
    for a,b in sorted(borders):
        relation=rng.choice(("союз","нейтралитет","нейтралитет","вражда"))
        countries[a]["relations"].append({"country":b,"type":relation})
        countries[b]["relations"].append({"country":a,"type":relation})
    for c in countries:
        c["desc"]=f"{c['government'].capitalize()}. Окрестности столицы — {BIOMES[c['biome']]}, ресурс — {c['resource']}. Соседей по суше: {len(c['relations'])}."

    def road(start,end,owner=None):
        queue=[(dist(start,end),0,start)]
        best={start:0}
        parent={}
        while queue:
            _,g,i=heappop(queue)
            if g!=best[i]:
                continue
            if i==end:
                path=[i]
                while i!=start:
                    i=parent[i]
                    path.append(i)
                return [xy(i) for i in reversed(path)]
            for j in neighbours[i]:
                if j not in dry or (owner is not None and owners[j]!=owner):
                    continue
                d=g+cost(i,j)
                if d < best.get(j, math.inf):
                    best[j]=d
                    parent[j]=i
                    heappush(queue,(d+dist(j,end),d,j))
        return None
    roads=[]
    for k,positions in enumerate(towns):
        for town in positions[1:]:
            path=road(positions[0],town,k) or road(positions[0],town)
            if path:
                roads.append(path)
    for a,b in sorted(borders):
        path=road(capitals[a],capitals[b])
        if path:
            roads.append(path)

    pois=[]
    candidates=sorted(dry-occupied)
    for i in rng.sample(candidates,min(len(candidates),count*poi_density)):
        owner=owners[i]
        kind=rng.choice(POIS)
        risk=max(1,min(5,1+min(dist(i,c) for c in capitals)//4+poi_risk))
        item=feature(i,"",country_cultures[owner],f"{kind.capitalize()}, окрестности — {BIOMES[cells[i][1]]}. Опасность: {risk}/5.")
        item.update(id=f"poi-{i}",world_id=f"poi-{i}",country=owner,kind=kind,danger=risk)
        pois.append(item)
    peaks=[dict(feature(i,"гора",country_cultures[owners[i]],"Высокая вершина горного массива."),
                world_id=f"mountain-{n+1}") for n,i in enumerate(mountains)]
    rivers = [dict(feature(course[0], "река", country_cultures[owners[course[0]]],
                           "Река проходит от нагорья к низинам."), path=[xy(i) for i in course],
                      world_id=f"river-{n+1}") for n,course in enumerate(courses)]
    lakes = [dict(feature(i, "озеро", country_cultures[owners[i]], "Бессточное озеро в низине."),
                  world_id=f"lake-{n+1}") for n,i in enumerate(lake_cells)]
    seas = [dict(feature(i, "море", country_cultures[owners[min(land, key=lambda j: (dist(i,j),j))]],
                         "Открытые воды у берегов материка."), world_id=f"sea-{n+1}")
            for n,i in enumerate((width//2, width*(height-1)+width//2))]
    return {"schema":2,"seed":seed,"size":size,"width":width,"height":height,"km":20,
            "cells":cells,"countries":countries,"rivers":rivers,"lakes":lakes,"mountains":peaks,
            "seas":seas,"roads":roads,"pois":pois,"discovered":[0],
            "parameters":{"countries":list(bounds),"sea":sea,"climate":climate,"danger":danger}}
