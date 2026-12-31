# Search JSON documents

> This guide covers JSON search in a Cassandra 5.0 development preview. Names and options may change before release.

A bookshop stores one catalog entry per row. To find a walking guide by its ID, read that row by primary key. To find every book tagged *river* under $20, search the fields inside each entry. The JSON index lets you express both conditions in a single CQL read.

![The title supplies words, the price supplies a number and each tag can match a filter.](fields.svg)

## Choose a read

| You know | Use |
|---|---|
| The primary key, or a partition and clustering range | An ordinary CQL lookup. Avoid maintaining a search index for this read. |
| A few stable, typed CQL columns to filter | A Storage-Attached Index (SAI), Cassandra’s built-in secondary index for typed columns. |
| Fields that vary by document, or words to rank alongside filters | A JSON index on a text column. Each write parses and indexes the document. Edits replace the whole text value. |

## Five-minute start

Use `cqlsh` on a build with the JSON index and a fresh `guide` keyspace. Operators such as `~1` and `^3` need the `cqlsh` shipped with the server (or `./examples cql`); `cqlsh` installed from pip rejects them before sending.

On a multi-node cluster, `cqlsh` reads and writes at `ONE` by default, so a search right after inserts can ask a replica that does not have them yet. Run `CONSISTENCY LOCAL_QUORUM;` first. This script assumes one node in `datacenter1`; on the [three-node example cluster](../README.md#quick-start), set `dc1` and 3 before running it (`CREATE KEYSPACE IF NOT EXISTS` keeps earlier replication settings once created):

```sh
{ echo 'CONSISTENCY LOCAL_QUORUM;'; sed "s/'datacenter1':1/'dc1':3/" docs/examples/start.cql; } | ./examples cql
```

Run [start.cql](examples/start.cql). The embedding column prepares for [similarity search](06-vectors.md).

<!-- example start.cql -->

```cql
CREATE KEYSPACE IF NOT EXISTS guide
WITH replication = {'class':'NetworkTopologyStrategy','datacenter1':1};

CREATE TABLE IF NOT EXISTS guide.books (
    id int PRIMARY KEY, doc text, embedding vector<float, 3>
);

CREATE CUSTOM INDEX IF NOT EXISTS by_book ON guide.books (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,summary',
    'typing_paths':'title',
    'index_analyzer':'english',
    'query_analyzer':'english',
    'pattern_paths':'title',
    'vector_column':'embedding'
};

CREATE CUSTOM INDEX IF NOT EXISTS by_embedding ON guide.books (embedding)
USING 'StorageAttachedIndex'
WITH OPTIONS = {'similarity_function':'cosine'};

INSERT INTO guide.books (id,doc,embedding) VALUES
(1,'{"title":"River Trails","summary":"Walk beside water","price":12,"tags":["walk","river"],"sale":null}',[1,0,0]);

INSERT INTO guide.books (id,doc,embedding) VALUES
(2,'{"title":"Night Trails","summary":"Walk under stars","price":18,"tags":["walk","night"],"sale":15}',[0.8,0.5,0]);

INSERT INTO guide.books (id,doc,embedding) VALUES
(3,'{"title":"River Birds","summary":"Watch nesting birds","price":24,"tags":["birds","river"]}',[0.3,0,1]);

SELECT id FROM guide.books
WHERE doc.tags = 'river' AND doc.price < 20;
```

```text
id
1
```

<!-- end -->

**River Trails** is the only match; book 3 costs $24. Output blocks show column names followed by values, without cqlsh borders. Document paths work in `WHERE` and `ORDER BY`, not in the `SELECT` list: `SELECT doc.title` is refused, so select `doc` and read the field in your application.

You don’t need `expr` to begin with. Plain CQL conditions like these cover fixed searches. When a program builds filters or sorts at run time, see [dynamic searches with `expr`](08-expr.md).

## Load the catalog

Run [load.py](examples/load.py) with Python and cassandra-driver 3.30.1 to load all 36 books, two tenant shelves and the other demo tables. On a standalone node, run:

```sh
python load.py
```

Set `CASSANDRA_CONTACT_POINTS` (default `127.0.0.1:9042`), `CASSANDRA_LOCAL_DC` (default `datacenter1`) and `REPLICATION_FACTOR` (default 1) before first creation. On the three-node example cluster, run `load.py` on the container network (with Podman):

```sh
CASSANDRA_CONTACT_POINTS=10.203.41.11:9042,10.203.41.12:9042,10.203.41.13:9042 \
CASSANDRA_LOCAL_DC=dc1 REPLICATION_FACTOR=3 \
podman unshare --rootless-netns python docs/examples/load.py
```

Count the loaded rows to check the load.

<!-- example all -->

```cql
SELECT count(*) FROM guide.books;
```

```text
count
36
```

<!-- end -->
