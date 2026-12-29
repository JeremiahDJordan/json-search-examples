"""HTTP behavior against a fresh, disposable catalog on the configured test node."""

import sys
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
    from cassandra import ConsistencyLevel
    from cassandra.cluster import NoHostAvailable
    from fastapi.testclient import TestClient

    from app import OFFLINE, connect, create_app, make_cluster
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


@pytest.fixture(scope="module")
def shops():
    keyspace = "shop_test_" + uuid.uuid4().hex
    with make_cluster() as cluster:
        try:
            session = cluster.connect()
        except NoHostAvailable:
            pytest.exit(OFFLINE, returncode=2)
        try:
            # Create the tables first. Schema changes by both apps at once can leave the nodes with different schemas.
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


def test_filters_and_counts(shops):
    first, _, _ = shops
    root = search(first)
    assert count(root, "category", "packs") == "100+"
    assert all("count" not in option for option in root["facets"]["brand"])
    for option in root["facets"]["rating"]:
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


def test_words_and_numbers(shops):
    first, _, _ = shops
    suggestions = first.get("/api/suggest?q=stormr").json()["suggestions"]
    assert suggestions and all(p["name"].startswith("Stormridge") for p in suggestions)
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
    for sort in ("price_asc", "price_desc", "newest", "rating"):
        args = dict(q=typo, page_size=7, sort=sort, include_facets=False)
        rows = []
        for client in [first, second, first, second]:
            page = search(client, **args)
            rows.extend(page["products"])
            args["cursor"] = page["next_cursor"]
        assert not page["next_cursor"] and len(rows) == len({p["sku"] for p in rows}) == 26
        values = [p["created_at"]["$date"] if sort == "newest" else p["rating" if sort == "rating" else "price"] for p in rows]
        assert values == sorted(values, reverse=sort != "price_asc")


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
        assert similar["values"][0]["filter"]["category"] == "packs"
        assert len(similar["values"][1]) == 384
        for item in detail["similar"]:
            assert item["sku"] != product["sku"] and item["category"] == "packs" and item["in_stock"]
            assert round(product["price"] * .5, 2) <= item["price"] <= round(product["price"] * 1.6, 2)
        args = dict(q="something warm for a rainy hike", mode="hybrid", in_stock=True)
        one = search(first, **args)
        meaning = one["trace"][1]
        assert meaning["cql"] == similar["cql"]
        assert meaning["values"][2:] == [60, 120]
        assert meaning["rows"] == 60
        assert meaning["values"][0] == {"filter": {"in_stock": True}}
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
