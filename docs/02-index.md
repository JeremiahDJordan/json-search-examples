# Create the index

Store a JSON object in a regular `text` column. The index reads every ordinary path. Adding a field needs no schema change.

![Separate book partitions support catalog searches. A shelf partition contains several book rows for one tenant.](layouts.svg)

## One partition per book

Start here for a shared catalog. Searches can span the table. This layout needs no setting for named partitions.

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

Use comma-separated paths such as `edition.year`. Spaces around entries are trimmed. Omit empty lists. Empty or repeated paths, wildcard segments, digit-only segments, leading `$` and paths rooted at `_id` are refused.

| Option and example | Default | What you pay for |
|---|---|---|
| `text_paths` · `title,summary` | None | For `$match` and ranked search, index words from strings and direct string array elements only. Adds analysis, memory and disk use. |
| `index_analyzer` · `english` | `standard` | Split strings into words on write. English also removes common words and reduces words to stems. Requires text paths. |
| `query_analyzer` · `english` | The index analyzer | Analyze input at read time. Set the index analyzer explicitly first. Different rules can lose matches. |
| `typing_paths` · `title` | None | For `prefix: true`, keep lowercase words without stemming on a subset of text paths. Adds a second field per path unless the index analyzer is already `standard`. |
| `pattern_paths` · `title` | None | For leading wildcards in `$like`, index overlapping triples of characters on each write. Skip for literal prefixes, word searches and fuzzy matching. |
| `vector_column` · `embedding` | The only regular float vector | Choose a column for `$vector` if several exist. CQL `ANN OF` names the column directly. Both need a separate vector SAI. |
| `compression` · see below | Off | Compress eligible index keys on disk at a CPU cost. Uses table compression options as a JSON string. Default chunks are 4 KiB when enabled, maximum 32 KiB. Encryption here is refused. |

Cassandra counts JSON indexes and storage-attached indexes together, both per table (`sai_indexes_per_table`) and across all keyspaces (`sai_indexes_total`). Each has a `_warn_threshold` and a `_fail_threshold`. The `books` table counts twice, once for `by_book` and once for `by_embedding`. Allow for a third index during a replacement.

There is no `ALTER INDEX`. To keep searches running, build a second index on the same column with a different name and options. [Wait for the build](09-reference.md#permissions-and-index-builds) on every node, switch the index name in application queries, then drop the old index. Both consume space and receive writes until then. `IF NOT EXISTS` leaves existing options unchanged.

## One partition per tenant

An operator must set `-Dcassandra.index.json.named_partitions=true` on **every node**. It is off by default. Without it, creation fails with “A JSON index needs a table without clustering columns”.

Use [tenant.cql](examples/tenant.cql) when every search can name its partitions. Each clustering key identifies a book. For large tenants, add a bucket to the partition key to bound partition size.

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

Use `=` or `IN` on every partition key component in CQL. Take the authorized tenant from the application session. Keep that restriction separate from the user’s search text.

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

Search whole partitions. Omit clustering restrictions, `token()`, `_id`, `DISTINCT`, `GROUP BY` and `PER PARTITION LIMIT`.

## Cluster requirements

Use Murmur3Partitioner and no static columns. Upgrade every node and set `storage_compatibility_mode` to `UPGRADING` or `NONE` in cassandra.yaml. Keep the tenant flag enabled after restarts or that node will refuse searches on tables with clustering columns.
