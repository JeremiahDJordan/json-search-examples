# Create the index

Store a JSON object in a regular `text` column. The index reads every ordinary path. Adding a field needs no schema change.

![Separate book partitions support catalog searches. A shelf partition contains several book rows for one tenant.](layouts.svg)

## One partition per book

Start here for a shared catalog. Searches can span the table.

<!-- example start.cql#1 -->

```cql
CREATE TABLE IF NOT EXISTS guide.books (
    id int PRIMARY KEY, doc text, embedding vector<float, 3>
);
```

<!-- end -->

<!-- example start.cql#2 -->

```cql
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
```

<!-- end -->

You can filter and sort on any ordinary document path without an options clause. For vector searches also create the [vector index](06-vectors.md).

## Choose options

Option lists take comma-separated paths such as `edition.year`, with surrounding spaces trimmed. Omit any option you do not need, except `'phrase_paths': ''` to turn off word positions.

- Empty paths, repeated paths, digit-only segments, names starting with `$` and paths starting at `_id` are refused.
- A trailing wildcard (`.*`) is allowed in `text_paths`, `typing_paths`, `phrase_paths`, per-path analyzer options (an analyzer splits text into searchable words) and `sources.<path>`.
- Wildcards are refused in `pattern_paths` and as the name of a collecting path.

| Option and example | Default | What you pay for |
|---|---|---|
| `text_paths` · `title,summary` | None | For `:`, phrases, word patterns and relevance-ranked searches (`BM25 OF`, which scores matches by word frequency and rarity), split strings into searchable words. Also indexes strings inside string arrays and arrays of objects. A path ending in `.*`, such as `attributes.*`, indexes every direct member of that object in one field. Paths in `text_paths` can also be sorted and compared as whole values. Adds analysis, memory and disk use. |
| `sources.<path>` · `sources.all`: `title,body,tags,attributes.*` | None | Collect values from several paths into one analyzed field listed in `text_paths`, using that path’s analyzer. Indexes strings, numbers as written, booleans, dates, UUIDs, object ids and one-level arrays of them. Duplicates the words in the index and counts them again toward document limits. |
| `index_analyzer` · `english` | `standard` | Default analyzer that splits text into words on write for all `text_paths`. `english` also removes common stop words (which also strips leading or trailing stop words from phrases) and reduces words to stems (shared roots such as *trail* for *trails*). Add a dot and a path (`index_analyzer.tags`) to set one path’s analyzer. Requires `text_paths`. |
| `query_analyzer` · `english` | The index analyzer | Default analyzer for read-time input; override per path with `query_analyzer.<path>`. When a path sets its own `index_analyzer.<path>`, that analyzer is also used at query time unless you also set `query_analyzer.<path>`. Different rules can lose matches. |
| `typing_paths` · `title` | None | For prefix ranking (`bm25_options` `'prefix': 'true'`), keep lowercase unstemmed words on a subset of `text_paths`. Adds a second field per path unless its index analyzer is already `standard`. |
| `phrase_paths` · `title` | All `text_paths` except collecting paths | Keep word positions so phrase searches and `count(*)` on phrases need not read documents. When set, only the named paths keep positions; use `''` for none. Leave out long texts that never need phrase search, as positions add write CPU and disk use. |
| `pattern_paths` · `title` | None | For leading wildcards in `LIKE` and `REGEX`, index overlapping character triples on each write. Skip for literal prefixes, word searches and fuzzy matching. |
| `vector_column` · `embedding` | The only regular float vector | Choose which vector column `expr` searches when a table has several. CQL `ANN OF` names the column directly. Both need a separate vector SAI. |
| `compression` · see below | Off | Compress eligible index keys on disk at a CPU cost using table compression options as JSON. Default chunks are 4 KiB when enabled; encryption is refused. |

Give a single path its own analyzer when codes or tags must not be stemmed or split at a dash beside ordinary text. In [analyzers.cql](examples/analyzers.cql), `title` uses `english` while `tags` uses `whitespace`.

<!-- example analyzers.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.items (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_item ON guide.items (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,tags',
    'index_analyzer':'english',
    'index_analyzer.tags':'whitespace'
};

INSERT INTO guide.items (id,doc) VALUES
(1,'{"title":"Running Shoes","tags":["trail-10","gore-tex"],"sizes":[39,42]}');

INSERT INTO guide.items (id,doc) VALUES
(2,'{"title":"Trail Socks","tags":["trail-20","merino"],"sizes":[36,44]}');

INSERT INTO guide.items (id,doc) VALUES
(3,'{"title":"Waterproof Jacket","tags":["gore-tex","rain-shell"],"sizes":[42,44]}');

INSERT INTO guide.items (id,doc) VALUES
(4,'{"title":"Camp Mug"}');
```

<!-- end -->

Searching `tags` for `trail-10` keeps the dash intact and skips item 2’s `trail-20`.

<!-- example pathanalyzer -->

```cql
SELECT id FROM guide.items WHERE doc.tags : 'trail-10';
```

```text
id
1
```

<!-- end -->

See [searching object members](05-text.md#search-object-members) for `attributes.*` and [collecting several paths](05-text.md#collect-several-paths) for `sources.<path>`.

## Which index is used

CQL picks the JSON index on the column automatically. When a column has several JSON indexes, value filters pick an active index and prefer one whose `pattern_paths` covers a pattern. A word search fails with the index names if more than one index analyzes the queried paths; pick one with `WITH included_indexes` (or skip one with `excluded_indexes`):

<!-- example includedidx -->

```cql
SELECT id FROM guide.books WHERE doc.title : 'river'
ORDER BY doc.price WITH included_indexes = {by_book};
```

```text
id
1
3
```

<!-- end -->

There is no `ALTER INDEX`. Build a second index on the same column with new options, [wait for the build](12-reference.md#for-operators) on every node, verify with `included_indexes`, and drop the old index. `IF NOT EXISTS` leaves existing options unchanged.

## One partition per tenant

Each row in a table with clustering columns stores its own JSON document. Use [tenant.cql](examples/tenant.cql) to group a tenant’s books in one partition, with each clustering key identifying a book. For large tenants, add a bucket to the partition key.

<!-- example tenant.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.shelf (
    tenant text, id int, doc text, PRIMARY KEY (tenant, id)
);

CREATE CUSTOM INDEX IF NOT EXISTS by_shelf ON guide.shelf (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'compression':'{"class":"LZ4Compressor","chunk_length_in_kb":4}',
    'text_paths':'title'
};
```

<!-- end -->

A query on a clustered table can search the whole table, a token range (`token(...)`), or partitions named with `=` or `IN` on every partition key column. Name the partition whenever you know it, and keep the authorized tenant separate from user search text.

<!-- example tenant -->

```cql
SELECT id FROM guide.shelf WHERE tenant = 'north'
ORDER BY doc.published DESC LIMIT 3;
```

```text
id
35
33
31
```

<!-- end -->

Across named partitions, one sort and one limit apply to the merged rows.

<!-- example bothwalk -->

```cql
SELECT tenant, id FROM guide.shelf WHERE tenant IN ('north', 'south')
AND doc.tags = 'walk' ORDER BY doc.price LIMIT 3;
```

```text
tenant | id
north | 1
south | 2
south | 4
```

<!-- end -->

Omit the partition key to search across every partition in the table.

<!-- example allshelves -->

```cql
SELECT tenant, id FROM guide.shelf
ORDER BY doc.published DESC LIMIT 3;
```

```text
tenant | id
south | 36
north | 35
south | 34
```

<!-- end -->

Restrictions on clustering columns, `DISTINCT`, `GROUP BY` and `PER PARTITION LIMIT` are refused.

## Cluster requirements

Use Murmur3Partitioner. A table with clustering columns may have static columns: a query can select them but not filter on them, and a partition with only a static row has no document. Upgrade every node and set `storage_compatibility_mode` to `UPGRADING` or `NONE` in cassandra.yaml.
