# Search JSON documents

> This guide covers JSON search in a Cassandra 5.0 development preview. Names and options may change before release.

A bookshop stores one catalog entry per row. To find a walking guide by its ID, read that row by primary key. To find every book tagged *river* under $20, search the fields inside each entry. The JSON index lets you express both conditions in a single CQL read.

![The title supplies words, the price supplies a number and each tag can match a filter.](fields.svg)

## Choose a read

| You know | Use |
|---|---|
| The primary key, or a partition and clustering range | An ordinary CQL lookup. Avoid maintaining a search index for this read. |
| A few stable, typed CQL columns to filter | A Storage-Attached Index (SAI) on those columns. CQL checks their types. |
| Fields that vary by document, or words to rank alongside filters | A JSON index on a text column. Each write parses and indexes the document. Edits replace the whole text value. |

## Five-minute start

Use cqlsh on a build with the JSON index and a fresh `guide` keyspace. This script assumes one node in `datacenter1`. In production use NetworkTopologyStrategy with your data center names and normally three replicas each. For the [example apps and their three-node cluster](../README.md#quick-start), use `dc1` and 3 from the start.

Run [start.cql](examples/start.cql). The embedding column and its index prepare for [similarity search](06-vectors.md). The first read uses only `by_book`.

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
WHERE expr(by_book, '{"filter":{"tags":"river","price":{"$lt":20}}}');
```

```text
id
1
```

<!-- end -->

**River Trails** is the only match. Book 3 has the tag but costs $24. The second argument of `expr` is a text value. Its JSON contains the conditions. The result is an ordinary CQL row. Output blocks show column names followed by values, without the cqlsh borders.

## Load the catalog

Run [load.py](examples/load.py) to write all 36 books and copy them to two tenant shelves. It includes the setup and replaces the demo rows on reruns. The [tenant setting](02-index.md#one-partition-per-tenant) is required only for the shelves.

Use Python with cassandra-driver 3.30.1. Set `CASSANDRA_CONTACT_POINTS` (comma-separated host:port pairs, default `127.0.0.1:9042`), `CASSANDRA_LOCAL_DC` (default `datacenter1`) and `REPLICATION_FACTOR` (default 1) before first creation. Existing replication settings stay unchanged.

```sh
python load.py
```

Count all live documents to check the load.

<!-- example all -->

```cql
SELECT count(*) FROM guide.books WHERE expr(by_book, '{}');
```

```text
count
36
```

<!-- end -->
