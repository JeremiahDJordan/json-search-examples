# Reference

Use CQL paths directly for fixed searches, or combine CQL conditions with at most one top-level [`expr(index, ?)`](08-expr.md) (`AND` only). A query may name partitions with `=` or `IN`, read a token range or scan the whole table. Sorted queries reject `GROUP BY`.

## CQL paths and operators

| Area | Forms |
|---|---|
| Paths | `col.name` (case preserved, keywords unquoted), `col."a.b"` / `col['a.b']` (required for dots, spaces, hyphens, special chars, leading `_` or leading digit), `col.arr[0]`. Refuses `col._id`, leading `$`, leading-zero or negative indexes, `[*]`, and paths in `SELECT`. |
| Comparisons | `=`, `!=`, `<`, `<=`, `>`, `>=`, `BETWEEN`, `IN`, `NOT IN`. Bind markers need a CQL cast (`(text) ?`, `IN (list<text>) ?`). |
| Null and missing | `IS NULL` (missing or `null`), `IS NOT NULL`, `= null` (explicit `null` only), `IS MISSING`, `IS NOT MISSING`. |
| Logic | `AND`, `OR`, `NOT (...)` (parentheses required; always full complement including missing and `null`). `OR` and `NOT` cannot mix paths with table columns or keys. |
| Arrays | `=` (scalar or element), `CONTAINS`, `NOT CONTAINS`, `CONTAINS <` / `<=` / `>` / `>=`, `collection_count(p)` (`=`, `!=`, `<`, `<=`, `>`, `>=`), whole-array `=`, whole-object `=` (member order matters). |
| Words and phrases | `p : 'words'`, `(a, b) : 'words'`, `p : '"phrase"~N'` (slop `0`–`100`), `TOKEN_LIKE` (with optional `ESCAPE`), `TOKEN_REGEX` / `TOKEN_RLIKE`, `TOKEN_FUZZY 'word'~1` (`0`–`2`). |
| Whole-string patterns | `LIKE` / `NOT LIKE` (with optional `ESCAPE`), `REGEX` / `RLIKE`, `FUZZY 'text'~1` (`0`–`2`). |
| Extended JSON | `{"$date": 1746057600000}` (whole Unix ms since 1970, no ISO strings), `{"$uuid": "550e8400-e29b-41d4-a716-446655440000"}`, `{"$objectId": "507f1f77bcf86cd799439011"}`. |
| Geo | `GEO_DISTANCE(p, point) <` / `<= meters`, `GEO_WITHIN(p, polygon)`, `GEO_WITHIN_BOX(p, sw, ne)` (longitude first, meters; also under `NOT`). |
| Ordering | `ORDER BY` up to 8 paths or key columns (`ASC`/`DESC`, `NULLS FIRST`/`LAST`) with optional `LIMIT` and `OFFSET`; or `ORDER BY ... BM25 OF ? LIMIT 1..1000 [WITH bm25_options = {...}]`; or `ORDER BY vec ANN OF ? LIMIT 1..1000 [WITH ann_options = {...}]`. Select `score()` with `BM25 OF` or `ANN OF`. |

See [dynamic `expr`](08-expr.md), [OpenSearch](09-opensearch.md) and [Data API](10-data-api.md) for JSON queries.

## Vector order in CQL

<!-- example ann.cql#1 -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, :expression)
ORDER BY embedding ANN OF :embedding LIMIT :rows_wanted
WITH ann_options = {'rerank_k': :k};
```

<!-- end -->

Bind a filter expression or `'{}'` to `:expression` (or use CQL `WHERE` conditions instead of `expr`), a vector to `:embedding`, `1`–`1,000` to `:rows_wanted`, and `rerank_k` (`>= LIMIT` up to `sai_ann_rerank_k_max_value`, default 4,000; `0` or less turns reranking off) or `use_pruning` (boolean). Vector searches return one page at `ONE` or `LOCAL_ONE` with equal-score ties in any order.

## Analyzers

`index_analyzer` and `query_analyzer` apply to all `text_paths`; override one path with `index_analyzer.<path>` or `query_analyzer.<path>`. When a path sets its own `index_analyzer.<path>`, that analyzer is also used at query time unless you also set `query_analyzer.<path>`. Wildcard paths (`attributes.*`) and collecting paths (`sources.<path>`) use their own analyzers. Multi-path queries analyze with each path’s query analyzer; a stop word dropped by one analyzer is not required unless every word is dropped.

| Analyzer | What it does |
|---|---|
| `standard` | Splits on Unicode word boundaries and lowercases; keeps stop words and does not stem. |
| `simple` | Splits on non-letters (dropping digits and punctuation) and lowercases. |
| `whitespace` | Splits on whitespace only; preserves case, digits and punctuation. |
| `stop` | Like `simple`, plus removes common English stop words. |
| `lowercase` | Keeps the entire string as one lowercased token. |
| `keyword` | Keeps the entire string as one token, preserving case. |
| `english` | Standard split, lowercases, strips `'s`, removes English stop words and stems English words. |
| `french` | Standard split, lowercases, elides contractions, removes French stop words and stems French words. |
| `german` | Standard split, lowercases, removes German stop words and stems German words. |
| `cjk` | Lowercases Latin words and indexes overlapping character pairs (bigrams) for CJK scripts. |

Custom analyzers accept a JSON object with `tokenizer`, `filters` and optional `charFilters`:

```json
{"tokenizer": {"name": "standard"}, "filters": [{"name": "lowercase"}, {"name": "asciifolding"}]}
```

## Limits and defaults

| Area | Limit or default |
|---|---|
| Document write | 4,000,000 UTF-8 bytes, 16 nested levels, 2,000 object members, 1,000 elements per array, 10,000 indexed values, 100,000 parsed values, 1,000,000 distinct words/trigrams (32,000,000 bytes). Collecting paths count words again. |
| Paths and numbers | Path up to 1,000 chars; signed 64-bit integer or finite double (`0.0` = `-0.0`). |
| Query and `expr` | 65,501 bytes, 64 conditions, depth 16, 1,000 `IN` values (CQL and `expr` combined). |
| Index | 64 analyzed fields including `typing_paths`. Wildcard `*` only at end after `.` in `text_paths`, `typing_paths`, `phrase_paths`, analyzers and `sources.<path>` (never `pattern_paths` or a collecting path name). A collecting path cannot be a source itself, appear in `typing_paths`, or use a wildcard covering a listed member or sibling collecting path. `phrase_paths` defaults to all `text_paths` except collecting paths (`''` for none). Compression chunks default to 4 KiB (max 32 KiB). |
| Sort and paging | Up to 8 fields; optional `OFFSET N` after `LIMIT`; strings by first 256 UTF-8 bytes; missing, `null`, objects and arrays last by default (`NULLS FIRST` overrides). Ascending scalar order: numbers, strings, UUIDs, object ids, booleans, dates. Ties break by token, partition key and clustering order. Key column first requires named partitions (`=` or `IN`). `BM25 OF` and `ANN OF` require `LIMIT` 1–1,000 and no other sort fields. Oversized paging states (`The query can't go on after this page`) are avoided by changing `fetch_size`. |
| Text and `bm25_options` | 1–16 paths, weights `0.01`–`100`, 512 analyzed words, 1,024 bytes per word (or word + wildcard member name; 499-byte member name for patterns/fuzzy). `operator` (`AND` default, `OR`), `minimum_should_match` (`1`+ or `"1%"`–`"100%"`; counts repeated words, above the number of words finds nothing; for `best_fields` and `most_fields`, each path checks its own analyzed words), `type` (`best_fields_per_word` default, `cross_fields`, `best_fields`, `most_fields`), `tie_breaker` (`0`–`1`, allowed with `best_fields`; refused with `most_fields` in `bm25_options`, while `expr` also accepts it with `most_fields` and `bool_prefix`), `fuzziness` (`AUTO`, `0`–`2`; words over 64 letters searched without edits), `prefix_length` (`0`–`20`, default `0`), `prefix`, `max_expansions` (fuzzy 1–200 default 50, prefix 1–1,000 default 200). Phrase slop `0`–`100`; stored positions resolve phrases in the index (also inside `NOT`) when distance from first to last word plus slop < 256 (higher spans read documents and cannot rank). |
| Patterns and geo | Up to 1,000 chars for `LIKE`, `REGEX`, `TOKEN_LIKE`, `TOKEN_REGEX` (`(?`, backreferences, lazy quantifiers refused); 1–64 chars for `FUZZY`/`TOKEN_FUZZY`. Geo polygons hold ~2,000 corners total; boxes can cross the date line, polygons cannot; `GEO_INTERSECTS`, `GEO_CONTAINS` and `ORDER BY GEO_DISTANCE` are refused. |
| Clustered tables | Static columns allowed (selectable, not filterable; static-only partition has no document). Refuses `DISTINCT`, `GROUP BY`, `PER PARTITION LIMIT`, clustering column filters and `_id`. |

## Consistency and changes

Use `ONE`, `LOCAL_ONE`, `QUORUM`, `LOCAL_QUORUM` or `ALL`. Sorted queries on named partitions reject `SERIAL` and `LOCAL_SERIAL`. Vector searches read one replica (`ONE`/`LOCAL_ONE`), warn when lowering higher levels and reject `SERIAL`/`LOCAL_SERIAL`. `SELECT count(*)` can [count from the index](07-recipes.md#count-from-the-index) at `ONE`/`LOCAL_ONE`.

Edits replace the text cell; deleted or expired documents stop matching. On clustered tables, a batch deleting a range or partition and writing inside it needs a later timestamp on the write. Reserve ID 37 and run these statements, waiting three seconds before the last check.

<!-- example changes.cql -->

```cql
INSERT INTO guide.books (id,doc) VALUES (37,'{"title":"Trial Copy"}');
SELECT id FROM guide.books WHERE doc.title = 'Trial Copy';
UPDATE guide.books SET doc = '{"title":"Revised Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE doc.title = 'Trial Copy';
SELECT id FROM guide.books WHERE doc.title = 'Revised Copy';
DELETE doc FROM guide.books WHERE id = 37;
SELECT id FROM guide.books WHERE id = 37 AND doc.title IS NOT MISSING;
UPDATE guide.books USING TTL 2 SET doc = '{"title":"Loan Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE doc.title = 'Loan Copy';
```

```text
id
37

No rows

id
37

No rows

id
37
```

<!-- end -->

<!-- example expired.cql -->

```cql
SELECT id FROM guide.books WHERE doc.title = 'Loan Copy';
DELETE FROM guide.books WHERE id = 37;
```

```text
No rows
```

<!-- end -->

## Diagnose a refusal

See [queries.cql](examples/queries.cql) and [overload handling](11-drivers.md#handle-overload).

<!-- example errors -->

| Server message | What to do |
|---|---|
| `Invalid field selection: doc of type text is not a user type. Paths of a document can only be used in WHERE and ORDER BY` | Select the document column (`SELECT doc`) and read fields in your application. |
| `The type of the value for doc.price is unknown, as a document can have any. Write it before the marker, as in (text) ? or (double) ?` | Add a CQL type cast before the marker, such as `(double) ?` or `IN (list<text>) ?`. |
| `Words can't be searched at doc.tags, as the path is not in the text_paths of the index by_book` | Search an analyzed path or recreate the index with it in `text_paths`. |
| `Invalid document in column doc: Member name that starts with $ at the root` | Rename that field before writing. |
| `Invalid document in column doc: Invalid value for $date, which takes whole milliseconds since 1970 as in {"$date": 1762768800000}, at path 'published'` | Pass whole milliseconds since 1970 inside `{"$date": ...}`, or store an ISO string directly without `$date`. |
| `A sort by the score of a text needs a LIMIT of at most 1000 rows, and no aggregate that depends on their order` | Add `LIMIT` (1 to 1,000) to the `SELECT`. |
| `SAI based ORDER BY clause requires a LIMIT that is not greater than 1000. LIMIT was NO LIMIT` | Set a CQL `LIMIT` from 1 to 1,000. |
| `Invalid rerank_k value 2 greater than 0 and less than limit 3` | Set `rerank_k` to at least `LIMIT`, `0` or less to turn reranking off, or omit it. |
| `The query has two orders: "sort" in the expression, and ORDER BY` | Remove `sort` from `expr` when using CQL `ORDER BY`. |
| `Invalid vector literal for embedding of type vector<float, 3>; expected 3 elements, but given 2` | Check the embedding model and dimension. |
| `Top-K queries can not be run with aggregation` | Count the filter alone without `ANN OF` or vector sort. |
| `bm25_options type must be best_fields_per_word, best_fields, most_fields, or cross_fields` | Use `best_fields_per_word`, `cross_fields`, `best_fields` or `most_fields`, or omit `type`. |
| `Invalid place [00] in doc.tags[00]. The first place is 0, and a place has no leading zeros` | Write a non-negative array index without leading zeros (`doc.tags[0]`). |
| `id = 1 can't be in an OR or a NOT with a condition on a document path. A condition on the partition key can stand beside them, as in id = 1 AND (doc.a = 1 OR doc.b = 2)` | Keep `OR` and `NOT` on paths of one document column, and put parentheses around `OR` beside `AND` (`id = 1 AND (doc.a = 1 OR doc.b = 2)`). |
| `Use either query for OpenSearch or filter for the Data API at filter` | Use `query` for OpenSearch or `filter` for the Data API, not both. |
| `For a sort on a text field use title.keyword at sort[0].title` | Append `.keyword` when sorting or filtering a `text_paths` field by whole value in OpenSearch `expr`. |
| `aggs is not supported. FACET in CQL counts the values of columns at aggs` | Use CQL `count(*)` per bucket (`FACET` counts table columns, not document paths). |

<!-- end -->

## For operators

- **Index guardrails:** Cassandra counts JSON indexes and storage-attached indexes together toward `sai_indexes_per_table` and `sai_indexes_total` (on `books`, `by_book` and `by_embedding` count as two; allow for a third during replacement). Wait for schema agreement and index build on every node before switching indexes; unready replicas can fail with reason 503 (`INDEX_BUILD_IN_PROGRESS`) or 6 (`INDEX_NOT_AVAILABLE`). `nodetool import --require-index-components` checks JSON index files too.
- **Index builds:** `concurrent_index_builders` in cassandra.yaml (default 2) sets how many builds run at once on a node, for all its indexes together. The build of one index has at most `concurrent_compactors` parts. More builders only help with at least as many compactors, and they take processor time and memory from reads and writes. The attribute `ConcurrentIndexBuilders` of the `StorageService` MBean changes the number until the next restart.
- **Page byte limit:** when `page_weight_fail_threshold` is set, a sorted page stops at that byte limit (resume with the paging state; unpaged queries, `LIMIT < fetch_size`, and vector searches have no next page and can return fewer rows).
- **Index list counting:** `-Dcassandra.index.json.count_from_lists=false` disables index-list `count(*)`. Metrics `CountedFromLists` and `CountedByReading` track both paths. Tables with masked columns read rows instead of counting from lists.
- **Masked columns:** beyond `SELECT`, queries need `SELECT_MASKED` or `UNMASK` for each masked column in `WHERE` or `ORDER BY` (including key and vector columns). Selecting `score()` requires `UNMASK` on each masked column it uses. Sorted paging on a masked column or masked primary key requires `UNMASK`; without it, a sorted query with `LIMIT` up to 1,000 returns one page, and one needing pages is refused.
