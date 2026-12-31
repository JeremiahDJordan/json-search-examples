"""HTTP routes for the browser and the public endpoint tests."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from cassandra import DriverException, InvalidRequest
from cassandra.cluster import NoHostAvailable
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from store.data import COUNT
from store.search import DEFAULT_GROUPS, Queries, browse, choices, similar, suggest

STATIC = Path(__file__).resolve().parent.parent / "static"
routes = APIRouter()
UNAVAILABLE = "Cassandra is unavailable. Check CASSANDRA_CONTACT_POINTS or run ./examples up cluster from the repository root."


def make_app(lifespan):
    app = FastAPI(lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.include_router(routes)

    @app.middleware("http")
    async def local_edits(request, call_next):
        if request.method == "POST":
            if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                return JSONResponse({"detail": "Send inventory updates as JSON."}, status_code=415)
            # Compare hosts only. A proxy in front of the shop can add HTTPS.
            if urlsplit(request.headers.get("origin", "")).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Save from the shop's own admin page."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(InvalidRequest)
    async def invalid(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.exception_handler(DriverException)
    @app.exception_handler(NoHostAvailable)
    async def unavailable(request, error):
        return JSONResponse({"detail": UNAVAILABLE}, status_code=503)

    return app


def database(request):
    shop = request.app.state
    if shop.session is None:
        raise HTTPException(503, shop.reason)
    return Queries(shop)


@routes.get("/health")
def health(request: Request):
    marker = database(request).run("health").one()
    if not marker or marker.version != request.app.state.version:
        raise HTTPException(503, "Catalog unavailable. Restart with python app.py")
    return {"status": "ready", "products": COUNT, "keyspace": request.app.state.session.keyspace}


@routes.get("/")
@routes.get("/product/{sku}")
@routes.get("/admin")
def page():
    return FileResponse(STATIC / "index.html")


@routes.get("/api/suggest")
def suggestions(request: Request, q: str = Query(max_length=200)):
    db = database(request)
    hits = suggest(db, q.strip()) if len(q.strip()) >= 2 else []
    return {"suggestions": [{k: p[k] for k in ("sku", "name", "brand", "price")} for p in hits],
            "trace": db.trace}


@routes.get("/api/products")
def products(request: Request, q: str = Query("", max_length=200),
             sort: Literal["relevance", "rating", "newest", "price_asc", "price_desc"] = "relevance",
             mode: Literal["keyword", "hybrid"] = "keyword", page_size: int = Query(24, ge=1, le=48),
             cursor: str | None = None, groups: str = DEFAULT_GROUPS,
             include_facets: bool = True, facets_only: bool = False):
    db = database(request)
    params = request.query_params
    selection = {}
    for key, options in choices(params.get("category")).items():
        if key == "in_stock" and params.get(key) == "false":
            continue
        if params.get(key):
            for value in options:
                if str(value).lower() == params[key].lower():
                    selection[key] = value
                    break
            else:
                raise HTTPException(422, f"Unknown {key} option")
    opened = set(groups.split(",")) if include_facets else None
    result = browse(db, q.strip(), selection, sort, mode, page_size, cursor, opened, facets_only)
    return {**result, "trace": db.trace}


def find(db, sku):
    row = db.run("detail", sku).one()
    if not row:
        raise HTTPException(404, "Product not found")
    return json.loads(row.doc), row.embedding


@routes.get("/api/products/{sku}")
def detail(request: Request, sku: str, same_category: bool = False):
    db = database(request)
    product, embedding = find(db, sku)
    hits = similar(db, product, embedding, same_category)
    return {"product": product, "similar": hits, "trace": db.trace}


class Inventory(BaseModel):
    price: Decimal = Field(gt=0, le=10000, decimal_places=2)
    stock: int = Field(ge=0, le=100000, strict=True)


@routes.post("/api/admin/products/{sku}")
def update(request: Request, sku: str, change: Inventory):
    db = database(request)
    product, _ = find(db, sku)
    fields = dict(price=float(change.price), stock=change.stock, in_stock=change.stock > 0)
    product.update(fields)
    db.run("update", product, sku)
    rows = db.run("verify", sku, fields["price"], fields["stock"], fields["in_stock"])
    hits = [json.loads(row.doc) for row in rows.current_rows]
    return {"product": product, "verified_in_search": hits == [product], "trace": db.trace}
