# Application recipes

[Start the example apps](../README.md#quick-start) to inspect these techniques in use. Follow a [shop search](../apps/store/README.md#follow-a-search) or [a question in Folio](../apps/rag/README.md#follow-one-question) from the browser to the CQL statements.

## Shop with facet counts

A facet counts results by value. For books up to $20, count those tagged *walk*. If a shopper can choose only one tag, replace the selected tag with each alternative while keeping other filters unchanged.

<!-- example facets -->

```cql
SELECT count(*) FROM guide.books
WHERE doc.price <= 20 AND doc.tags = 'walk';
```

```text
count
3
```

<!-- end -->

### Count from the index

At `ONE` or `LOCAL_ONE`, `SELECT count(*)` with only document conditions can count directly from the JSON index instead of reading every matching row. One replica counts each token range, so a recent write can be missing until that replica receives it, and the first counts after writes or flushes may read rows while comparing versions. Turn on tracing (`TRACING ON` in `cqlsh`) to see whether a count used the index lists.

| | Counted from the index | Reads rows |
|---|---|---|
| Filter | Scalar `=`, ranges, `BETWEEN`, `IN`, `IS [NOT] NULL`, `IS [NOT] MISSING`, `collection_count`, `CONTAINS`, and `AND`/`OR`/`NOT` of them | Whole array or object `=`, `GEO_*`, `expr` `ids` / `_id` |
| Text | `:`, `TOKEN_LIKE`, `TOKEN_REGEX`, `TOKEN_FUZZY`, indexed phrases under 256 positions (also under `NOT`), `LIKE` without a wildcard, `FUZZY ~0` | Unindexed or wide phrases (256+), `FUZZY` with edits, `REGEX`, `LIKE` with a wildcard |
| Query | Only document conditions (or `expr(idx, '{}')`), at `ONE` or `LOCAL_ONE` | No document condition, a `LIMIT`, a partition or token range, or a higher consistency level |
| Table | Simple primary key and no TTL | Clustering columns, static columns or a default TTL |

If any column on a replica holds a TTL cell, that replica reads rows instead of counting from the index, even after the cell expires, until compaction removes it. Set consistency to `LOCAL_ONE` (`CONSISTENCY LOCAL_ONE;` or `ConsistencyLevel.LOCAL_ONE`) to count from the index.

<!-- example countindex -->

```cql
SELECT count(*) FROM guide.books
WHERE doc.tags = 'walk' AND doc.price <= 25;
```

```text
count
5
```

<!-- end -->

The [example shop](../apps/store/README.md#cost-of-a-page) runs each filter group’s counts concurrently with a short deadline and falls back to a capped key read when a count is slow. `SELECT FACET(...)` counts table columns over JSON-filtered rows, not document paths. For a few known buckets, issue one filtered count per bucket; for a small result set, page through qualifying rows once, counting each tag at most once per book.

<!-- example facets.py -->

```python
import json
from collections import Counter
from connect import cluster
from search import read


def counts(session, prepared, ceiling):
    query = prepared.bind((float(ceiling),))
    query.fetch_size = 5
    totals = Counter()
    state = None
    while True:
        page = read(session, query, state)
        for row in page.current_rows:
            totals.update(set(json.loads(row.doc).get('tags', [])))
        state = page.paging_state
        if not state:
            return dict(sorted(totals.items()))


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        prepared = session.prepare(
            'SELECT doc FROM guide.books WHERE doc.price <= (double) ?')
        print(counts(session, prepared, 20))
```

```text
{'birds': 2, 'camp': 2, 'night': 4, 'plants': 2, 'river': 1, 'sea': 3, 'walk': 3}
```

<!-- end -->

This reads whole documents. For a large catalog, maintain counts for common combinations at write time; separate reads do not share a snapshot.

## Find places

Any JSON index supports geographic filters without an extra index option. Store a point either as `{"lat": 52.37, "lon": 4.9}` or as a GeoJSON `Point` object (`{"type": "Point", "coordinates": [4.9, 52.37]}`). In GeoJSON and in CQL `POINT (lon lat)`, write **longitude first**. Distances are in **meters**.

<!-- example places.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.places (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_place ON guide.places (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex';

INSERT INTO guide.places (id,doc) VALUES
(1,'{"name":"River Dock","place":{"lat":52.37,"lon":4.9}}');

INSERT INTO guide.places (id,doc) VALUES
(2,'{"name":"Canal Gate","place":{"type":"Point","coordinates":[4.91,52.375]}}');

INSERT INTO guide.places (id,doc) VALUES
(3,'{"name":"Harbor Point","place":{"lat":52.45,"lon":4.85}}');

INSERT INTO guide.places (id,doc) VALUES
(4,'{"name":"Fjord Hut","place":{"type":"Point","coordinates":[10.75,59.91]}}');
```

<!-- end -->

Find places within 2,000 meters of `(4.9, 52.37)` (`<` or `<=`):

<!-- example geodist -->

```cql
SELECT id FROM guide.places
WHERE GEO_DISTANCE(doc.place, 'POINT (4.9 52.37)') < 2000
ORDER BY doc.name;
```

```text
id
2
1
```

<!-- end -->

Find places inside a bounding box from southwest to northeast:

<!-- example geobox -->

```cql
SELECT id FROM guide.places
WHERE GEO_WITHIN_BOX(doc.place, 'POINT (4.7 52.3)', 'POINT (5.0 52.5)')
ORDER BY doc.name;
```

```text
id
2
3
1
```

<!-- end -->

Find places inside a closed polygon (wrap any `GEO_*` condition in `NOT (...)` to exclude an area):

<!-- example geopoly -->

```cql
SELECT id FROM guide.places
WHERE GEO_WITHIN(doc.place, 'POLYGON ((4.8 52.35, 5.0 52.35, 5.0 52.4, 4.8 52.4, 4.8 52.35))')
ORDER BY doc.name;
```

```text
id
2
1
```

<!-- end -->

## Latest books for a tenant

The [shelf layout](02-index.md#one-partition-per-tenant) uses a numeric publication sequence. Bind the authorized tenant as the partition key and order by `doc.published DESC` (or directly by a [clustering column](04-sorting.md#sort-by-key-columns) such as `sent DESC`).

<!-- example latest -->

```cql
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND doc.tags = 'birds' ORDER BY doc.published DESC LIMIT 3;
```

```text
id
23
15
3
```

<!-- end -->

For the latest titles matching words, keep the words in `WHERE`.

<!-- example latesttitle -->

```cql
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND doc.title : 'river' ORDER BY doc.published DESC LIMIT 3;
```

```text
id
3
1
```

<!-- end -->

## Suggestions for a search box

Wait for two characters and pause briefly after each keystroke. Send a small ranked query with `'prefix': 'true'`, ignore stale replies, and select `doc` with `id` to display escaped titles (*River Trails*, *Ridge Routes*, *River Birds*).

<!-- example suggestions -->

```cql
SELECT id FROM guide.books
ORDER BY doc.title BM25 OF 'ri' LIMIT 3
WITH bm25_options = {'prefix': 'true'};
```

```text
id
1
21
3
```

<!-- end -->

## Dynamic filter pages

When shoppers toggle filters or change the sort order at run time, keep fixed access rules in CQL and pass the dynamic part to [`expr`](08-expr.md): `WHERE doc.inStock = true AND expr(by_book, ?) LIMIT 24`. See the [OpenSearch shop example](09-opensearch.md#dynamic-shop-example).

## Retrieve sources for a chat

Use [fusion.py](06-vectors.md#combine-words-and-meaning) as the retrieval step. Give each passage its own row with key, title, page number, text and embedding, and keep the tenant restriction on both reads.

1. Run a word search (`ORDER BY ... BM25 OF ?`) and a vector search (`ORDER BY embedding ANN OF ?`) with the same filter.
2. Merge by passage key, trim overlapping passages and fit the model’s budget.
3. Pass excerpts and keys as quoted data; ask for citations and an explicit “no source found”.
4. Accept only citations from the retrieved set and recheck access before opening the source.
