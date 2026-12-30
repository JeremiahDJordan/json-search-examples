# Find similar documents

An embedding is a list of numbers representing the meaning of a document. Generate it in the application. Use the same model, dimensions and preprocessing for indexed documents and questions, following the model’s instructions for each. When a book changes, write the new text and embedding together.

## Store and search

The [catalog](01-start.md#five-minute-start) uses three hand-written dimensions for walking, night and wildlife. Store vectors beside the document. Their SAI sets the comparison. Cosine compares directions and rejects zero or near-zero vectors on writes and reads. All components must be finite.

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

## Bind the vector in CQL

Use `ORDER BY embedding ANN OF` for approximate nearest neighbors. In a prepared statement, bind the expression as a JSON string and the vector as a list of floats. The driver sends the list as a CQL `vector<float, 3>`, just as it does on an insert.

Use `'{}'` to search all documents. Rows without a live vector do not qualify. The three books nearest to the walking vector are *River Trails*, *Coast Paths* and *Dune Tracks*.

<!-- example nearest -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, '{}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3;
```

```text
id
1
4
10
```

<!-- end -->

To restrict the search, put only `filter` in the expression. Only matching documents can appear in the result; Cassandra chooses how to combine the filter and the vector search. Only two books match the river tag.

<!-- example filtered -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"tags":"river"}}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3 WITH ann_options = {'rerank_k': 20};
```

```text
id
1
3
```

<!-- end -->

Set `LIMIT` from 1 through 1,000. Vector searches return a single page even if the driver requests fewer rows. The [page weight limit](04-sorting.md#read-a-page) can cut that page short. Rows with equal scores come in any order.

A vector search reads one replica (`ONE` or `LOCAL_ONE`). Set `LOCAL_ONE` on the statement; a higher level such as `LOCAL_QUORUM` is lowered to one replica with a warning to the client, and `SERIAL` and `LOCAL_SERIAL` are refused. When a replica fails, Cassandra asks another one. Right after a write, a vector search can still miss the change, because it asks only one replica, which may not have it yet. A read by key at `LOCAL_QUORUM` shows it.

## Choose candidates

The optional `rerank_k` in `WITH ann_options` sets how many candidate vectors to compare. Choose a value of at least `LIMIT` (up to the `sai_ann_rerank_k_max_value` guardrail, 4,000 by default), set `0` or less to turn reranking off, or omit the clause to let Cassandra choose. The example above asks for 20 candidates and returns up to three books. You can also set the boolean `use_pruning` option in `WITH ann_options`.

Prepare this statement once to vary both counts between searches. Keep the option name in the CQL and bind its value as an `int`.

<!-- example ann.cql#0 -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, ?)
ORDER BY embedding ANN OF ? LIMIT ? WITH ann_options = {'rerank_k': ?};
```

<!-- end -->

For the river search, bind `'{"filter":{"tags":"river"}}'`, `[1.0, 0.0, 0.0]`, `3` and `20`, in that order. The [Python example](#combine-words-and-meaning) binds the candidate count with a fixed limit.

A larger `rerank_k` finds more of the rows that are really the nearest, and costs more. It changes nothing when all eligible vectors are compared. Test with questions whose expected hits you know.

## Put the vector in JSON

To send the query as a single JSON string, put the vector in a `$vector` sort and the optional candidate count in `candidates`. This gives the same search as the filtered CQL example. Use one form per statement.

<!-- example jsonvector -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"river"},"sort":{"$vector":[1,0,0]},"candidates":20}') LIMIT 3;
```

```text
id
1
3
```

<!-- end -->

For a long vector, `$binary` accepts base64 of 32-bit floats, highest byte first. This encodes `[1,0,0]` for the unfiltered search.

<!-- example binary -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$vector":{"$binary":"P4AAAAAAAAAAAAAA"}}}') LIMIT 3;
```

```text
id
1
4
10
```

<!-- end -->

## Combine words and meaning

A word **filter** can restrict a vector sort. This discards every document that lacks the word.

<!-- example combined -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":{"$match":"river"}}}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3;
```

```text
id
1
3
```

<!-- end -->

For a result that can come from **either** search, run two reads. A query cannot combine a text sort and a vector sort. Use the same eligibility and access filters on both. Do not add a text score to a vector similarity. They use different scales.

![Two independent lists contribute points to the same book. Add the points and sort the books by their totals.](fusion.svg)

Reciprocal rank fusion awards each hit `1 / (60 + rank)` points per list, starting at rank 1. A missing book gets zero from that list. The constant 60 is a choice in this example. It gives a book appearing in both lists a good chance to outrank a single high hit. Increase the number fetched per list if too many useful books miss the cutoff.

Run [fusion.py](examples/fusion.py) with the [connection](examples/connect.py) and [read](examples/search.py) helpers. It merges by primary key, breaks equal totals by ID and returns three sources.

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


def retrieve(session, text, nearest, question, embedding, filters, candidates):
    expr = {'filter': filters} if filters else {}
    sort = {'$search': {'path': ['title', 'summary'], 'query': question}}
    text_query = text.bind((json.dumps({**expr, 'sort': sort}, allow_nan=False),))
    vector_query = nearest.bind((json.dumps(expr, allow_nan=False), embedding, candidates))
    words = list(read(session, text_query))
    near = list(read(session, vector_query))
    docs = {row.id: json.loads(row.doc) for row in words + near}
    ids = fuse([row.id for row in words], [row.id for row in near])
    return [(key, docs[key]) for key in ids[:3]]


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        text = session.prepare(
            'SELECT id,doc FROM guide.books WHERE expr(by_book, ?) LIMIT 5')
        nearest = session.prepare(
            'SELECT id,doc FROM guide.books WHERE expr(by_book, ?) '
            "ORDER BY embedding ANN OF ? LIMIT 5 WITH ann_options = {'rerank_k': ?}")
        nearest.consistency_level = ConsistencyLevel.LOCAL_ONE
        for key, doc in retrieve(session, text, nearest, 'river trails', [1, 0, 0],
                                 {'price': {'$lte': 24}}, candidates=20):
            print(key, doc['title'])
```

```text
1 River Trails
2 Night Trails
4 Coast Paths
```

<!-- end -->
