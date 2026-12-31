# Coming from the Data API

Send a Data API object (`{"filter": ..., "sort": ...}`) as the second argument of `expr(index, ?)`. This is the only syntax in the guide that uses `$` operators.

<!-- example dataapi -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk","price":{"$lte":20}},"sort":{"price":1}}')
LIMIT 5;
```

```text
id
1
2
4
```

<!-- end -->

## In the Data API and in CQL

Each pair below returns the same IDs. Where CQL handles missing fields differently (`$ne`, `$exists`, `$not` around a range), the CQL form that matches the Data API result is shown.

| In the Data API (`expr`) | In CQL |
|---|---|
| `{"tags": "river"}` or `{"price": {"$eq": 12}}` | `WHERE doc.tags = 'river'` / `WHERE doc.price = 12` |
| `{"sale": {"$ne": 15}}` | `WHERE NOT (doc.sale = 15)` |
| `{"price": {"$gt": 18}}` | `WHERE doc.price > 18` |
| `{"tags": {"$in": ["river", "night"]}}` | `WHERE doc.tags IN ('river', 'night')` |
| `{"sale": {"$exists": true}}` | `WHERE doc.sale IS NOT MISSING` |
| `{"tags": {"$all": ["walk", "river"]}}` | `WHERE doc.tags = 'walk' AND doc.tags = 'river'` |
| `{"tags": {"$size": 2}}` | `WHERE collection_count(doc.tags) = 2` |
| `{"$not": {"sale": {"$gt": 10}}}` | `WHERE doc.sale <= 10` |

## What works

- **Filter operators:** `$eq`, `$ne`, `$gt`, `$gte`, `$lt`, `$lte`, `$in`, `$nin`, `$exists`, `$all`, `$size` (non-negative integer), `$and`, `$or`, `$not`.
- **Paths:** dot notation (`edition.year`, `tags.0`). Escape a literal dot with `&.` and an ampersand with `&&`.
- **Partition key:** `_id` refers to the single-column partition key (equality, ranges, `$in`, `$nin`, `$exists`; cannot be sorted).
- **Sort:** `1` for ascending or `-1` for descending per path, up to 8 fields. Or sort alone by `{"$vector": [1, 0, 0]}` or `{"$vector": {"$binary": "..."}}` with `LIMIT` `1`–`1,000` at `LOCAL_ONE` (`count(*)` with `$vector` is refused).

## What is different from the Data API and CQL

- **`$not` stands outside and narrows ranges:** write `{"$not": {"price": {"$gt": 20}}}`; putting `$not` inside a field (`{"price": {"$not": ...}}`) is refused. Around a range, `$not` inverts the range and still requires a value of the right type (excluding missing and `null`). CQL `NOT (doc.price > 20)` also returns documents without a price.
- **Nulls:**
  - `$eq: null` matches only an explicit `null`, not a missing path or `[null, "ink"]`.
  - `$ne: null` matches every other document, including missing paths (CQL `!= null` excludes missing paths).
  - `$in: [null]` also matches arrays containing `null`, and `$nin: [null]` excludes them.
- **Empty lists and arrays:** empty `$and`, `$or`, `$not` and `$all` are refused. An empty `$in` matches nothing even inside `$or`. Bare arrays without `$eq` (`{"tags": ["walk", "river"]}`) are accepted as whole-array equality.
- **Types and sorting:**
  - String ranges match only strings, never arrays or objects.
  - Extended JSON `$date`, `$uuid` and `$objectId` are distinct types from strings.
  - Ascending sort runs: missing, `null`, numbers, strings, **objects**, **arrays**, UUIDs, object ids, booleans, dates. Descending reverses those groups.
  - Strings sort by their first 256 UTF-8 bytes rather than UTF-16. Ties break by token and key, not by `_id`.

## What to write instead

`$lexical`, `$vectorize`, `$elemMatch` and `$regex` are not supported here. Use OpenSearch `range` in [`expr`](09-opensearch.md) for two bounds on one array element (`$elemMatch`), `REGEX` in [CQL](05-text.md#match-a-pattern) for `$regex`, and [CQL](05-text.md) or [OpenSearch `expr`](09-opensearch.md) for word searches, phrases, fuzzy matching or text ranking. You can combine a Data API `expr` filter (without `sort`) with CQL `WHERE` conditions or CQL `ORDER BY` (such as `BM25 OF` or `ANN OF`). Always validate user input as plain scalars or wrap values in `$eq` / `$in` so user input cannot inject operators.
