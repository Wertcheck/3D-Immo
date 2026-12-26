"""Generischer Katalog: Familien mit Grössen und Stilen, selbst erstellt, ohne Fremddaten."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from immo_model.model import Frozen, Id, NonNegMm, PosMm, Text

CATALOG_VERSION = "generic-1"
LICENSE = "LicenseRef-3D-Immo-Eigenerstellung"
PRICE_AS_OF = "2026-12-25"
PRICE_NOTE = "Beispielwerte, frei gewählt. Keine Marktpreise, kein Angebot, keine Verfügbarkeit."

Shape = Literal[
    "sofa", "armchair", "bed", "table", "chair", "stool", "bench", "shelf", "cabinet", "desk", "tv", "lamp", "rug",
    "plant", "mirror", "picture", "box", "sink", "toilet", "tub", "shower", "stove", "fridge", "washer", "hood"]
Mount = Literal["floor", "wall", "ceiling"]
Style = Literal["modern", "scandinavian", "industrial", "classic", "natural"]
Usage = Literal["living", "sleeping", "working", "dining", "child", "bath", "kitchen", "hall"]
Access = Literal["none", "front", "side"]
SurfaceKind = Literal["wall", "floor", "ceiling", "furniture"]
STYLES: tuple[Style, ...] = ("modern", "scandinavian", "industrial", "classic", "natural")


class Range(Frozen):
    min: PosMm
    default: PosMm
    max: PosMm


class Price(Frozen):
    low: int
    high: int


class LightSpec(Frozen):
    lumens: int
    max_lumens: int
    kelvin: int


class Underside(Frozen):
    """Freiraum unter einer Tischplatte: alles ausser der Platte und vier Eckbeinen."""

    plate: PosMm
    leg: PosMm


class Seat(Frozen):
    """Bis `height` (samt Armlehnen) passt ein Sitz unter Platten; die Lehne belegt hinten `back` mm."""

    height: PosMm
    back: NonNegMm


class CatalogItem(Frozen):
    id: Id
    family: Id
    name: Text
    category: Text
    shape: Shape
    mount: Mount
    mount_height: NonNegMm = 0
    """Übliche Unterkante bei Wandmontage."""
    width: Range
    depth: Range
    height: Range
    access: Access = "none"
    clearance: NonNegMm = 0
    """Freiraum in mm, der vor (front) oder an einer Seite (side) frei bleiben soll."""
    usages: tuple[Usage, ...]
    styles: dict[Style, Id]
    """Stil -> Material."""
    price: Price
    light: LightSpec | None = None
    underside: Underside | None = None
    seat: Seat | None = None
    license: Text = LICENSE

    @property
    def flat(self) -> bool:
        return self.shape == "rug"


class Material(Frozen):
    id: Id
    name: Text
    category: Text
    color: Text
    roughness: float
    metalness: float
    surfaces: tuple[SurfaceKind, ...]
    license: Text = LICENSE

    @property
    def rgb(self) -> tuple[int, int, int]:
        return int(self.color[1:3], 16), int(self.color[3:5], 16), int(self.color[5:7], 16)


class Catalog(Frozen):
    version: Text = CATALOG_VERSION
    currency: Literal["EUR"] = "EUR"
    price_as_of: Text = PRICE_AS_OF
    price_note: Text = PRICE_NOTE
    example_prices: Literal[True] = True
    items: tuple[CatalogItem, ...]
    lights: tuple[CatalogItem, ...]
    materials: tuple[Material, ...]


# Kategorie | Flächen | Rauheit | Metallanteil | Einträge "id=Name=Farbe"
_MATERIALS = """
paint|wall ceiling furniture|0.9|0|white=Weiss=#f7f7f5 offwhite=Naturweiss=#f3eee3 cream=Creme=#efe3cb sand=Sand=#d9c7a7 greige=Greige=#c9bfb1 lightgrey=Hellgrau=#d5d7d8 grey=Grau=#a4a8ab anthracite=Anthrazit=#43484c sage=Salbei=#b3c0a4 olive=Oliv=#7f8460 skyblue=Himmelblau=#bcd3e2 navy=Nachtblau=#2f3f57 terracotta=Terrakotta=#c4745a rose=Altrosa=#dbb4ac yellow=Sonnengelb=#efd27a black=Schwarz=#222325
wood|floor furniture|0.6|0|oak=Eiche=#c49a6c oak_light=Eiche_hell=#dcc09a oak_smoked=Räuchereiche=#7a5a40 beech=Buche=#d9b48a birch=Birke=#e6d3b1 ash=Esche=#d8c5a5 walnut=Nussbaum=#6b4a34 pine=Kiefer=#e0bd86 cherry=Kirsche=#a3623f wenge=Wenge=#43332b bamboo=Bambus=#d9bd84
tile|floor wall|0.35|0|tile_white=Fliese_weiss=#f1f2f1 tile_grey=Fliese_grau=#9fa3a4 tile_beige=Fliese_beige=#d8ccb8 tile_black=Fliese_schwarz=#2f3133 tile_green=Fliese_grün=#6f8f7d tile_blue=Fliese_blau=#5f86a3
stone|floor wall furniture|0.45|0|marble=Marmor_hell=#e8e6e1 granite=Granit=#6b6a69 slate=Schiefer=#474c50 travertine=Travertin=#d6c4a7 concrete=Beton=#a8a7a3 terrazzo=Terrazzo=#cfcac2
soft_floor|floor|0.95|0|carpet_grey=Teppichboden_grau=#8f9294 carpet_beige=Teppichboden_beige=#cdbfa8 carpet_blue=Teppichboden_blau=#5b6d84 linoleum=Linoleum=#a89f86 cork=Kork=#bd9365
textile|furniture|0.95|0|linen=Leinen=#d8cdb9 wool_grey=Wolle_grau=#8c8f92 felt_dark=Filz_dunkel=#4b4e52 cotton_blue=Baumwolle_blau=#6f8aa8 velvet_green=Samt_grün=#3f5e4e jute=Jute=#b99a6b
leather|furniture|0.5|0|leather_brown=Leder_braun=#7b4a2d leather_black=Leder_schwarz=#2a2725
metal|furniture|0.35|1|steel=Edelstahl=#b9bdc0 black_steel=Schwarzstahl=#35373a brass=Messing=#b8964f copper=Kupfer=#b0704c aluminium=Aluminium=#cfd2d4
other|furniture|0.2|0|ceramic=Keramik_weiss=#fafafa glass=Glas=#cfe3e6 plastic_white=Kunststoff_weiss=#eeeeec leaf=Blattgrün=#4f7a45 mirror_glass=Spiegelglas=#dfe7ea screen=Bildschirm=#15171a
"""

# Rolle -> Material je Stil in der Reihenfolge von STYLES
_ROLES = {
    "fabric": ("wool_grey", "linen", "leather_brown", "velvet_green", "jute"),
    "wood": ("oak", "birch", "oak_smoked", "cherry", "ash"),
    "front": ("white", "offwhite", "anthracite", "cream", "bamboo"),
    "metal": ("aluminium", "steel", "black_steel", "brass", "copper"),
    "textile": ("felt_dark", "wool_grey", "cotton_blue", "velvet_green", "jute"),
    "ceramic": ("ceramic",) * 5,
    "leaf": ("leaf",) * 5,
    "screen": ("screen",) * 5,
    "mirror": ("mirror_glass",) * 5,
    "appliance": ("steel", "plastic_white", "black_steel", "plastic_white", "steel"),
    "art": ("skyblue", "sage", "terracotta", "navy", "olive"),
}

_USAGES: dict[str, Usage] = {
    "L": "living", "S": "sleeping", "W": "working", "D": "dining", "C": "child", "B": "bath", "K": "kitchen",
    "H": "hall"}

# id | Name | Kategorie | Form | Rolle | Räume | Zugang+Freiraum | Montagehöhe (w = Wand, c = Decke) | Grössen
# Grösse: Kennung:BreitexTiefexHöhe:Preis von-bis[:Lumen]
_FAMILIES = """
sofa|Sofa|seating|sofa|fabric|L|front 400||xl:2700x980x850:900-2800 l:2300x950x850:700-2200 m:1900x900x850:500-1600 s:1500x850x800:350-1100
armchair|Sessel|seating|armchair|fabric|LSW|front 300||l:900x900x950:250-900 m:750x800x850:150-600 s:650x700x800:100-400
bench|Bank|seating|bench|wood|DHC|||l:1600x380x450:150-500 m:1200x360x450:100-380 s:900x350x450:70-280
stool|Hocker|seating|stool|wood|LKC|||m:450x450x450:30-150 bar:400x400x750:50-220
pouf|Pouf|seating|stool|textile|LSC|||m:550x550x400:50-200 s:400x400x380:30-130
coffee-table|Couchtisch|table|table|wood|L|||l:1200x650x420:150-600 m:950x550x420:100-420 s:600x600x420:60-300
side-table|Beistelltisch|table|table|metal|LS|||m:500x500x500:40-220 s:400x400x500:30-160
dining-table|Esstisch|table|table|wood|DK|||xl:2200x1000x750:500-1900 l:1800x900x750:350-1400 m:1400x800x750:220-900 s:800x800x750:120-500
dining-chair|Stuhl|seating|chair|wood|DKC|||l:500x560x880:60-280 m:450x520x850:40-200 s:420x480x820:30-150
tv-board|TV-Lowboard|storage|cabinet|front|L|front 500||l:2000x420x480:220-900 m:1600x400x480:160-650 s:1200x400x480:110-450
tv|Fernseher|media|tv|screen|LS||w900|l:1450x80x840:700-1800 m:1230x80x720:450-1200 s:970x80x570:250-700
bookshelf|Bücherregal|storage|shelf|wood|LWCS|front 400||xl:1600x300x2000:200-800 l:1000x300x2000:130-550 m:800x300x1800:90-400 s:500x300x1200:50-250
wall-shelf|Wandregal|storage|shelf|wood|LWKCSB||w1400|l:1200x240x250:40-180 m:900x240x250:30-140 s:600x200x250:20-100
sideboard|Sideboard|storage|cabinet|wood|LD|front 500||l:1800x450x800:300-1300 m:1400x420x800:200-950 s:1000x400x800:140-650
display-cabinet|Vitrine|storage|cabinet|wood|LD|front 500||l:1000x400x1900:350-1300 m:700x400x1800:250-900
bed-double|Doppelbett|sleeping|bed|fabric|S|side 550||xl:1900x2150x1000:500-2200 l:1700x2100x1000:400-1800 m:1500x2100x1000:330-1500
bed-single|Einzelbett|sleeping|bed|wood|SC|side 550||l:1300x2080x900:250-1000 m:1000x2080x850:180-750 s:850x1700x700:140-600
nightstand|Nachttisch|storage|cabinet|wood|SC|||m:500x400x500:50-250 s:380x350x480:35-180
wardrobe|Kleiderschrank|storage|cabinet|front|SCH|front 600||xl:2500x620x2200:600-2600 l:2000x600x2100:450-1900 m:1500x600x2000:300-1300 s:1000x600x2000:200-850
dresser|Kommode|storage|cabinet|front|SCH|front 550||l:1400x480x850:220-900 m:1000x450x850:150-650 s:700x420x800:100-420
desk|Schreibtisch|table|desk|wood|WCS|front 700||xl:1800x800x740:300-1200 l:1600x750x740:220-900 m:1300x700x740:150-650 s:1000x550x740:90-420
office-chair|Bürostuhl|seating|chair|textile|WC|||m:620x620x1100:120-650 s:520x520x950:70-320
filing-cabinet|Rollcontainer|storage|cabinet|front|W|front 500||l:800x420x1050:150-500 m:420x550x600:80-300
toy-box|Spielzeugkiste|storage|box|front|C|||l:900x450x480:50-220 m:700x400x420:35-160
kids-table|Kindertisch|table|table|wood|C|||m:800x600x500:50-220 s:600x600x480:40-170
rug|Teppich|textile|rug|textile|LSCDW|||xl:3000x2000x12:200-1100 l:2300x1600x12:130-750 m:1700x1200x12:80-450 s:1200x800x12:40-220
plant|Pflanze|decor|plant|leaf|LSWDH|||l:600x600x1700:60-250 m:450x450x1100:35-150 s:300x300x500:15-70
mirror|Spiegel|decor|mirror|mirror|SHB||w1000|l:800x40x1100:80-400 m:600x40x800:50-250 s:450x40x600:30-150
picture|Bild|decor|picture|art|LSWDCH||w1400|l:1000x30x700:40-250 m:700x30x500:25-160 s:400x30x500:15-90
shoe-cabinet|Schuhschrank|storage|cabinet|front|H|front 500||l:1000x350x1100:130-500 m:700x300x1100:90-350 s:500x250x1000:60-250
coat-rack|Wandgarderobe|storage|shelf|wood|H||w1600|l:1200x300x250:60-260 m:800x300x250:40-180
toilet|WC|sanitary|toilet|ceramic|B|front 600||m:370x560x800:150-700 s:360x490x800:180-750
washbasin|Waschtisch|sanitary|sink|ceramic|B|front 600||l:1200x480x850:350-1500 m:800x460x850:200-900 s:500x380x850:100-450
bathtub|Badewanne|sanitary|tub|ceramic|B|front 500||l:1800x800x580:350-1500 m:1700x750x580:250-1100 s:1600x700x580:220-950
shower|Dusche|sanitary|shower|ceramic|B|front 550||xl:1200x900x2000:500-2000 l:1000x1000x2000:450-1700 m:900x900x2000:350-1400 s:800x800x2000:300-1200
bath-cabinet|Badschrank|storage|cabinet|front|B|front 400||l:600x350x1700:150-600 m:400x330x1700:100-420 s:350x330x800:60-260
washer|Waschmaschine|appliance|washer|appliance|BK|front 600||m:600x600x850:350-1100 s:600x450x850:350-1000
kitchen-base|Unterschrank|kitchen|cabinet|front|K|front 700||xl:1200x600x900:250-1000 l:900x600x900:200-800 m:600x600x900:140-600 s:400x600x900:100-420
kitchen-wall|Oberschrank|kitchen|cabinet|front|K||w1400|l:900x350x700:120-500 m:600x350x700:90-360 s:400x350x700:70-280
kitchen-sink|Spülenschrank|kitchen|sink|front|K|front 700||l:900x600x900:300-1200 m:600x600x900:220-900
stove|Herd|appliance|stove|appliance|K|front 700||l:900x600x900:700-2800 m:600x600x900:350-1500
hood|Dunstabzug|appliance|hood|appliance|K||w1600|l:900x450x500:200-900 m:600x450x500:120-600
fridge|Kühlschrank|appliance|fridge|appliance|K|front 700||l:900x700x1800:900-2800 m:600x650x1850:400-1500 s:550x580x850:200-600
kitchen-island|Kücheninsel|kitchen|cabinet|front|K|front 700||l:1800x900x900:900-3500 m:1200x800x900:500-2200
tall-cabinet|Hochschrank|kitchen|cabinet|front|KH|front 700||m:600x600x2100:250-1000 s:400x600x2100:180-750
ceiling-lamp|Deckenleuchte|light|lamp|metal|LSWDCBKH||c|l:600x600x150:80-400:4000 m:450x450x120:50-250:2800 s:300x300x100:25-140:1600
pendant-lamp|Pendelleuchte|light|lamp|metal|LDK||c|l:900x300x800:120-600:3000 m:400x400x800:60-300:1500
spot-rail|Strahlerschiene|light|lamp|metal|LWKH||c|l:1500x100x160:90-400:3000 m:1000x100x160:60-280:2000
wall-lamp|Wandleuchte|light|lamp|metal|LSHB||w1600|m:250x150x300:30-200:600 s:120x100x250:20-130:400
floor-lamp|Stehleuchte|light|lamp|metal|LSW|||l:450x450x1800:80-450:1800 m:300x300x1550:40-250:1000
table-lamp|Tischleuchte|light|lamp|metal|LSWC|||m:250x250x450:25-180:600 s:160x160x350:15-110:400
"""
# Plattendicke mit Zarge, Beinbreite
_UNDERSIDES = {"dining-table": (60, 80), "kids-table": (30, 50), "desk": (40, 60)}
# Sitzhöhe, Tiefe der Lehne; Hocker (Form stool) haben keine Lehne
_SEATS = {"dining-chair": (460, 60), "office-chair": (650, 120)}
_FIXED_SIZE = {"appliance", "sanitary", "media"}


def _range(value: int, percent: int) -> Range:
    return Range(min=max(1, value * (100 - percent) // 100), default=value, max=value * (100 + percent) // 100)


def _materials() -> tuple[Material, ...]:
    out = []
    for line in _MATERIALS.strip().splitlines():
        category, surfaces, rough, metal, entries = line.split("|")
        for entry in entries.split():
            key, name, color = entry.split("=")
            out.append(Material.model_validate({
                "id": key, "name": name.replace("_", " "), "category": category, "color": color,
                "roughness": float(rough), "metalness": float(metal), "surfaces": tuple(surfaces.split())}))
    return tuple(out)


def _items() -> tuple[CatalogItem, ...]:
    out = []
    for line in _FAMILIES.strip().splitlines():
        family, name, category, shape, role, rooms, access, mount, sizes = line.split("|")
        kind, _, clearance = access.partition(" ")
        for size in sizes.split():
            code, dims, price, *lumens = size.split(":")
            w, d, h = (int(v) for v in dims.split("x"))
            low, high = (int(v) for v in price.split("-"))
            stretch = 0 if category in _FIXED_SIZE else 20
            light = {"lumens": int(lumens[0]), "max_lumens": 2 * int(lumens[0]), "kelvin": 2700} if lumens else None
            under = _UNDERSIDES.get(family)
            seat = (h, 0) if shape == "stool" else _SEATS.get(family)
            out.append(CatalogItem.model_validate({
                "id": f"{family}-{code}", "family": family, "name": f"{name} {w // 10}x{d // 10} cm",
                "category": category, "shape": shape,
                "mount": {"": "floor", "w": "wall", "c": "ceiling"}[mount[:1]], "mount_height": int(mount[1:] or 0),
                "width": _range(w, stretch), "depth": _range(d, stretch // 2), "height": _range(h, stretch // 2),
                "access": kind or "none", "clearance": int(clearance or 0),
                "usages": tuple(_USAGES[r] for r in rooms), "styles": dict(zip(STYLES, _ROLES[role])),
                "price": {"low": low, "high": high}, "light": light,
                "underside": {"plate": under[0], "leg": under[1]} if under else None,
                "seat": {"height": seat[0], "back": seat[1]} if seat else None}))
    return tuple(out)


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    items = _items()
    return Catalog(items=tuple(i for i in items if i.light is None),
                   lights=tuple(i for i in items if i.light is not None), materials=_materials())


@lru_cache(maxsize=1)
def items_by_id() -> dict[str, CatalogItem]:
    return {i.id: i for i in (*catalog().items, *catalog().lights)}


@lru_cache(maxsize=1)
def materials_by_id() -> dict[str, Material]:
    return {m.id: m for m in catalog().materials}


def family(name: str) -> tuple[CatalogItem, ...]:
    """Grösste zuerst."""
    return tuple(i for i in items_by_id().values() if i.family == name)
