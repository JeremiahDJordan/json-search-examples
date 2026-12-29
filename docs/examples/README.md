# Book catalog examples

Use a disposable keyspace called `guide`. The loader replaces 36 demo books. The quickstart in `start.cql` works with default node settings on a build with the JSON index.

For tenant shelves an operator must set `-Dcassandra.index.json.named_partitions=true` on every node. It is off by default. Otherwise creation fails with “A JSON index needs a table without clustering columns”.

All three clients read `CASSANDRA_CONTACT_POINTS` (comma-separated host:port pairs, default `127.0.0.1:9042`) and `CASSANDRA_LOCAL_DC` (default `datacenter1`). For the three-node example cluster, run inside the cluster network and export these settings before loading. The default replication factor for one node is 1.

```sh
export CASSANDRA_CONTACT_POINTS=10.203.41.11:9042,10.203.41.12:9042,10.203.41.13:9042
export CASSANDRA_LOCAL_DC=dc1 REPLICATION_FACTOR=3
```

Run in the extracted examples directory. The prerequisite check lists missing dependencies with installation commands. Use Python 3.11+, Node.js 18+ and JDK 17+. Maven resolves Java dependencies unless you provide the full classpath in `DRIVER_CLASSPATH`.

```sh
python3 prereqs.py python node java
python3 load.py
python3 search.py
python3 fusion.py
python3 facets.py
node books.js
./run-java.sh
```

Prepare the statements in `ann.cql` with a driver. The first uses positional markers and the second uses named markers. See `fusion.py` for a Python example.

Run individual examples from `queries.cql`. It includes intentional errors. Wait three seconds between `changes.cql` and `expired.cql` for the TTL.
