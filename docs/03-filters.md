# Filter documents

Combine document conditions with `AND`, `OR` and `NOT`. `AND` binds tighter than `OR`, so wrap `OR` in parentheses beside `AND` (`id IN (1, 2, 3) AND (doc.price = 12 OR doc.price = 24)`). Combine document conditions with partition key conditions using `AND`; `OR` and `NOT` cannot mix a document path with a table column or key.

Conditions on ordinary table columns cannot be combined with a document path (even with `ALLOW FILTERING`; partition keys are allowed). Copy values you filter alongside document searches into the document as well.

In prepared statements, write a CQL type cast before each `?` bind marker on a document path, such as `doc.price <= (double) ?` or `doc.tags = (text) ?`, because a JSON path has no fixed column type. See [Use a driver](11-drivers.md) for all casts and bare-`?` operators.

Here `id IN (1, 2, 3)` restricts the examples to the [first three books](01-start.md#five-minute-start).

<!-- example viaid -->

```cql
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) AND doc.price < 18;
```

```text
id
1
```

<!-- end -->

## Try each operator

Keep `WHERE id IN (1, 2, 3) AND` above and replace `doc.price < 18` with each condition below. IDs are listed in numerical order for comparison.

<!-- example filters -->

| Test | Condition in WHERE | IDs |
|---|---|---|
| Equal | `doc.price = 12.0` | 1 |
| Not equal (value required) | `doc.sale != 15` | none |
| Greater | `doc.price > 18` | 3 |
| At least | `doc.price >= 18` | 2, 3 |
| Less | `doc.price < 18` | 1 |
| At most | `doc.price <= 18` | 1, 2 |
| Between | `doc.price BETWEEN 12 AND 18` | 1, 2 |
| Any listed | `doc.tags IN ('river', 'night')` | 1, 2, 3 |
| None listed (value required) | `doc.tags NOT IN ('river')` | 2 |
| Null or missing | `doc.sale IS NULL` | 1, 3 |
| Explicit null | `doc.sale = null` | 1 |
| Missing | `doc.sale IS MISSING` | 3 |
| Present (including null) | `doc.sale IS NOT MISSING` | 1, 2 |
| Array element | `doc.tags CONTAINS 'river'` | 1, 3 |
| Array length | `collection_count(doc.tags) = 2` | 1, 2, 3 |
| Pattern | `doc.title LIKE 'River %'` | 1, 3 |
| Whole string with a typo | `doc.title FUZZY 'River Birdsx' ~1` | 3 |
| Analyzed words | `doc.title : 'river trails'` | 1 |
| Both | `doc.tags = 'walk' AND doc.tags = 'night'` | 2 |
| Either | `(doc.price = 12 OR doc.price = 24)` | 1, 3 |
| Negate equality | `NOT (doc.sale = 15)` | 1, 3 |
| Negate a range | `NOT (doc.sale > 10)` | 1, 3 |
| Numeric string | `doc.price = '12'` | none |
| Whole array | `doc.tags = ['walk', 'river']` | 1 |
| First element | `doc.tags[0] = 'walk'` | 1, 2 |
| Range on an array | `doc.tags > 'a'` | none |

<!-- end -->

## Missing, null and negation

Book 1 has a null sale price, book 2 has 15 and book 3 omits `sale`. Separate operators tell missing paths apart from explicit `null`:

- `IS NULL` matches both explicit `null` and missing paths (`1, 3`). `IS NOT NULL` matches any other value (`2`).
- `= null` matches only an explicit `null` (`1`).
- `IS MISSING` matches only an absent path (`3`). `IS NOT MISSING` matches any present path, including `null` (`1, 2`).

<!-- example filteronly -->

```cql
SELECT id FROM guide.books WHERE doc.sale IS NOT NULL;
```

```text
id
2
```

<!-- end -->

The operators `!=` and `NOT IN` require a non-null value at the path, so `doc.sale != 15` skips book 1 (`null`) and book 3 (missing).

`NOT` always requires parentheses around its condition (`WHERE NOT doc.price = 25` is a syntax error). `NOT (...)` returns every document that the inner condition does not match, including missing paths, `null`, other types and rows without text at a word path. That holds for ranges too. To keep only documents with a value at the path, write the opposite range (`doc.sale <= 10`) instead of `NOT`.

<!-- example nofield -->

```cql
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) AND NOT (doc.sale > 10)
ORDER BY doc.price;
```

```text
id
1
3
```

<!-- end -->

On the [items table](02-index.md#choose-options), `NOT (... OR ...)` around two word conditions returns item 2 and item 4, even though item 4 has no `tags` field.

<!-- example norwords -->

```cql
SELECT id FROM guide.items
WHERE NOT (doc.title : 'shoe' OR doc.tags : 'gore-tex')
ORDER BY doc.title;
```

```text
id
4
2
```

<!-- end -->

## Arrays and objects

- `=` matches a plain value or a direct array element.
- `CONTAINS` matches only an array holding that element, never a bare scalar. `NOT CONTAINS` also matches documents without an array.
- Bare ranges (`<`, `<=`, `>`, `>=`, `BETWEEN`) do not look inside arrays.
- To compare an array element with one bound, write `CONTAINS <`, `<=`, `>` or `>=`, such as `doc.sizes CONTAINS < 38`.

Two `CONTAINS` bounds joined with `AND` check elements independently, so `[36, 44]` matches `CONTAINS >= 38 AND CONTAINS < 41`. To require **one** element to meet both bounds, use `expr` with OpenSearch `range`. On [guide.items](02-index.md#choose-options), item 1 has `[39, 42]` and item 2 has `[36, 44]`.

<!-- example elemmatch -->

```cql
SELECT id FROM guide.items
WHERE expr(by_item, '{"query":{"range":{"sizes":{"gte":38,"lt":41}}}}');
```

```text
id
1
```

<!-- end -->

Use `collection_count(doc.tags)` with `=`, `!=`, `<`, `<=`, `>` or `>=` to filter by array length. Whole-array and whole-object equality compare the entire value, including array order and **object member order**.

`= null` matches only an explicit `null`, not an array containing `null`. Use `CONTAINS null` to find an array with a null element, as in book 4’s `[null, "ink"]`.

<!-- example exactnull -->

```cql
SELECT id FROM guide.books WHERE doc.notes CONTAINS null;
```

```text
id
4
```

<!-- end -->

## Paths, names and types

<!-- example example4 -->

```cql
SELECT doc FROM guide.books WHERE id = 4;
```

```text
doc
{"title": "Coast Paths", "summary": "Walk a rocky shore", "price": 20, "tags": ["walk", "sea"], "edition": {"year": 2025, "pages": 96}, "a.b": 7, "a&b": 8, "code": "A_50%", "notes": [null, "ink"], "cost$": 3}
```

<!-- end -->

- **Case and keywords:** names after the column keep their capital letters (`doc.inStock`). CQL keywords work unquoted (`doc.order`).
- **Special names:** quote or bracket names with dots, spaces, hyphens or special characters, or names starting with an underscore or a digit, as in `doc."a.b"`, `doc['a&b']`, `doc."_code"` or `doc."1st"`.
- **Array positions:** write zero-based brackets (`doc.tags[0]`). Leading zeros (`doc.tags[00]`) and negative positions are refused. `doc.tags."00"` looks up the object member `00`; `doc.tags[0]` and `doc.tags['0']` share the same path.
- **Arrays of objects:** dotted paths do not fan out over array elements, so `doc.variants.color` looks only for an object named `variants`.
- **Reserved names:** `doc._id` and names starting with `$` are refused.

<!-- example dot -->

```cql
SELECT id FROM guide.books
WHERE doc."a.b" = 7 AND doc."a&b" = 8 AND doc."cost$" = 3 AND doc.edition.year = 2025;
```

```text
id
4
```

<!-- end -->

Book 4 stores `year` before `pages`, so `doc.edition = {'pages': 96, 'year': 2025}` returns `No rows`.

- **Numbers** compare by value, so `12` equals `12.0` and `0.0` equals `-0.0`. Signed 64-bit integers stay exact; other numbers round to double precision, so store money in integer cents.
- **Strings** compare by UTF-8 bytes with case preserved. `'12'` does not equal `12`.
- **Booleans** order `false` before `true`.
- **Ranges** match only values of the bound’s type. Null, arrays and objects cannot be bounds.

## Dates, UUIDs and object ids

Extended JSON values are distinct types from plain strings (`LIKE`, `REGEX` and `FUZZY` match only strings):

- **Date:** whole Unix milliseconds since 1970, as in `{"$date": 1746057600000}` (ISO text strings and `{"$numberLong": ...}` are refused).
- **UUID:** `{"$uuid": "550e8400-e29b-41d4-a716-446655440000"}`.
- **Object id:** 24 hex characters, as in `{"$objectId": "507f1f77bcf86cd799439011"}`.

In CQL, filter dates with a `(timestamp)` cast such as `(timestamp) '2025-05-01T00:00:00Z'` or `(timestamp) 1746057600000`, and write UUIDs unquoted. Object ids have no CQL literal; filter them with [`expr`](09-opensearch.md).

A UUID written as a plain string stays a string, so search for it with quotes. In [types.cql](examples/types.cql), row 1 stores a `$uuid`, a `$date` (May 1, 2025) and an `$objectId`; row 2 stores the UUID as a plain string and an earlier `$date`.

<!-- example types.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.refs (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_ref ON guide.refs (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex';

INSERT INTO guide.refs (id,doc) VALUES
(1,'{"ref":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"},"published":{"$date":1746057600000},"oid":{"$objectId":"507f1f77bcf86cd799439011"}}');

INSERT INTO guide.refs (id,doc) VALUES
(2,'{"ref":"550e8400-e29b-41d4-a716-446655440000","published":{"$date":1735689600000}}');
```

<!-- end -->

Filter dates with a `(timestamp)` cast:

<!-- example daterange -->

```cql
SELECT id FROM guide.refs
WHERE doc.published >= (timestamp) '2025-05-01T00:00:00Z';
```

```text
id
1
```

<!-- end -->

An unquoted UUID finds only row 1, and a quoted string finds only row 2.

<!-- example uuidtyped -->

```cql
SELECT id FROM guide.refs
WHERE doc.ref = 550e8400-e29b-41d4-a716-446655440000;
```

```text
id
1
```

<!-- end -->

<!-- example uuidstring -->

```cql
SELECT id FROM guide.refs
WHERE doc.ref = '550e8400-e29b-41d4-a716-446655440000';
```

```text
id
2
```

<!-- end -->

See [sorting](04-sorting.md), [word and pattern searches](05-text.md), [finding places](07-recipes.md#find-places) and [limits](12-reference.md).
