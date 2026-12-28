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

Supply a vector in `sort`. Rows without a live vector do not qualify. The nearest three here are *River Trails*, *Coast Paths* and *Dune Tracks*.

<!-- example nearest -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$vector":[1,0,0]}}') LIMIT 3;
```

```text
id
1
4
10
```

<!-- end -->

Filter before selecting the nearest rows. There are only two matching river books.

<!-- example filtered -->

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

## Send a vector as base64

Real embeddings have hundreds of numbers. Written out in JSON, each takes about 20 characters. Send base64 instead. Pack the numbers as 32-bit floats, highest byte first, and put the encoded text in `$binary`. The vector shrinks to about a quarter, stays exact and the server doesn't have to read decimal numbers. This is the first search above with its three numbers in base64.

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

The function `binary` in the [example below](#combine-words-and-meaning) does this in Python. For an insert, bind the list to the `vector` column. The driver sends it in binary.

## Choose candidates

Only a `$vector` sort accepts `candidates` at the root. It controls how many matching neighbors each node seeks. Choose a value from CQL `LIMIT` through 1,000. Partitions searched separately with `IN` share it, each getting at least `LIMIT`.

Leave it out to let the node choose. A larger search can miss fewer close neighbors but costs more work. It changes nothing when all eligible vectors are compared. Treat nearest-neighbor ranking as approximate. Test changes with representative questions whose expected hits you know.

## Combine words and meaning

A word **filter** can restrict a vector sort. This discards every document that lacks the word.

<!-- example combined -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":"river"}},"sort":{"$vector":[1,0,0]}}') LIMIT 3;
```

```text
id
1
3
```

<!-- end -->

For a result that can come from **either** search, run two reads. The server accepts only one sort. Use the same eligibility and access filters on both. Do not add a text score to a vector similarity. They use different scales.

![Two independent lists contribute points to the same book. Add the points and sort the books by their totals.](fusion.svg)

Reciprocal rank fusion awards each hit `1 / (60 + rank)` points per list, starting at rank 1. A missing book gets zero from that list. The constant 60 is a choice in this example. It gives a book appearing in both lists a good chance to outrank a single high hit. Increase the number fetched per list if too many useful books miss the cutoff.

Run [fusion.py](examples/fusion.py) with the [connection](examples/connect.py) and [read](examples/search.py) helpers. It merges by primary key, breaks equal totals by ID and returns three sources.

<!-- example fusion.py -->

```python
import base64
import json
import struct
from collections import defaultdict
from connect import cluster
from search import read


def fuse(*lists):
    scores = defaultdict(float)
    for ids in lists:
        for rank, key in enumerate(ids, 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def binary(vector):
    floats = struct.pack(f'>{len(vector)}f', *vector)
    return {'$binary': base64.b64encode(floats).decode('ascii')}


def retrieve(session, statement, question, embedding, filters):
    def query(order):
        expr = dict(filter=filters, sort=order)
        bound = statement.bind((json.dumps(expr, allow_nan=False),))
        return list(read(session, bound))

    words = query({'$search': {'path': ['title', 'summary'], 'query': question}})
    near = query({'$vector': binary(embedding)})
    docs = {row.id: json.loads(row.doc) for row in words + near}
    ids = fuse([row.id for row in words], [row.id for row in near])
    return [(key, docs[key]) for key in ids[:3]]


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        statement = session.prepare(
            'SELECT id,doc FROM guide.books WHERE expr(by_book, ?) LIMIT 5')
        for key, doc in retrieve(session, statement, 'river trails', [1, 0, 0],
                                 {'price': {'$lte': 24}}):
            print(key, doc['title'])
```

```text
1 River Trails
2 Night Trails
4 Coast Paths
```

<!-- end -->
