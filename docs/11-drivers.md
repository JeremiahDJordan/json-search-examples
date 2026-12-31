# Use a driver

Prepare a fixed statement for each query shape and reuse it. Because document paths have no fixed column type, write a CQL cast before a bind marker: `(text) ?`, `(double) ?`, `(int) ?`, `(boolean) ?`, `(timestamp) ?`, `(uuid) ?` or `IN (list<text>) ?`. Omitting the cast fails at prepare time.

Operators whose operand type is fixed (`:`, `LIKE`, `REGEX`, `FUZZY`, `TOKEN_LIKE`, `TOKEN_REGEX`, `TOKEN_FUZZY`, `BM25 OF`, `ANN OF`, `collection_count`, `expr`) accept a bare `?`. Null, unset, `NaN` and infinite bind values are refused; write `= null` or `IS NULL` in CQL and check `math.isfinite` before binding floats. Note that `:` parses double quotes and `~N` slop even inside a bound string, so use `BM25 OF ?` or OpenSearch `match` in [`expr(index, ?)`](08-expr.md#keep-input-safe) for untrusted search boxes. Never concatenate user input into CQL.

Run these [examples](examples/README.md) after loading the catalog. They read five walking guides in batches of two using `CASSANDRA_CONTACT_POINTS` and `CASSANDRA_LOCAL_DC`. Reuse sessions across requests.

## Python

[search.py](examples/search.py) uses [connect.py](examples/connect.py) (protocol v5, `LOCAL_QUORUM`, `TCP_NODELAY` enabled so requests over 4 KiB avoid Nagle delays). Set `LOCAL_ONE` on [vector searches](06-vectors.md#search-with-ann-of) so Cassandra does not downgrade them with a warning.

<!-- example search.py -->

```python
import random
import time

from connect import cluster
from cassandra import ReadFailure
from cassandra.cluster import NoHostAvailable
from cassandra.protocol import OverloadedErrorMessage


def busy(error):
    if isinstance(error, NoHostAvailable):
        return bool(error.errors) and all(busy(e) for e in error.errors.values())
    if isinstance(error, ReadFailure):
        return set((error.error_code_map or {}).values()) == {506}
    return isinstance(error, OverloadedErrorMessage)


def read(session, statement, state=None):
    for attempt in range(3):
        try:
            return session.execute(statement, paging_state=state)
        except (ReadFailure, NoHostAvailable, OverloadedErrorMessage) as error:
            if attempt == 2 or not busy(error):
                raise
            time.sleep(random.uniform(0.05, 0.1) * 2**attempt)


def books(session, prepared, tag):
    if not isinstance(tag, str):
        raise TypeError('Expected a tag string')
    bound = prepared.bind((tag,))
    bound.fetch_size = 2
    state = None
    while True:
        page = read(session, bound, state)
        yield [row.id for row in page.current_rows]
        state = page.paging_state
        if not state:
            break


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        prepared = session.prepare(
            'SELECT id FROM guide.books WHERE doc.tags = (text) ? '
            'ORDER BY doc.price LIMIT 5')
        for ids in books(session, prepared, 'walk'):
            print(ids)
```

```text
[1, 2]
[4, 26]
[11]
```

<!-- end -->

## Handle overload

**Busy node.** Concurrent ranked text searches default to the node’s CPU count. A search waits up to 250 ms if another replica can take over, or longer when every replica is needed (such as a node down at `LOCAL_QUORUM`). Retry coordinator overload or a read failure reporting only reason 506 (`INDEX_TOO_MANY_SEARCHES`). Python retries each page up to twice with randomized exponential delays.

**Expensive query.** Reason 505 becomes `InvalidRequestException` beginning `The search on index <name> is too expensive.` Narrow the filter or lengthen the prefix before retrying.

[ReadRetry.java](examples/ReadRetry.java) and [retry.js](examples/retry.js) retry the whole bounded read before printing; for larger results, retry one page at a time.

## Java

[Books.java](examples/Books.java) uses JDK 17+ and Apache Cassandra Java driver 4.19.4 (no JSON library needed for fixed CQL queries). Keep the statement returned by `setPageSize`; `all()` fetches all five rows. [run-java.sh](examples/run-java.sh) resolves [dependencies](examples/pom.xml) with Maven.

<!-- example Books.java -->

```java
PreparedStatement query = session.prepare(
    "SELECT id FROM guide.books WHERE doc.tags = (text) ? ORDER BY doc.price LIMIT 5");
String tag = args.length == 0 ? "walk" : args[0];
BoundStatement statement = query.bind(tag).setPageSize(2)
                               .setConsistencyLevel(ConsistencyLevel.LOCAL_QUORUM);
for (Row row : ReadRetry.run(() -> session.execute(statement).all()))
    System.out.println(row.getInt("id"));
```

```text
1
2
4
26
11
```

<!-- end -->

## Node.js

Run `npm ci` in the examples directory, then `node books.js`. The [async iterator](examples/books.js) continues beyond the first page.

<!-- example books.js -->

```javascript
const query = 'SELECT id FROM guide.books WHERE doc.tags = (text) ? ORDER BY doc.price LIMIT 5';
const options = { prepare: true, fetchSize: 2, consistency: types.consistencies.localQuorum };
const ids = await retryRead(async () => {
  const rows = await client.execute(query, [tag], options);
  const pageIds = [];
  for await (const row of rows) pageIds.push(row.id);
  return pageIds;
});
for (const id of ids) console.log(id);
```

```text
1
2
4
26
11
```

<!-- end -->
