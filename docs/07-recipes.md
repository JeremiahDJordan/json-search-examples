# Application recipes

[Start the example apps](../README.md#quick-start) to inspect these techniques in use. Follow a [shop search](../apps/store/README.md#follow-a-search) or [a question in Folio](../apps/rag/README.md#follow-one-question) from the browser to the CQL statements.

## Shop with facet counts

A facet counts results by value. For books up to $20, count those tagged *walk*. If a shopper can choose only one tag, replace the selected tag with each alternative in turn. Keep other filters unchanged.

<!-- example facets -->

```cql
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"price":{"$lte":20},"tags":"walk"}}');
```

```text
count
3
```

<!-- end -->

### Count from the index

At `ONE` or `LOCAL_ONE`, `SELECT count(*)` with only `expr(...)` can count directly from the JSON index instead of reading every matching row. One replica counts each token range, so a recent write that replica does not have yet can be missing. The first counts after writes or flushes can read rows and take longer while the index compares versions across memtables and SSTables. Turn on query tracing (`TRACING ON` in `cqlsh`, or driver tracing) to see whether a count read from the index lists or why it fell back to reading rows.

| | Counted from the index | Reads rows |
|---|---|---|
| Filter | Equality with a single value, ranges, `$in`, `$exists`, `$size`, `$elemMatch`, and AND, OR and NOT of them | Equality with a whole array or object, `$geoWithin`, `_id` |
| Text | `$match` with words, prefixes, word patterns (`like` and `regex`) and typing errors, `$phrase` on paths with word positions (width plus slop under 256), and `$like` without a wildcard | `$phrase` without word positions or with width plus slop of 256 or more, `$fuzzy` with edits, `$regexp` and `$like` with a wildcard |
| Query | Only `expr(...)` in `WHERE`, at `ONE` or `LOCAL_ONE` | A `LIMIT`, a partition or token range, or a higher consistency level |
| Table | A simple primary key and no TTL | Clustering columns, masked columns or a default TTL |

A TTL on any column of a single row is enough to make a replica read rows, also after it has expired, until a compaction has dropped it.

Set consistency to `LOCAL_ONE` (for example `CONSISTENCY LOCAL_ONE;` in `cqlsh` or `ConsistencyLevel.LOCAL_ONE` in the driver) to count matching books from the index.

<!-- example countindex -->

```cql
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk","price":{"$lte":25}}}');
```

```text
count
5
```

<!-- end -->

The [example shop](../apps/store/README.md#cost-of-a-page) runs each filter group’s counts concurrently with a short deadline and falls back to a capped key read when a count is slow.

The expression has no `aggs` option. For a few known buckets, issue one filtered count per bucket with bounded concurrency. For a small result set, page through all qualifying rows once. Count each tag at most once per book. Counting only the first results would understate the totals.

<!-- example facets.py -->

```python
import json
from collections import Counter
from connect import cluster
from search import read


def counts(session, prepared, ceiling):
    expr = {'filter': {'price': {'$lte': ceiling}}}
    query = prepared.bind((json.dumps(expr, allow_nan=False),))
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
        prepared = session.prepare('SELECT doc FROM guide.books WHERE expr(by_book, ?)')
        print(counts(session, prepared, 20))
```

```text
{'birds': 2, 'camp': 2, 'night': 4, 'plants': 2, 'river': 1, 'sea': 3, 'walk': 3}
```

<!-- end -->

This reads whole documents. For a large catalog, consider maintaining counts for common filter combinations at write time and state how current they are. Separate reads do not share a snapshot.

## Latest books for a tenant

The [shelf layout](02-index.md#one-partition-per-tenant) uses a numeric publication sequence. Get the authorized tenant from the session, bind it as the partition key, then choose the highest sequence numbers from matching books. When the ordering value is already a clustering column (such as a message timestamp), sort directly by [`$key.<column>`](04-sorting.md#sort-by-key-columns) on named partitions instead of copying it into the document. This finds three bird guides on the north shelf.

<!-- example latest -->

```cql
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND expr(by_shelf, '{"filter":{"tags":"birds"},"sort":{"published":-1}}') LIMIT 3;
```

```text
id
23
15
3
```

<!-- end -->

For the latest titles matching words, keep the words in the filter.

<!-- example latesttitle -->

```cql
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND expr(by_shelf, '{"filter":{"title":{"$match":"river"}},"sort":{"published":-1}}') LIMIT 3;
```

```text
id
3
1
```

<!-- end -->

## Suggestions for a search box

Wait for two characters, then pause briefly after each keystroke. Send a small ranked query. Give requests increasing sequence numbers and ignore any reply older than the latest request.

<!-- example suggestions -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":"title","query":"ri","prefix":true}}}') LIMIT 3;
```

```text
id
1
21
3
```

<!-- end -->

The matching books are *River Trails*, *Ridge Routes* and *River Birds*. Select the document along with the key to display its title. These suggestions are matching documents. The index has no endpoint for returning a dictionary of completions. Escape titles as text in your UI.

## Retrieve sources for a chat

Use the [fusion example](06-vectors.md#combine-words-and-meaning) as the retrieval step. In a longer book, give each passage its own row with a stable key, source title, page number and text. Analyze the title and passage, then store an embedding of that passage. Keep the tenant restriction on both reads.

1. Run a word search for the question. In a second query, [bind its embedding](06-vectors.md#bind-the-vector-in-cql) to `ORDER BY embedding ANN OF ?` and pass only the filter to `expr`.
2. Merge by passage key. Trim overlapping passages and fit the text to the model’s input budget.
3. Pass the chosen excerpts and source keys as quoted data. Ask for citations and an explicit “no source found” when they do not answer the question.
4. Accept only citations whose keys belong to the retrieved set. Check access again before opening the source.

Cassandra supplies the rows. The application calls the embedding and answer models.
