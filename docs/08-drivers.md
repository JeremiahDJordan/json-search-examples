# Use a driver

Prepare a fixed statement for each query shape and reuse it. Bind the entire serialized expression as **one text value**. For [nearest neighbors](06-vectors.md#bind-the-vector-in-cql), bind the embedding separately as a vector. Keep index names, operators and paths under application control. Validate the type of each user value. A JSON serializer alone cannot stop an input object from becoming an operator. Never concatenate input into CQL or JSON.

Run these [examples](examples/README.md) after loading the catalog. They read five walking guides in batches of two. The Java and Node.js excerpts show the query inside each program. All use `CASSANDRA_CONTACT_POINTS` and `CASSANDRA_LOCAL_DC`. Reuse sessions across requests.

## Python

[search.py](examples/search.py) uses [connect.py](examples/connect.py). It processes the current page once and passes its state to the next execution. The connection uses protocol v5 and LOCAL_QUORUM. Set `LOCAL_ONE` on [vector search](06-vectors.md#combine-words-and-meaning) statements so Cassandra does not downgrade them with a warning. Pass `sockopts=[(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)]` to `Cluster` so requests larger than the driver's 4 KiB write buffer do not wait on Nagle's algorithm and delayed ACKs. The Java and Node.js drivers enable `TCP_NODELAY` by default.

<!-- example search.py -->

```python
import json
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
    expr = {'filter': {'tags': tag}, 'sort': {'price': 1}}
    bound = prepared.bind((json.dumps(expr, allow_nan=False),))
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
            'SELECT id FROM guide.books WHERE expr(by_book, ?) LIMIT 5')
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

**Busy node.** The default cap on concurrent ranked text searches is the node’s CPU count. A search waits up to 250 ms for capacity if another replica can take over, and the coordinator can try that one once. If every replica is needed, as with a node down at LOCAL_QUORUM, the search can wait longer, until half of the read timeout is left. Retry a coordinator overload or a read failure reporting only reason 506 (`INDEX_TOO_MANY_SEARCHES`). Older protocols may omit reasons. Python retries the same page twice at most, with randomized, increasing delays.

**Expensive query.** The coordinator turns reason 505 into an invalid request (`InvalidRequestException`) beginning `The search on index <name> is too expensive.` The page exceeded a work or memory limit or used much of its time. Narrow the filter or lengthen the prefix before retrying.

[ReadRetry.java](examples/ReadRetry.java) and [retry.js](examples/retry.js) retry the whole bounded read before printing. For larger results, retry one page at a time. Cap concurrency and account for driver retries.

## Java

[Books.java](examples/Books.java) uses JDK 17+, Apache Cassandra Java driver 4.19.4 and Jackson. Keep the new statement returned by `setPageSize`. The call to `all()` fetches all five rows. [run-java.sh](examples/run-java.sh) resolves [dependencies](examples/pom.xml) with Maven.

<!-- example Books.java -->

```java
PreparedStatement query = session.prepare(
    "SELECT id FROM guide.books WHERE expr(by_book, ?) LIMIT 5");
String tag = args.length == 0 ? "walk" : args[0];
String expression = new ObjectMapper().writeValueAsString(
    Map.of("filter", Map.of("tags", tag), "sort", Map.of("price", 1)));
BoundStatement statement = query.bind(expression).setPageSize(2)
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
const query = 'SELECT id FROM guide.books WHERE expr(by_book, ?) LIMIT 5';
const expression = JSON.stringify({ filter: { tags: tag }, sort: { price: 1 } });
const options = { prepare: true, fetchSize: 2, consistency: types.consistencies.localQuorum };
const ids = await retryRead(async () => {
  const rows = await client.execute(query, [expression], options);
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
