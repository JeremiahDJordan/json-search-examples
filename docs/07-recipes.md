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

The [shelf layout](02-index.md#one-partition-per-tenant) uses a numeric publication sequence. Get the authorized tenant from the session, bind it as the partition key, then choose the highest sequence numbers from matching books. This finds three bird guides on the north shelf.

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
