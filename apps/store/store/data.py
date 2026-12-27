"""Build the fictional catalog and embed its descriptions without a model service."""

import base64
import os
import random
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODEL_DIR = Path(os.environ.get("MODEL_DIR", "models"))
MODEL_REPO = "Qdrant/bge-small-en-v1.5-onnx-q"
REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
CATALOG = MODEL_DIR / "catalog.npz"
COUNT = 6000

CATEGORIES: list[dict[str, str]] = [
    {"slug": "outerwear", "label": "Outerwear", "code": "OWR"},
    {"slug": "footwear", "label": "Footwear", "code": "FTW"},
    {"slug": "packs", "label": "Packs & Bags", "code": "PCK"},
    {"slug": "camp-kitchen", "label": "Camp Kitchen", "code": "CKT"},
    {"slug": "lighting-tools", "label": "Lighting & Tools", "code": "LGT"},
    {"slug": "cabin-goods", "label": "Cabin Goods", "code": "CBN"},
]

CATEGORY_LABELS = {c["slug"]: c["label"] for c in CATEGORIES}

BRANDS: list[str] = [
    "Kestrel Craft",
    "Bramble & Co",
    "Fenwick Forge",
    "Oakhaven Loom",
    "Torridon Works",
    "Redshank Goods",
    "Moorland Mill",
    "Cairn & Reed",
    "Lichen Studio",
    "Harborline Supply",
    "Gorse & Flint",
    "Skerry Field",
]

CATEGORY_BRANDS: dict[str, list[str]] = {
    "outerwear": ["Kestrel Craft", "Torridon Works", "Moorland Mill", "Skerry Field", "Bramble & Co"],
    "footwear": ["Redshank Goods", "Torridon Works", "Gorse & Flint", "Skerry Field", "Kestrel Craft"],
    "packs": ["Cairn & Reed", "Kestrel Craft", "Harborline Supply", "Redshank Goods", "Torridon Works"],
    "camp-kitchen": ["Fenwick Forge", "Gorse & Flint", "Harborline Supply", "Cairn & Reed", "Bramble & Co"],
    "lighting-tools": ["Fenwick Forge", "Gorse & Flint", "Skerry Field", "Harborline Supply", "Lichen Studio"],
    "cabin-goods": ["Oakhaven Loom", "Moorland Mill", "Lichen Studio", "Bramble & Co", "Cairn & Reed"],
}

COLORS = ["pine", "slate", "ochre", "rust", "charcoal", "sand",
          "navy", "moss", "cream", "bark", "copper", "cobalt"]

PLACE_NAMES: list[str] = [
    "Stormridge", "Lochside", "Cairngorm", "Heather", "Alder", "Glenmore",
    "Bracken", "Skerry", "Firth", "Corrie", "Rowan", "Sedge", "Crag",
    "Frostline", "Peat", "Mossback", "Solstice", "Northwind", "Hearth",
    "Barrow", "Spruce", "Shingle", "Thistle", "Tidewater", "Strath",
    "Quarry", "Timberline", "Driftwood", "Whin", "Braemar", "Granite",
    "Scree", "Mistral", "Tarn", "Hollow", "Fellside", "Burnside", "Gale",
    "Kylo", "Rannoch", "Kinloch", "Dornoch", "Moray", "Etive", "Pentland",
    "Cheviot", "Lomond", "Galloway", "Solway", "Bervie", "Arrochar", "Glencoe",
]

APPAREL = ["XS", "S", "M", "L", "XL", "XXL"]
SHOES = [str(n) for n in range(38, 47)]
VOLUMES = [18, 24, 32, 45, 60]
SIZES = {
    "outerwear": APPAREL,
    "footwear": SHOES + APPAREL[1:-1],
    "packs": [f"{v}L" for v in VOLUMES],
    "cabin-goods": ["Throw", "Twin", "Queen"],
}


def design(rng, category):
    """Choose the facts once, then use them in both prose and structured filters."""
    pick = rng.choice
    if category == "outerwear":
        fill = pick(["down", "merino", "synthetic", "fleece", "uninsulated"])
        water = pick([5000, 10000, 15000, 20000, 28000])
        wind = water >= 15000 or pick([False, True])
        kind = pick(["Rain Parka", "Storm Jacket", "Rain Shell", "Field Trousers"])
        sizes = APPAREL[rng.randint(0, 2):rng.randint(4, 6)]
        specs = dict(insulation=fill, waterproof_mm=water, windproof=wind)
        lining = {"down": "A down lining traps warmth", "merino": "Merino wool adds warmth",
                  "synthetic": "Synthetic insulation stays warm when damp", "fleece": "Soft fleece keeps you warm",
                  "uninsulated": "The uninsulated cut leaves room for layers"}[fill]
        tags = ["rain", "hiking", "waterproof" if water >= 10000 else "water-resistant"]
        if wind:
            tags.append("windproof")
        if fill != "uninsulated":
            tags.append("warm")
        fabric = ["nylon"] if fill == "uninsulated" else ["nylon", fill]
        return kind, (85, 390), sizes, specs, fabric, tags, f"{lining} on rainy hikes. The shell is rated to {water:,} mm."

    if category == "footwear":
        if rng.randrange(4) == 0:
            return ("Merino Trail Sock", (15, 39), APPAREL[1:-1], {}, ["merino wool", "nylon"],
                    ["warm", "hiking", "wool"], "Soft wool cushions the heel. Flat seams prevent rubbing at the toes.")
        boot = pick([True, False])
        cut = pick(["mid", "high"]) if boot else "low"
        grip = pick(["deep-lug", "wet-rock", "all-terrain"])
        sealed = pick([True, False])
        specs = dict(ankle_cut=cut, sole_grip=grip, waterproof_membrane=sealed)
        tags = ["hiking", "waterproof" if sealed else "breathable"]
        upper = "A waterproof membrane keeps feet dry" if sealed else "Open mesh dries quickly"
        return ("Hiking Boot" if boot else "Trail Runner", (65, 245), SHOES[rng.randint(0, 3):rng.randint(6, 9)],
                specs, ["nylon", "rubber"], tags, f"{upper} after stream crossings. The collar has a {cut} cut.")

    if category == "packs":
        volume = pick(VOLUMES)
        kind = pick(["Daypack", "Dry Duffel"]) if volume <= 32 else pick(["Expedition Pack", "Dry Duffel"])
        frame = "frameless" if "Duffel" in kind else pick(["internal", "wire"])
        detail = {"internal": "An internal frame carries the load close to your back.",
                  "wire": "A wire frame keeps the back panel off your shirt.",
                  "frameless": "Roll the opening down to keep spray out on the water."}[frame]
        return (kind, (40, 260), [f"{volume}L"], dict(volume_l=volume, frame_type=frame), ["ripstop nylon"],
                ["travel", f"{volume}L"], f"{volume} litres of storage in ripstop nylon. {detail}")

    if category == "camp-kitchen":
        kind = pick(["Cup", "Camp Kettle", "Trail Stove", "Camp Pot"])
        metal = pick(["titanium", "anodized aluminum", "enamel steel"])
        if kind == "Trail Stove":
            fuel = pick(["isobutane", "wood", "alcohol"])
            return (kind, (39, 125), [], dict(fuel_type=fuel), ["stainless steel"], ["cooking", fuel],
                    f"Burns {fuel} for a hot meal on the trail. The pot supports fold flat.")
        cup = kind == "Cup"
        capacity = pick([300, 450]) if cup else pick([900, 1200, 1800])
        specs = dict(fuel_type="none", cookware_material=metal, capacity_ml=capacity)
        use = "morning coffee" if cup else ("brewing coffee" if "Kettle" in kind else "simmering stew")
        return (f"{metal.title()} {kind}", (18, 95), [], specs, [metal],
                ["coffee" if "coffee" in use else "cooking"], f"Holds {capacity} ml for {use}. A folding handle saves space in your pack.")

    if category == "lighting-tools":
        kind = pick(["Trail Headlamp", "Camp Lantern", "Field Compass", "Pocket Knife"])
        if kind == "Field Compass":
            return kind, (18, 60), [], {}, ["acrylic"], ["navigation"], "A clear baseplate lets you follow the map under the dial."
        if kind == "Pocket Knife":
            return kind, (35, 90), [], {}, ["stainless steel"], ["tools"], "A folding stainless blade for trimming cord and carving tent pegs."
        light = pick([180, 300, 450, 650])
        seal = pick(["IPX4", "IPX6", "IPX7", "IP68"])
        usb = pick([True, False])
        power = "Recharge over USB-C" if usb else "Runs on three AAA batteries"
        return (kind, (20, 115), [], dict(ip_rating=seal, rechargeable=usb, lumens=light),
                ["aluminum"], ["camp", "rechargeable" if usb else "battery"], f"{light} lumens for finding your way after dark. {power}.")

    if pick([True, False]):
        weave = pick(["herringbone", "twill", "waffle"])
        return ("Wool Blanket", (65, 210), SIZES[category], dict(weave=weave, care="hand wash"),
                ["wool"], ["warm", "cabin"], f"A {weave} weave in pure wool for cold cabin nights. Wash by hand.")
    return ("Stoneware Mug", (18, 48), [], dict(weave="glazed", care="dishwasher safe"),
            ["stoneware"], ["coffee", "cabin"], "Glazed stoneware keeps coffee warm. The wide handle leaves room for both hands.")


def catalog():
    rng = random.Random(20260401)
    for i in range(COUNT):
        category = CATEGORIES[i % len(CATEGORIES)]
        slug = category["slug"]
        kind, prices, sizes, specs, materials, tags, description = design(rng, slug)
        sku = f"TT-{category['code']}-{10000 + i * 7 + i % 13:05d}"
        stock = 0 if rng.random() < 0.12 else rng.randint(1, 95)
        colors = rng.sample(COLORS, rng.randint(1, 3))
        place = rng.choice(PLACE_NAMES)
        name = f"{place} {kind}"
        if "volume_l" in specs:
            name = f"{place} {specs['volume_l']}L {kind}"
        elif "capacity_ml" in specs:
            name = f"{place} {kind} · {specs['capacity_ml']} ml"
        elif "lumens" in specs:
            name = f"{place} {kind} · {specs['lumens']} lm"
        elif "insulation" in specs and specs["insulation"] != "uninsulated":
            name = f"{place} {kind} · {specs['insulation']} lining"
        elif "ankle_cut" in specs and specs["waterproof_membrane"]:
            name = f"{place} Waterproof {kind}"
        yield dict(sku=sku, name=name, brand=rng.choice(CATEGORY_BRANDS[slug]), category=slug,
                   category_label=category["label"], subcategory=kind, description=description,
                   price=rng.randint(*prices) + rng.choice([0.0, 0.5, 0.95]), stock=stock, in_stock=stock > 0,
                   rating=rng.randint(33, 50) / 10, review_count=rng.randint(4, 340),
                   created_at={"$date": rng.randint(1685577600000, 1796083200000)},
                   colors=colors, sizes=sizes, materials=materials, tags=tags, specs=specs)


class Encoder:
    def __init__(self):
        options = ort.SessionOptions()
        options.intra_op_num_threads = int(os.getenv("EMBEDDING_THREADS", "3"))
        self.session = ort.InferenceSession(str(MODEL_DIR / "model_optimized.onnx"), options,
                                            providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)
        self.tokenizer.enable_padding()

    def encode(self, texts):
        batch = self.tokenizer.encode_batch(texts)
        inputs = {"input_ids": np.array([t.ids for t in batch], dtype=np.int64),
                  "attention_mask": np.array([t.attention_mask for t in batch], dtype=np.int64),
                  "token_type_ids": np.array([t.type_ids for t in batch], dtype=np.int64)}
        cls = self.session.run(None, inputs)[0][:, 0, :]
        return cls / np.linalg.norm(cls, axis=1, keepdims=True)

    def query(self, text):
        return self.encode([f"Represent this sentence for searching relevant passages: {text}"])[0]


def vector(values):
    raw = np.asarray(values, dtype=">f4").tobytes()
    return {"$binary": base64.b64encode(raw).decode("ascii")}
