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

Use comma-separated paths such as `edition.year`. Spaces around entries are trimmed. Omit empty lists, except `'phrase_paths': ''` to keep no word positions. Empty or repeated paths, digit-only segments, leading `$` and paths rooted at `_id` are refused. A wildcard (`*`) is allowed only as the final segment after a dot in `text_paths` (and in `typing_paths`, `phrase_paths` or per-path analyzer options for the same path) and as a source in `sources.<path>`, never in `pattern_paths` or as a collecting path itself.

| Option and example | Default | What you pay for |
|---|---|---|
| `text_paths` · `title,summary` | None | For `$match`, `$phrase` and ranked search, index words from strings and direct string array elements only. A path ending in `.*`, such as `attributes.*`, indexes the words of every direct member of that object in one field. Paths in `text_paths` can also be sorted and compared as whole values. Adds analysis, memory and disk use. |
| `sources.<path>` · `sources.all`: `title,body,tags,attributes.*` | None | Collect values from several paths into one analyzed field listed in `text_paths`, using that path’s analyzer (or a second analyzer on one source). Indexes strings, numbers as written, booleans, dates, UUIDs, object ids and one-level arrays of them, plus `.*` object wildcards. Cannot end in `.*`, be a source itself or appear in `typing_paths`. Duplicates the words in the index and counts them again toward document size limits. |
| `index_analyzer` · `english` | `standard` | Default analyzer that splits strings into words on write for all text paths. English also removes common words and reduces words to stems. Add a dot and a path, such as `index_analyzer.tags`, to set one path’s own analyzer. Requires text paths. |
| `query_analyzer` · `english` | The index analyzer | Default analyzer for read-time input. Add a dot and a path, such as `query_analyzer.tags`, for one path. A path with its own `index_analyzer` ignores the default `query_analyzer` unless it also has its own. Requires `index_analyzer` (or that path’s `index_analyzer`). Different rules can lose matches. |
| `typing_paths` · `title` | None | For `prefix: true`, keep lowercase words without stemming on a subset of text paths (excluding paths with `sources.<path>`). Adds a second field per path unless that path’s index analyzer is already `standard`. |
| `phrase_paths` · `title` | All `text_paths` except collecting paths | Keep word positions so `$phrase` (also under `$not` and `$nor`) and `count(*)` need not read documents. With this option, only the named paths keep positions, so name a collecting path together with any others if needed; use `''` for none. Leave out long texts in which nobody searches for phrases. Keeping positions makes the index files about a third larger, and each new document takes somewhat more processor time. |
| `pattern_paths` · `title` | None | For leading wildcards in `$like` and `$regexp`, index overlapping triples of characters on each write. Skip for literal prefixes, word searches and fuzzy matching. |
| `vector_column` · `embedding` | The only regular float vector | Choose a column for `$vector` if several exist. CQL `ANN OF` names the column directly. Both need a separate vector SAI. |
| `compression` · see below | Off | Compress eligible index keys on disk at a CPU cost. Uses table compression options as a JSON string. Default chunks are 4 KiB when enabled, maximum 32 KiB. Encryption here is refused. |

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
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"tags":{"$match":"trail-10"}}}');
```

```text
id
1
```

<!-- end -->

When products or documents carry different member names inside an object, put a trailing wildcard such as `attributes.*` in `text_paths` instead of listing each member. It covers every direct string and string-array member of that object in one analyzed field, keeping within the 64-field limit. You can also list `attributes.*` in `typing_paths`, `phrase_paths`, `index_analyzer.attributes.*` and `query_analyzer.attributes.*`, but not in `pattern_paths`. A member listed by itself beside `attributes.*` gets its own field and analyzer instead of sharing the wildcard field. See [searching object members](05-text.md#search-object-members).

To search several fields together as one text, list a collecting path in `text_paths` and name its sources with `sources.<path>`, such as `'text_paths': 'title,all'` and `'sources.all': 'title,body,tags,attributes.*'`. The source paths do not need to appear in `text_paths` themselves, and a collecting path with one source gives that text a second analyzer. Collecting paths duplicate their sources’ words in the index and cannot end in `.*`, be sources themselves or appear in `typing_paths`. See [collecting several paths](05-text.md#collect-several-paths).

Cassandra counts JSON indexes and storage-attached indexes together, both per table (`sai_indexes_per_table`) and across all keyspaces (`sai_indexes_total`). Each has a `_warn_threshold` and a `_fail_threshold`. The `books` table counts twice, once for `by_book` and once for `by_embedding`. Allow for a third index during a replacement.

There is no `ALTER INDEX`. To keep searches running, build a second index on the same column with a different name and options. [Wait for the build](09-reference.md#permissions-and-index-builds) on every node, switch the index name in application queries, then drop the old index. Both consume space and receive writes until then. `IF NOT EXISTS` leaves existing options unchanged.

## One partition per tenant

Tables with clustering columns need no node setting. Each row stores its own JSON document in the indexed column. Use [tenant.cql](examples/tenant.cql) to group a tenant’s books in one partition, with each clustering key identifying a book. For large tenants, add a bucket to the partition key to bound partition size.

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

A query on a table with clustering columns can search the whole table, a range of tokens (`token(...)`), or partitions named with `=` or `IN` on every partition key component. Name the partition whenever you know it, because Cassandra then asks only the replicas of these partitions. Take the authorized tenant from the application session and keep that restriction separate from the user’s search text.

<!-- example tenant -->

```cql
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND expr(by_shelf, '{"sort":{"published":-1}}') LIMIT 3;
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
SELECT tenant,id FROM guide.shelf WHERE tenant IN ('north','south')
AND expr(by_shelf, '{"filter":{"tags":"walk"},"sort":{"price":1}}') LIMIT 3;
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
SELECT tenant,id FROM guide.shelf
WHERE expr(by_shelf, '{"sort":{"published":-1}}') LIMIT 3;
```

```text
tenant | id
south | 36
north | 35
south | 34
```

<!-- end -->

Leave out restrictions on clustering columns, `_id`, `DISTINCT`, `GROUP BY` and `PER PARTITION LIMIT`.

## Cluster requirements

Use Murmur3Partitioner. A table with clustering columns may have static columns: a query can select them but not filter on them, and a partition with only a static row has no document. Upgrade every node and set `storage_compatibility_mode` to `UPGRADING` or `NONE` in cassandra.yaml.
