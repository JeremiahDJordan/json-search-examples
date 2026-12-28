"""The shop's queries. Start at browse(), then follow expression() and facets()."""

import json
import re
import secrets
import time
from collections import Counter

from fastapi import HTTPException

from store.data import BRANDS, CATEGORY_LABELS, COLORS, SIZES

SORT = {"price_asc": {"price": 1}, "price_desc": {"price": -1}, "newest": {"created_at": -1}, "rating": {"rating": -1}}
WEIGHTS = {"name": 4, "brand": 2.5, "tags": 2, "subcategory": 1.5, "description": 1}
FUZZY = {"maxEdits": 2, "prefixLength": 1}
BANDS = {"Under $50": (None, 50), "$50 to under $120": (50, 120),
         "$120 to under $250": (120, 250), "$250+": (250, None)}
SPECS = {
    "outerwear": {"insulation": ["down", "merino", "fleece", "synthetic", "uninsulated"],
                  "windproof": [True], "waterproof_mm": [10000, 20000]},
    "footwear": {"ankle_cut": ["low", "mid", "high"], "sole_grip": ["deep-lug", "wet-rock", "all-terrain"],
                 "waterproof_membrane": [True]},
    "packs": {"frame_type": ["internal", "wire", "frameless"], "volume_l": [20, 35]},
    "camp-kitchen": {"fuel_type": ["isobutane", "wood", "alcohol", "none"],
                     "cookware_material": ["titanium", "enamel steel", "anodized aluminum"]},
    "lighting-tools": {"ip_rating": ["IPX4", "IPX6", "IPX7", "IP68"], "rechargeable": [True]},
    "cabin-goods": {"weave": ["herringbone", "twill", "waffle", "glazed"],
                    "care": ["hand wash", "dishwasher safe"]},
}
DEFAULT_GROUPS = "category,in_stock,price"
MAX_RANKED = 1000


def sku_pattern(q):
    # A capacity like 32L is a size. Product numbers have a prefix or a numeric fragment.
    if re.fullmatch(r"(?:TT(?:-[A-Z]{0,3}(?:-[A-Z0-9]*)?)?|[A-Z]{3}-[0-9]+|[0-9]{3,})", q.upper()):
        return {"$like": f"%{q.upper()}%"}


def filters(selection):
    result = {}
    for key, value in selection.items():
        if key == "price":
            low, high = BANDS[value]
            result["price"] = {op: n for op, n in (("$gte", low), ("$lt", high)) if n is not None}
        elif key in ("rating", "specs.waterproof_mm", "specs.volume_l"):
            result[key] = {"$gte": value}
        else:
            result[{"size": "sizes", "color": "colors"}.get(key, key)] = value
    return result


def expression(q, selection, sort, sku=None, meaning=False):
    where = filters(selection)
    order = SORT.get(sort, SORT["rating"])
    if sku:
        where["sku"] = sku
    elif q.upper() in SIZES["packs"]:
        if "sizes" in where:
            where = {"$and": [where, {"sizes": q.upper()}]}
        else:
            where["sizes"] = q.upper()
    elif q:
        words = {"query": q, "matchCriteria": "any" if meaning else "all", "fuzzy": FUZZY}
        if sort == "relevance":
            order = {"$search": {**words, "path": WEIGHTS}}
        else:
            where[", ".join(WEIGHTS)] = {"$match": words}
    return {"filter": where, "sort": order} if where else {"sort": order}


def suggest(q):
    sku = sku_pattern(q)
    if sku:
        return {"filter": {"sku": sku}, "sort": SORT["rating"]}
    return {"sort": {"$search": {"query": q, "path": {"name": 3, "brand": 2},
                                  "prefix": True, "matchCriteria": "all"}}}


def similar(db, product, embedding, same_category):
    price = product["price"]
    where = {"in_stock": True, "_id": {"$ne": product["sku"]},
             "price": {"$gte": round(price * .5, 2), "$lte": round(price * 1.6, 2)}}
    if same_category:
        where["category"] = product["category"]
    return db.nearest("similar", where, embedding)


def choices(category):
    sizes = SIZES.get(category, []) if category else list(dict.fromkeys(s for group in SIZES.values() for s in group))
    groups = {"in_stock": [True], "category": list(CATEGORY_LABELS), "price": list(BANDS),
              "rating": [4.5, 4, 3.5], "brand": BRANDS, "color": COLORS}
    if sizes:
        groups["size"] = sizes
    for key, values in SPECS.get(category, {}).items():
        groups[f"specs.{key}"] = values
    return groups


def option_label(key, value):
    if key == "category":
        return CATEGORY_LABELS[value]
    if key == "in_stock":
        return "In stock only"
    if key == "rating":
        return f"{value:.1f} ★ & up"
    if key == "specs.volume_l":
        return f"{value} L+"
    if key == "specs.waterproof_mm":
        return f"{value:,} mm+"
    if value is True:
        return "Yes"
    return value[0].upper() + value[1:]


def facets(db, q, selection, sku, groups):
    """Count a replacement in each group, retaining the other selected filters."""
    result = {}
    for key, values in choices(selection.get("category")).items():
        options = []
        for value in values:
            option = {"value": value, "label": option_label(key, value)}
            if key in groups:
                trial = {**selection, key: value}
                if key == "category" and value != selection.get("category"):
                    trial = {k: v for k, v in trial.items() if k != "size" and not k.startswith("specs.")}
                where = expression(q, trial, "rating", sku)["filter"]
                count = len(db.run("count", {"filter": where}, 101).current_rows)
                option["count"] = "100+" if count > 100 else str(count)
            options.append(option)
        result[key] = options
    return result


def hybrid(db, q, selection):
    text = db.top(expression(q, selection, "relevance", meaning=True), 60)
    nearest = db.nearest("meaning", filters(selection), db.encoder.query(q).tolist())

    # Reciprocal rank fusion gives each list an equal vote, independent of the score scale.
    scores = Counter()
    products = {}
    for source, hits in (("Text", text), ("Meaning", nearest)):
        for rank, product in enumerate(hits, 1):
            sku = product["sku"]
            scores[sku] += 1 / (60 + rank)
            products.setdefault(sku, product).setdefault("sources", []).append(source)
    return [products[sku] for sku in sorted(scores, key=lambda s: (-scores[s], s))]


def browse(db, q, selection, sort, mode, page_size, cursor, groups, facets_only=False):
    sku = sku_pattern(q)
    capacity = q.upper() in SIZES["packs"]
    meaning = bool(q and not sku and not capacity and mode == "hybrid" and sort == "relevance")
    used = "hybrid" if meaning else "sku" if sku else "size" if capacity else "keyword"
    key = json.dumps([q, selection, sort, used, page_size], sort_keys=True)
    previous = None
    if cursor is not None:
        previous = db.run("resume", cursor).one()
        if not previous or previous.request != key:
            raise HTTPException(410, "This page link expired or the filters changed. Restart the search.")

    fuzzy = previous.fuzzy if previous else False
    if sku and not previous and len(q) >= 5:
        fuzzy = not db.run("count", {"filter": {"sku": sku}}, 1).one()
    if fuzzy:
        sku = {"$fuzzy": {"value": q.upper(), **FUZZY}}

    result = {"mode_used": used, "fuzzy": fuzzy, "next_cursor": None, "products": []}
    if not cursor and groups is not None:
        result["facets"] = facets(db, q, selection, sku, set() if meaning else groups)
    if facets_only:
        return result

    state = remaining = None
    position = previous.position if previous else 0
    if meaning:
        if previous:
            # Keep the original ranking but read current prices and stock.
            ranked = json.loads(previous.remaining)
            ids = [sku for sku, _ in ranked[:page_size]]
            where = {**filters(selection), "_id": {"$in": ids}}
            rows = db.top({"filter": where}, len(ids))
            by_id = {p["sku"]: p for p in rows}
            products = [dict(by_id[sku], sources=sources) for sku, sources in ranked[:page_size] if sku in by_id]
        else:
            products = hybrid(db, q, selection)
            ranked = [(p["sku"], p["sources"]) for p in products]
            products = products[:page_size]
        if len(ranked) > page_size:
            remaining = json.dumps(ranked[page_size:])
    else:
        state = previous.state if previous else None
        expr = expression(q, selection, sort, sku)
        if "$search" in expr["sort"]:
            rows = db.run("top", expr, MAX_RANKED, size=page_size, state=state)
        else:
            rows = db.run("browse", expr, size=page_size, state=state)
        products = [json.loads(row.doc) for row in rows.current_rows]
        state = rows.paging_state
        result["capped"] = "$search" in expr["sort"] and position + len(products) >= MAX_RANKED

    result["products"] = products
    if state or remaining:
        token = secrets.token_urlsafe(24)
        db.run("save", token, key, state, remaining, position + len(products), fuzzy)
        result["next_cursor"] = token
    return result


STATEMENTS = {
    "browse": "SELECT doc FROM gear WHERE expr(gear_search, ?)",
    "top": "SELECT doc FROM gear WHERE expr(gear_search, ?) LIMIT ?",
    "meaning": "SELECT doc FROM gear WHERE expr(gear_search, ?) ORDER BY embedding ANN OF ? "
               "LIMIT 60 WITH ann_options = {'rerank_k': 120}",
    "similar": "SELECT doc FROM gear WHERE expr(gear_search, ?) ORDER BY embedding ANN OF ? "
               "LIMIT 6 WITH ann_options = {'rerank_k': 60}",
    "count": "SELECT id FROM gear WHERE expr(gear_search, ?) LIMIT ?",
    "detail": "SELECT doc, embedding FROM gear WHERE id = ?",
    "update": "UPDATE gear SET doc = ? WHERE id = ?",
    "save": "INSERT INTO pages (page_id, request, state, remaining, position, fuzzy) VALUES (?, ?, ?, ?, ?, ?) USING TTL 900",
    "resume": "SELECT request, state, remaining, position, fuzzy FROM pages WHERE page_id = ?",
    "health": "SELECT version FROM shop_load WHERE id = 'catalog'",
}


class Queries:
    """One request's database calls, also shown in the query drawer."""

    def __init__(self, shop):
        self.session = shop.session
        self.statements = shop.statements
        self.encoder = shop.encoder
        self.trace = []

    def run(self, name, *args, size=None, state=None):
        values = [json.dumps(x, separators=(",", ":")) if isinstance(x, dict) else x for x in args]
        bound = self.statements[name].bind(values)
        if size:
            bound.fetch_size = size
        start = time.monotonic()
        rows = self.session.execute(bound, paging_state=state)
        elapsed = round((time.monotonic() - start) * 1000, 2)
        shown = ["Server-side cursor values omitted"] if name in ("save", "resume") else args
        self.trace.append(dict(name=name, cql=STATEMENTS[name], values=shown, ms=elapsed,
                               rows=len(rows.current_rows), fetch_size=size))
        return rows

    def top(self, expr, limit):
        return [json.loads(row.doc) for row in self.run("top", expr, limit, size=limit).current_rows]

    def nearest(self, name, where, embedding):
        expression = {"filter": where} if where else {}
        return [json.loads(row.doc) for row in self.run(name, expression, embedding)]
