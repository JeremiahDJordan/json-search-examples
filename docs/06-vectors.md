# Find similar documents

An embedding is a list of numbers representing the meaning of a document. Generate it in the application with the same model, dimensions and preprocessing for documents and questions. When a book changes, write the new text and embedding together.

## Store and search

The [catalog](01-start.md#five-minute-start) uses three hand-written dimensions for walking, night and wildlife. Store vectors beside the document; their Storage-Attached Index (SAI) sets `similarity_function` to `cosine` (default), `dot_product` or `euclidean`. Cosine compares directions and rejects zero or near-zero vectors on writes and reads. All components must be finite.

<!-- example start.cql#3 -->

```cql
CREATE CUSTOM INDEX IF NOT EXISTS by_embedding ON guide.books (embedding)
USING 'StorageAttachedIndex'
WITH OPTIONS = {'similarity_function':'cosine'};
```

<!-- end -->

<!-- example start.cql#4 -->

```cql
INSERT INTO guide.books (id,doc,embedding) VALUES
(1,'{"title":"River Trails","summary":"Walk beside water","price":12,"tags":["walk","river"],"sale":null}',[1,0,0]);
```

<!-- end -->

## Search with ANN OF

Use `ORDER BY embedding ANN OF` for approximate nearest neighbors. In a prepared statement, bind the vector as a list of floats (`vector<float, 3>`). Rows without a live vector do not qualify. The three books nearest to the walking vector are *River Trails*, *Coast Paths* and *Dune Tracks*.

<!-- example nearest -->

```cql
SELECT id FROM guide.books
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3;
```

```text
id
1
4
10
```

<!-- end -->

Add CQL document conditions in `WHERE` to restrict the search. Only matching documents can appear; Cassandra chooses how to combine the filter and vector search. Only two books match the river tag.

<!-- example filtered -->

```cql
SELECT id FROM guide.books WHERE doc.tags = 'river'
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3 WITH ann_options = {'rerank_k': 20};
```

```text
id
1
3
```

<!-- end -->

Set `LIMIT` from 1 through 1,000. Vector searches return one page even with a smaller driver fetch size, and rows with equal scores arrive in any order. An operator [page byte limit](12-reference.md#for-operators) can cut that page short.

A vector search reads one replica (`ONE` or `LOCAL_ONE`). Set `LOCAL_ONE` on the statement; a higher level such as `LOCAL_QUORUM` is lowered to one replica with a warning, and `SERIAL` and `LOCAL_SERIAL` are refused. Right after a write, a vector search can miss the change until that replica receives it; a key read at `LOCAL_QUORUM` shows it.

For filters built at run time, combine `WHERE expr(by_book, ?)` with `ORDER BY embedding ANN OF ?`, or put the vector in JSON with [`knn`](09-opensearch.md) or [the Data API](10-data-api.md).

## Tune reranking

Pass `WITH ann_options` to tune vector search:

- `rerank_k`: how many vectors to rerank before taking the top `LIMIT`. Set it to at least `LIMIT` (up to `sai_ann_rerank_k_max_value`, default 4,000), set `0` or less to turn reranking off, or omit it for automatic selection.
- `use_pruning`: boolean to enable or disable graph pruning.

Prepare this statement once to vary both counts between searches. Keep the option name in CQL and bind its value as an `int`.

<!-- example ann.cql#0 -->

```cql
SELECT id FROM guide.books WHERE doc.tags = (text) ?
ORDER BY embedding ANN OF ? LIMIT ? WITH ann_options = {'rerank_k': ?};
```

<!-- end -->

For the river search, bind `'river'`, `[1.0, 0.0, 0.0]`, `3` and `20`. A larger `rerank_k` improves recall at higher cost; test with questions whose expected hits you know.

## Combine words and meaning

A word **filter** can restrict a vector search, discarding documents that lack the word.

<!-- example combined -->

```cql
SELECT id FROM guide.books WHERE doc.title : 'river'
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3;
```

```text
id
1
3
```

<!-- end -->

For hits from **either** words or meaning, run two reads with the same access and eligibility filters and merge by primary key. A query cannot combine `BM25 OF` and `ANN OF`, and their scores use different scales.

![Two independent lists contribute points to the same book. Add the points and sort the books by their totals.](fusion.svg)

Reciprocal rank fusion awards `1 / (60 + rank)` per list starting at rank 1. Run [fusion.py](examples/fusion.py) with [connect.py](examples/connect.py) and [search.py](examples/search.py); it combines a dynamic filter in `expr` with CQL `BM25 OF` and `ANN OF`.

<!-- example fusion.py -->

```python
import json
from collections import defaultdict
from cassandra import ConsistencyLevel
from connect import cluster
from search import read


def fuse(*lists):
    scores = defaultdict(float)
    for ids in lists:
        for rank, key in enumerate(ids, 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def retrieve(session, text, nearest, question, embedding, filters, rerank_k):
    expr = json.dumps({'query': {'bool': {'filter': filters}}} if filters else {}, allow_nan=False)
    words = list(read(session, text.bind((expr, question))))
    near = list(read(session, nearest.bind((expr, embedding, rerank_k))))
    docs = {row.id: json.loads(row.doc) for row in words + near}
    ids = fuse([row.id for row in words], [row.id for row in near])
    return [(key, docs[key]) for key in ids[:3]]


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        text = session.prepare(
            'SELECT id, doc FROM guide.books WHERE expr(by_book, ?) '
            "ORDER BY (doc.title, doc.summary) BM25 OF ? LIMIT 5 WITH bm25_options = {'operator': 'OR'}")
        nearest = session.prepare(
            'SELECT id, doc FROM guide.books WHERE expr(by_book, ?) '
            "ORDER BY embedding ANN OF ? LIMIT 5 WITH ann_options = {'rerank_k': ?}")
        nearest.consistency_level = ConsistencyLevel.LOCAL_ONE
        for key, doc in retrieve(session, text, nearest, 'river trails', [1, 0, 0],
                                 [{'range': {'price': {'lte': 24}}}], rerank_k=20):
            print(key, doc['title'])
```

```text
1 River Trails
2 Night Trails
4 Coast Paths
```

<!-- end -->
