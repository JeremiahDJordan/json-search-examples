"""HTTP behavior against a fresh, disposable catalog on the configured test node."""

import json
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import store
    try:
        import pytest
    except ImportError:
        raise SystemExit(store.INSTALL) from None
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))

import pytest

from store import INSTALL

try:
    import numpy as np
    from cassandra import ConsistencyLevel
    from cassandra.cluster import NoHostAvailable
    from fastapi.testclient import TestClient

    import store.search as search_mod
    from app import OFFLINE, connect, create_app, make_cluster
    from store.data import CATALOG
except (ImportError, RuntimeError):
    pytest.exit(INSTALL, returncode=2)
except SystemExit as error:
    pytest.exit(str(error), returncode=2)


@contextmanager
def running(keyspace):
    try:
        shop = create_app(keyspace)
    except SystemExit as error:
        pytest.exit(str(error), returncode=2)
    with TestClient(shop) as client:
        yield client


def wait_until_ready(client):
    deadline = time.monotonic() + 60
    while True:
        response = client.get("/health")
        if response.status_code == 200:
            assert response.json()["products"] == 6000
            return
        reason = response.json()["detail"]
        if time.monotonic() >= deadline or reason != "Connecting to Cassandra":
            pytest.exit(reason, returncode=2)
        time.sleep(.1)


@pytest.fixture
def exact_counts(monkeypatch):
    """Lets counts take longer than in the shop, so that a busy machine still gives every number."""
    monkeypatch.setattr(search_mod, "COUNT_DEADLINE_S", 5)


@pytest.fixture(scope="module")
def shops():
    keyspace = "shop_test_" + uuid.uuid4().hex
    with make_cluster() as cluster:
        try:
            session = cluster.connect()
        except NoHostAvailable:
            pytest.exit(OFFLINE, returncode=2)
        try:
            # Create the tables once, before both apps start.
            connect(keyspace).cluster.shutdown()
            with running(keyspace) as first, running(keyspace) as second:
                wait_until_ready(first)
                wait_until_ready(second)
                yield first, second, keyspace
        finally:
            # Dropping the catalog can flush its indexes before the schema change completes.
            session.execute(f"DROP KEYSPACE IF EXISTS {keyspace}", timeout=60)


def search(client, **args):
    result = client.get("/api/products", params=args)
    assert result.status_code == 200, result.text
    return result.json()


def count(data, key, value):
    return next(o["count"] for o in data["facets"][key] if o["value"] == value)


def catalog_docs():
    with np.load(CATALOG) as archive:
        return [json.loads(str(doc)) for doc in archive["documents"]]


def test_filters_and_counts(shops, exact_counts):
    first, _, _ = shops
    docs = catalog_docs()
    assert first.app.state.statements["count"].consistency_level == ConsistencyLevel.LOCAL_ONE
    assert first.app.state.statements["count_capped"].consistency_level is None
    root = search(first, groups="category,in_stock,price,rating,brand,color")
    assert all(t["cql"] == search_mod.STATEMENTS["count"] for t in root["trace"] if t["name"] == "count")
    assert any(t["name"] == "count" for t in root["trace"])
    for opt in root["facets"]["category"]:
        expected = sum(1 for d in docs if d["category"] == opt["value"])
        assert opt["count"] == str(expected) and expected > 100
    assert count(root, "in_stock", True) == str(sum(1 for d in docs if d["in_stock"]))
    for label, (low, high) in search_mod.BANDS.items():
        expected = sum(1 for d in docs if (low is None or d["price"] >= low) and (high is None or d["price"] < high))
        assert count(root, "price", label) == str(expected)
    for opt in root["facets"]["rating"]:
        assert opt["count"] == str(sum(1 for d in docs if d["rating"] >= opt["value"]))
    for opt in root["facets"]["brand"]:
        assert opt["count"] == str(sum(1 for d in docs if d["brand"] == opt["value"]))
    for opt in root["facets"]["color"]:
        assert opt["count"] == str(sum(1 for d in docs if opt["value"] in d["colors"]))
    default_root = search(first)
    assert all("count" not in option for option in default_root["facets"]["brand"])
    for option in default_root["facets"]["rating"]:
        # A browser writes 4.0 as 4.
        assert search(first, rating=f"{option['value']:g}")["products"]
    choices = dict(category="outerwear", size="M", color="pine", brand="Kestrel Craft")
    result = search(first, **choices, groups="category,specs.insulation", **{"specs.insulation": "merino"})
    assert result["products"]
    for item in result["products"]:
        assert item["specs"]["insulation"] == "merino" and "pine" in item["colors"] and "M" in item["sizes"]
    down = search(first, **choices, **{"specs.insulation": "down"}, page_size=48)
    assert down["products"] and not down["next_cursor"]
    assert count(result, "specs.insulation", "down") == str(len(down["products"]))
    packs = search(first, category="packs", color="pine", brand="Kestrel Craft", page_size=48)
    assert packs["products"] and not packs["next_cursor"]
    assert count(result, "category", "packs") == str(len(packs["products"]))


def test_count_deadline_and_slow_counts(shops):
    first, _, _ = shops
    original_deadline = search_mod.COUNT_DEADLINE_S
    try:
        search_mod.COUNT_DEADLINE_S = 0
        fallback = search(first, groups="category")
        assert count(fallback, "category", "packs") == "100+"
        count_traces = [t for t in fallback["trace"] if t["name"] in ("count", "count_capped")]
        assert count_traces and all(t["name"] == "count_capped" for t in count_traces)
        narrow = search(first, category="outerwear", size="M", color="pine", brand="Kestrel Craft",
                        groups="category", facets_only=True)
        assert int(count(narrow, "category", "packs")) <= 100
    finally:
        search_mod.COUNT_DEADLINE_S = original_deadline

    # Patched slow count: page without groups answers immediately, and slow counts fall back at deadline.
    session = first.app.state.session
    real_execute_async = session.execute_async
    count_stmt = first.app.state.statements["count"]
    gate = threading.Event()
    started = []

    class SlowFuture:
        def add_callbacks(self, callback, errback):
            started.append(True)
            def later():
                gate.wait(5)
                errback(TimeoutError("late"))
            threading.Thread(target=later, daemon=True).start()

    def slow_execute_async(query, *args, **kwargs):
        if getattr(query, "prepared_statement", None) is count_stmt:
            return SlowFuture()
        return real_execute_async(query, *args, **kwargs)

    session.execute_async = slow_execute_async
    try:
        t0 = time.monotonic()
        page = search(first, groups="")
        page_elapsed = time.monotonic() - t0
        assert len(page["products"]) == 24
        assert page_elapsed < 2.0 and not started
        assert not any(t["name"] in ("count", "count_capped") for t in page["trace"])

        t1 = time.monotonic()
        counts_only = search(first, groups="category", facets_only=True)
        counts_elapsed = time.monotonic() - t1
        assert started and counts_elapsed < 2.5
        assert count(counts_only, "category", "packs") == "100+"
        assert all(t["name"] == "count_capped" for t in counts_only["trace"])
    finally:
        session.execute_async = real_execute_async
        gate.set()


def test_words_and_numbers(shops):
    first, _, _ = shops
    suggest_res = first.get("/api/suggest?q=stormr").json()
    suggestions = suggest_res["suggestions"]
    assert suggestions and all(p["name"].startswith("Stormridge") for p in suggestions)
    assert "BM25 OF ?" in suggest_res["trace"][0]["cql"]
    sku_suggest = first.get("/api/suggest?q=1004").json()
    assert sku_suggest["suggestions"] and "doc.sku LIKE ?" in sku_suggest["trace"][0]["cql"]
    for query, sort in [("wterproof prka", "price_asc"), ("Kestrel parkas", "relevance")]:
        items = search(first, q=query, sort=sort)["products"]
        assert items and all("Parka" in p["name"] for p in items)
        if query.startswith("Kestrel"):
            assert all(p["brand"] == "Kestrel Craft" for p in items)
    boots = search(first, q="hiking boots", sort="price_asc")["products"]
    assert boots and all(p["subcategory"] == "Hiking Boot" for p in boots)
    sizes = search(first, q="32L", groups="size")
    assert count(sizes, "size", "18L") == "0"
    packs = sizes["products"]
    assert packs and all(p["specs"]["volume_l"] == 32 for p in packs)
    assert {p["sku"] for p in search(first, q="1004")["products"]} == {
        "TT-CBN-10040", "TT-OWR-10048", "TT-OWR-41004"}


def test_pages_survive_a_restart(shops):
    first, second, keyspace = shops
    typo = "TT-OWR-44496"
    one = search(first, q=typo)
    assert one["fuzzy"] and count(one, "category", "outerwear") == "26"
    assert second.get("/api/products", params={"cursor": one["next_cursor"], "q": "hats"}).status_code == 410
    with running(keyspace) as restarted:
        wait_until_ready(restarted)
        two = search(restarted, q=typo, cursor=one["next_cursor"])
    assert not two["next_cursor"]
    assert len({item["sku"] for item in one["products"] + two["products"]}) == 26
    def sort_key(product, sort):
        if sort == "newest":
            return (-product["created_at"]["$date"],)
        if sort == "rating":
            return (-product["rating"], -product["review_count"])
        return (product["price"] if sort == "price_asc" else -product["price"], -product["rating"])

    for sort in ("price_asc", "price_desc", "newest", "rating"):
        args = dict(q=typo, page_size=7, sort=sort, include_facets=False)
        rows = []
        for client in [first, second, first, second]:
            page = search(client, **args)
            rows.extend(page["products"])
            args["cursor"] = page["next_cursor"]
        assert not page["next_cursor"] and len(rows) == len({p["sku"] for p in rows}) == 26
        keys = [sort_key(p, sort) for p in rows]
        assert keys == sorted(keys)

    # Full-catalog ties break by the secondary field (review_count for rating, rating for price).
    for sort in ("rating", "price_asc", "price_desc"):
        items = search(first, sort=sort, groups="", page_size=48)["products"]
        keys = [sort_key(p, sort) for p in items]
        assert len(items) == 48 and keys == sorted(keys)
        if sort == "rating":
            assert len({p["rating"] for p in items}) == 1 and len({p["review_count"] for p in items}) > 1
        elif sort == "price_asc":
            assert any(a["price"] == b["price"] and a["rating"] > b["rating"] for a, b in zip(items, items[1:]))


def test_live_inventory(shops):
    first, second, keyspace = shops
    sku = "TT-OWR-10000"
    path = "/api/admin/products/" + sku
    assert count(search(second, q=sku), "in_stock", True) == "1"
    update = {"price": 50, "stock": 0}
    assert first.post(path, headers={"Origin": "https://other.invalid"}, json=update).status_code == 403
    assert first.post(path, headers={"Origin": "http://testserver"}, data=update).status_code == 415
    saved = first.post(path, headers={"Origin": "https://testserver"}, json=update)
    assert saved.json()["verified_in_search"]
    assert "doc.sku = (text) ?" in saved.json()["trace"][-1]["cql"]
    result = search(second, q=sku)
    assert [o["count"] for o in result["facets"]["price"]] == ["0", "1", "0", "0"]
    assert count(result, "in_stock", True) == "0"
    assert not search(second, q=sku, in_stock=True)["products"]
    with running(keyspace) as restarted:
        wait_until_ready(restarted)
        product = restarted.get("/api/products/" + sku).json()["product"]
        assert product["price"] == 50 and product["stock"] == 0


def test_vectors_and_hybrid_pages(shops):
    first, second, _ = shops
    assert first.app.state.statements["nearest"].consistency_level == ConsistencyLevel.LOCAL_ONE
    assert first.app.state.statements["top"].consistency_level is None
    warnings = []
    originals = []
    for client in (first, second):
        session = client.app.state.session
        real_execute = session.execute
        originals.append((session, real_execute))

        def checked_execute(*args, _real=real_execute, **kwargs):
            result = _real(*args, **kwargs)
            if result.response_future.warnings:
                warnings.extend(result.response_future.warnings)
            return result

        session.execute = checked_execute
    try:
        detail = first.get("/api/products/TT-PCK-10016?same_category=true").json()
        product = detail["product"]
        assert len(detail["similar"]) == 6
        similar = detail["trace"][-1]
        assert "ORDER BY embedding ANN OF ? LIMIT ? WITH ann_options = {'rerank_k': ?}" in similar["cql"]
        assert similar["values"][2:] == [6, 60]
        assert {"term": {"category": "packs"}} in similar["values"][0]["query"]["bool"]["filter"]
        assert similar["values"][0]["query"]["bool"]["must_not"] == [{"ids": {"values": [product["sku"]]}}]
        assert len(similar["values"][1]) == 384
        for item in detail["similar"]:
            assert item["sku"] != product["sku"] and item["category"] == "packs" and item["in_stock"]
            assert round(product["price"] * .5, 2) <= item["price"] <= round(product["price"] * 1.6, 2)
        args = dict(q="something warm for a rainy hike", mode="hybrid", in_stock=True)
        one = search(first, **args)
        meaning = one["trace"][1]
        assert meaning["cql"] == similar["cql"]
        assert meaning["values"][2:] == [60, 300]
        assert meaning["rows"] == 60
        assert meaning["values"][0] == {"query": {"bool": {"filter": [{"term": {"in_stock": True}}]}}}
        assert len(meaning["values"][1]) == 384
        unfiltered = search(first, q=args["q"], mode="hybrid")
        assert unfiltered["trace"][1]["values"][0] == {}
        assert "count" not in one["facets"]["category"][0]
        assert any(len(p["sources"]) == 2 for p in one["products"])
        two = search(second, **args, cursor=one["next_cursor"])
        items = one["products"] + two["products"]
        assert len({p["sku"] for p in items}) == 48 and all(p["in_stock"] for p in items)
    finally:
        for session, real_execute in originals:
            session.execute = real_execute
    assert not warnings, warnings


def test_each_filter_and_all_together(shops):
    first, _, _ = shops
    single_filters = [
        {"category": "outerwear"},
        {"in_stock": "true"},
        {"price": "$50 to under $120"},
        {"rating": "4.5"},
        {"brand": "Kestrel Craft"},
        {"color": "pine"},
        {"size": "M"},
    ]
    for params in single_filters:
        res = search(first, include_facets=False, **params)
        assert res["products"], params
    # All filters together (including category-specific specs)
    combined = search(
        first,
        include_facets=False,
        category="outerwear",
        in_stock="true",
        price="$120 to under $250",
        rating="3.5",
        brand="Kestrel Craft",
        color="pine",
        size="M",
        **{"specs.insulation": "down", "specs.windproof": "true", "specs.waterproof_mm": "10000"},
    )
    for item in combined["products"]:
        assert item["category"] == "outerwear" and item["in_stock"]
        assert 120 <= item["price"] < 250 and item["rating"] >= 3.5
        assert item["brand"] == "Kestrel Craft" and "pine" in item["colors"] and "M" in item["sizes"]
        assert item["specs"]["insulation"] == "down" and item["specs"]["windproof"] is True
        assert item["specs"]["waterproof_mm"] >= 10000


def test_edge_inputs_no_error(shops):
    first, _, _ = shops
    queries = [
        "",
        "   ",
        "a",
        '"rain jacket"',
        "men's 'parka'",
        "*",
        "?",
        "\\",
        "%",
        "_",
        "{}",
        '{"query":{"match_all":{}}}',
        "🔥",
        "🔥 parka",
        ("rain " * 39).strip(),
        "a" * 64,
    ]
    for q in queries:
        for mode in ("keyword", "hybrid"):
            res = first.get("/api/products", params={"q": q, "mode": mode, "include_facets": False})
            assert res.status_code == 200, (q, mode, res.status_code, res.text)
        res = first.get("/api/products", params={"q": q, "sort": "price_asc", "groups": "category"})
        assert res.status_code == 200, (q, "price_asc", res.status_code, res.text)
        sug = first.get("/api/suggest", params={"q": q})
        assert sug.status_code == 200, (q, "suggest", sug.status_code, sug.text)
    for q in ("kestrel p", "1004", "TT-OWR-10000"):
        sug = first.get("/api/suggest", params={"q": q})
        assert sug.status_code == 200, (q, "suggest", sug.status_code, sug.text)
    # Single words longer than 64 characters are refused by fuzziness (HTTP 400, never 500).
    for long_q in ("a" * 100, "TT-OWR-" + "9" * 60):
        res = first.get("/api/products", params={"q": long_q, "include_facets": False})
        assert res.status_code in (200, 400), (long_q, res.status_code, res.text)
        assert first.get("/api/suggest", params={"q": long_q}).status_code == 200


def test_words_with_digits(shops):
    first, _, _ = shops
    for q in ("32L pack", "mx4410"):
        for mode in ("keyword", "hybrid"):
            res = first.get("/api/products", params={"q": q, "mode": mode, "include_facets": False})
            assert res.status_code == 200, (q, mode, res.status_code, res.text)
        res = first.get("/api/products", params={"q": q, "sort": "price_asc", "groups": "category"})
        assert res.status_code == 200, (q, "price_asc", res.status_code, res.text)
        sug = first.get("/api/suggest", params={"q": q})
        assert sug.status_code == 200, (q, "suggest", sug.status_code, sug.text)
