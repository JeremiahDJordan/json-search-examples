# Coming from OpenSearch

An existing OpenSearch request combines `query`, `sort`, `size` and `_source`:

```json
{
  "query": {"bool": {"filter": [{"term": {"tags": "walk"}}, {"range": {"price": {"lte": 20}}}]}},
  "sort": [{"price": "asc"}],
  "size": 2,
  "_source": ["title", "price"]
}
```

In Cassandra, pass `query` and `sort` to `expr(index, ?)`, use `LIMIT` for `size`, and select the columns you need in CQL (`doc` holds the document; read individual fields in your application):

<!-- example osfirst -->

```cql
SELECT id, doc FROM guide.books
WHERE expr(by_book, '{"query":{"bool":{"filter":[{"term":{"tags":"walk"}},{"range":{"price":{"lte":20}}}]}},"sort":[{"price":"asc"}]}')
LIMIT 2;
```

```text
id | doc
1 | {"title":"River Trails","summary":"Walk beside water","price":12,"tags":["walk","river"],"sale":null}
2 | {"title":"Night Trails","summary":"Walk under stars","price":18,"tags":["walk","night"],"sale":15}
```

<!-- end -->

## In OpenSearch and in CQL

Each pair below returns the same IDs. The left side is the value of `"query"`. A clause marked *Filter* stands inside `{"bool":{"filter":[...]}}`. The first and third rows rank, so they need `LIMIT 5` on both sides. OpenSearch matches any word by default and CQL needs all of them, so the CQL side sets the operator.

| In OpenSearch (`expr`) | In CQL |
|---|---|
| `{"match":{"title":"river trails"}}` | `ORDER BY doc.title BM25 OF 'river trails' LIMIT 5 WITH bm25_options = {'operator': 'OR'}` |
| Filter `{"match":{"title":{"query":"river trails","operator":"and"}}}` | `WHERE doc.title : 'river trails'` |
| `{"multi_match":{"query":"walk birds","fields":["title^3","summary"],"type":"best_fields_per_word"}}` | `ORDER BY (doc.title^3, doc.summary) BM25 OF 'walk birds' LIMIT 5 WITH bm25_options = {'operator': 'OR'}` |
| Filter `{"term":{"title.keyword":"River Trails"}}` | `WHERE doc.title = 'River Trails'` |
| Filter `{"range":{"price":{"gte":12,"lt":20}}}` | `WHERE doc.price >= 12 AND doc.price < 20` |
| Filter `{"exists":{"field":"sale"}}` | `WHERE doc.sale IS NOT NULL` |
| Filter `{"prefix":{"title.keyword":"River "}}` | `WHERE doc.title LIKE 'River %'` |
| `{"bool":{"filter":[{"ids":{"values":[1,2,3]}}],"must_not":[{"term":{"sale":15}}]}}` | `WHERE id IN (1, 2, 3) AND NOT (doc.sale = 15)` |
| Filter `{"match_phrase":{"title":"river trails"}}` | `WHERE doc.title : '"river trails"'` |
| `size: 5`, `from: 2` (refused in JSON) | `LIMIT 5 OFFSET 2` |

## What works

| Clause | Support |
|---|---|
| `bool` | `must`, `filter`, `should`, `must_not`; empty lists and `null` match all. Beside `must` or `filter`, `should` needs `minimum_should_match: 1`. |
| `term`, `terms` | Exact match: single word on `text_paths`, whole value elsewhere or with `.keyword`. |
| `range` | `gt`, `gte`, `lt`, `lte`; looks inside arrays (both bounds on one element). Empty `{}` acts as `exists`. |
| `exists` | Finds any value except `null` and empty or null-only containers (`""` counts as a value). |
| `match`, `multi_match` | Default `operator: "or"`, `minimum_should_match` (including `0` or negative), `fuzziness` (`AUTO`, `0`–`2`), `prefix_length` (default `0`), `max_expansions` (ranked only). `multi_match` types: `best_fields` (default), `cross_fields`, `most_fields`, `phrase`, `bool_prefix`, plus `best_fields_per_word`. `tie_breaker` works on all types except `phrase` (overriding the default `1.0` of `most_fields` and `bool_prefix`). |
| `match_phrase`, `match_bool_prefix` | Phrases with `slop` (`0`–`100`; ranks on paths with stored positions and word span plus slop under 256); prefix on the final word (trailing space makes it a whole word). |
| `prefix`, `wildcard`, `regexp`, `fuzzy` | On `text_paths`, match indexed words as written (`wildcard` uses `*`, `?`, `\`); append `.keyword` for whole strings. |
| `ids` | Matches the single-column partition key (`int` or `text` values parsed as the key’s CQL type). |
| `knn` | `vector`, `k` (`1`–`10,000`, at least `LIMIT`), optional `filter`. Set `LOCAL_ONE`; requires `LIMIT` `1`–`1,000`; refused with `count(*)` and `FACET`. |
| `geo_distance`, `geo_bounding_box`, `geo_polygon` | Points stored as `{"lat": ..., "lon": ...}` or GeoJSON `Point`. |
| `match_all`, `match_none` | Match all indexed documents or none. |
| `sort` | String, object or array with `order` (`asc`/`desc`) and `missing` (`_last` default or `_first`), or `_score` descending alone. |

## Text fields and `.keyword`

Paths in `text_paths` act as analyzed text, while other string paths act as keywords. On a text path, `term`, `terms`, `prefix`, `wildcard`, `regexp` and `fuzzy` match indexed tokens as stored. Cassandra sends a client warning if a value cannot match analyzed tokens, such as `"River Trails"` on `title`. Append `.keyword` (for example `title.keyword`) for whole-string equality, patterns, ranges and sorting.

## Ranking limits

At most one clause can rank: `match`, `match_phrase`, `multi_match` (including type `phrase`), `match_bool_prefix`, or `term` on a text field directly in `query`, top-level `must`, or `should` alone. Ranking by a phrase requires stored positions (`phrase_paths`) and a word span plus slop under 256. A clause in `must` ranks and therefore needs a CQL `LIMIT` of at most 1,000. For matching rows in no particular order without a `LIMIT`, put the clause in `filter` instead. `fuzzy` cannot rank. Adding a `sort` disables scoring.

In [posts.cql](examples/posts.cql), `title` keeps positions (`phrase_paths`), so `match_phrase` ranks the exact phrase (*Winter trail report*, 1) ahead of the looser match (*Trail conditions in winter*, 2):

<!-- example osphrase -->

```cql
SELECT id FROM guide.posts
WHERE expr(by_post, '{"query":{"match_phrase":{"title":{"query":"winter trail","slop":4}}}}')
LIMIT 5;
```

```text
id
1
2
```

<!-- end -->

## Additions for Cassandra

- Extended JSON literals `{"$date": ms}`, `{"$uuid": "..."}` and `{"$objectId": "..."}` match typed document values.
- `multi_match` accepts `"type": "best_fields_per_word"` (each word’s best path with per-path rarity, optional `tie_breaker` and `prefix: true`).
- Put features without an OpenSearch form in CQL beside `expr`: explicit `= null`, `collection_count(...)`, whole-array equality, field names with a literal dot (`doc."a.b"`), `ORDER BY` key columns, or `ORDER BY embedding ANN OF ? WITH ann_options` for `rerank_k` and `use_pruning`.

## What is different from OpenSearch

- **No type coercion:** `"12"` does not equal `12`. String dates compare as strings (use `{"$date": ...}` for dates; no date math), and `0.0` equals `-0.0`.
- **CQL handles request options:** `size`, `from`, `_source`, `aggs` and `track_total_hits` are refused. Use CQL `LIMIT`, `OFFSET`, column selection and [filtered `count(*)`](07-recipes.md#shop-with-facet-counts) (`FACET` counts table columns only, not document paths).
- **Highlighting and optional boosting:** `highlight` is refused; highlight matched words in your application. A `should` clause beside `must` or `filter` cannot boost scores optionally (`minimum_should_match: 1` is required, so `should` must match).
- **Sorting and scores:** arrays have no sort value and sort last as missing, not by minimum or maximum element. Strings sort by their first 256 UTF-8 bytes, ties break by token and key, and BM25 scores use Cassandra’s scale.
- **Paths and nested arrays:** dotted paths cross arrays of objects only for word searches, and never cross nested arrays like `[[1]]`. There is no `nested` query; for paired attributes such as color and size, store combined values like `"red/42"`. A field name with a literal dot cannot be written here; filter it in CQL beside `expr`.
- **Geo and phrases:** bare `[lon, lat]` arrays in documents are not geo points. Array phrase gap is 256 positions instead of 100.
- **Limits and options:** `max_expansions` is refused in filters and never caps `count(*)`. Over paths with different query analyzers, `multi_match` refuses `cross_fields`, and refuses `best_fields_per_word` with `operator: "and"`, `minimum_should_match` or `prefix: true` (`best_fields` and `most_fields` accept them, checking each path with its own analyzer). `knn` refuses outer filters (put them in `knn.filter`) and refuses `k` below `LIMIT`.

## Dynamic shop example

Combine a multi-field word query, a dynamic filter and an explicit sort in one `expr`:

<!-- example osshop -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"query":{"bool":{"must":[{"multi_match":{"query":"river walk","fields":["title^3","summary"],"type":"best_fields_per_word"}}],"filter":[{"range":{"price":{"lte":24}}}]}},"sort":[{"price":"asc"}]}')
LIMIT 5;
```

```text
id
1
2
4
26
3
```

<!-- end -->

For vector search inside `expr`, put the filter in `knn.filter` and run at `LOCAL_ONE`:

<!-- example osknn -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"query":{"knn":{"embedding":{"vector":[1,0,0],"k":20,"filter":{"term":{"tags":"river"}}}}}}')
LIMIT 3;
```

```text
id
1
3
```

<!-- end -->
