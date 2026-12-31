# Filter documents

All conditions in a filter object must match (logical AND). Here `_id` restricts the examples to the [first three books](01-start.md#five-minute-start). It means the CQL partition key even if a document contains that name.

<!-- example viaid -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]},"price":{"$lt":18}}}');
```

```text
id
1
```

<!-- end -->

## Try each operator

Keep the `_id` condition above and replace the price test with the members of each object below. IDs are listed in numerical order for comparison.

<!-- example filters -->

| Test | Condition in filter | IDs |
|---|---|---|
| Equal | `{"price":{"$eq":12.0}}` | 1 |
| Different or absent | `{"sale":{"$ne":15}}` | 1, 3 |
| Greater | `{"price":{"$gt":18}}` | 3 |
| At least | `{"price":{"$gte":18}}` | 2, 3 |
| Less | `{"price":{"$lt":18}}` | 1 |
| At most | `{"price":{"$lte":18}}` | 1, 2 |
| Any listed | `{"tags":{"$in":["river","night"]}}` | 1, 2, 3 |
| None listed | `{"tags":{"$nin":["river"]}}` | 2 |
| Every listed | `{"tags":{"$all":["walk","river"]}}` | 1 |
| Present | `{"sale":{"$exists":true}}` | 1, 2 |
| Missing | `{"sale":{"$exists":false}}` | 3 |
| Array length | `{"tags":{"$size":2}}` | 1, 2, 3 |
| Pattern | `{"title":{"$like":"River %"}}` | 1, 3 |
| Whole string with a typo | `{"title":{"$fuzzy":"River Birdsx"}}` | 3 |
| Analyzed words | `{"title":{"$match":"river trails"}}` | 1 |
| Both | `{"$and":[{"tags":"walk"},{"tags":"night"}]}` | 2 |
| Either | `{"$or":[{"price":12},{"price":24}]}` | 1, 3 |
| Negate equality | `{"$not":{"sale":15}}` | 1, 3 |
| Negate a range | `{"$not":{"sale":{"$gt":10}}}` | 1, 3 |
| Explicit null | `{"sale":null}` | 1 |
| Numeric string | `{"price":"12"}` | none |
| Whole array | `{"tags":["walk","river"]}` | 1 |
| First element | `{"tags.0":"walk"}` | 1, 2 |
| Range on an array | `{"tags":{"$gt":"a"}}` | none |
| One scalar | `{"price":{"$all":[12]}}` | 1 |

<!-- end -->

## Missing, null and negation

Book 1 has a null sale price, book 2 has 15 and book 3 omits it. Null counts as present. To require a non-null sale price, test both existence and inequality.

<!-- example filteronly -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"sale":{"$exists":true,"$ne":null}}}');
```

```text
id
2
```

<!-- end -->

Put `$not` around a filter to invert it, or `$nor` around an array of filters to require that none of them match. Both return every document that the inner filter does not match, including documents that omit the path, hold `null` or another type, or lack text at a `$match` or `$phrase` path. In particular, `$ne` and `$nin` include absent fields, and negating a range such as `$gt` includes documents without a value of that type. To keep only documents that have a value at the path, use the opposite range (such as `$lte`) instead of `$not`. Within the first three books, negating `$gt: 10` on `sale` drops book 2 (`15`) and returns book 1 (`null`) and book 3 (absent).

<!-- example nofield -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]},"$not":{"sale":{"$gt":10}}},"sort":{"price":1}}');
```

```text
id
1
3
```

<!-- end -->

On the [items table](02-index.md#choose-options), `$nor` around two `$match` conditions returns item 2 and item 4, even though item 4 has no `tags` field.

<!-- example norwords -->

```cql
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"$nor":[{"title":{"$match":"shoe"}},{"tags":{"$match":"gore-tex"}}]},"sort":{"title":1}}');
```

```text
id
4
2
```

<!-- end -->

Use an explicit `$and` when repeating a path. Duplicate JSON names are rejected. For `$like` and `$regexp` on strings or string array elements, see [pattern matching](05-text.md#match-a-pattern).

## Arrays and objects

Scalar equality also checks direct array elements. Bare ranges (`$gt`, `$gte`, `$lt`, `$lte`) do not look at array elements. To find arrays with an element in a range, wrap one or two bounds in `$elemMatch`. One element must meet both bounds. Inside `$elemMatch`, use a range (`$gt`, `$gte`, `$lt`, `$lte`) or a single `$eq` or `$in` (which matches only arrays, not bare scalars). Negating `$elemMatch` with `$not` or `$nor` finds all other documents, including those without an array at the path.

On the [items table](02-index.md#choose-options), item 1 has sizes `[39, 42]` and item 2 has `[36, 44]`. Only item 1 has a single element from 38 up to 41.

<!-- example elemmatch -->

```cql
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"sizes":{"$elemMatch":{"$gte":38,"$lt":41}}}}');
```

```text
id
1
```

<!-- end -->

Array and object equality compare the whole value, including array order and **object member order**.

`{"notes":null}` and `{"notes":{"$in":[null]}}` match an explicit null or a direct null element, as in book 4’s `[null,"ink"]`. Both `$ne: null` and `$nin: [null]` match all other rows, including those without `notes`.

<!-- example exactnull -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"notes":null}}');
```

```text
id
4
```

<!-- end -->

`$all` requires every distinct listed value in the array. It also matches a scalar equal to the only distinct literal. An empty list is invalid here. Empty `$in` matches nothing and empty `$nin` matches everything. `$size` tests only array length.

## Names, paths and types

<!-- example example4 -->

```cql
SELECT doc FROM guide.books WHERE id = 4;
```

```text
doc
{"title": "Coast Paths", "summary": "Walk a rocky shore", "price": 20, "tags": ["walk", "sea"], "edition": {"year": 2025, "pages": 96}, "a.b": 7, "a&b": 8, "code": "A_50%", "notes": [null, "ink"], "cost$": 3}
```

<!-- end -->

Use dots between members and zero-based array positions. `tags.0` selects the first tag. `tags.00` is missing on an array without an error. On an object, it looks up the literal name `00`. Paths never fan out over array elements.

Escape a literal dot with `&.` and an ampersand with `&&`. A dollar sign within a name is ordinary. A leading dollar sign is reserved and has no general escape.

<!-- example dot -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"a&.b":7,"a&&b":8,"cost$":3,"edition.year":2025}}');
```

```text
id
4
```

<!-- end -->

Book 4 stores year before pages. Reversing them in a whole-object comparison makes it fail.

<!-- example nested -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"edition":{"pages":96,"year":2025}}}');
```

```text
No rows
```

<!-- end -->

- Numbers compare by value. 12 equals 12.0. Signed 64-bit integers stay exact, other numbers round to double precision. Store money in integer cents.
- Strings, including `"12"`, compare by UTF-8 bytes with case preserved.
- False precedes true. Ranges find only values of the bound’s type. Null, arrays and objects cannot be bounds.

## Dates, UUIDs and object ids

Single-member extended values `$date` (integer epoch milliseconds), `$uuid` (hyphenated 36-character UUID) and `$objectId` (24 hex digits) are types of their own. A plain string with the same text is not equal to any of them, and `$like`, `$regexp` and `$fuzzy` match only strings. Hexadecimal letters in `$uuid` and `$objectId` are case-insensitive.

Many JSON clients serialize UUIDs as plain strings. A UUID written as a plain string stays a string, so search for it with a string literal rather than `{"$uuid": "..."}`. In [types.cql](examples/types.cql), row 1 stores a `$uuid` and row 2 stores the same text as a string.

<!-- example types.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.refs (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_ref ON guide.refs (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex';

INSERT INTO guide.refs (id,doc) VALUES
(1,'{"ref":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"}}');

INSERT INTO guide.refs (id,doc) VALUES
(2,'{"ref":"550e8400-e29b-41d4-a716-446655440000"}');
```

<!-- end -->

Searching with `$uuid` finds only row 1, and searching with a string finds only row 2.

<!-- example uuidtyped -->

```cql
SELECT id FROM guide.refs
WHERE expr(by_ref, '{"filter":{"ref":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"}}}');
```

```text
id
1
```

<!-- end -->

<!-- example uuidstring -->

```cql
SELECT id FROM guide.refs
WHERE expr(by_ref, '{"filter":{"ref":"550e8400-e29b-41d4-a716-446655440000"}}');
```

```text
id
2
```

<!-- end -->

In ascending sort order, values run from missing through null, numbers, strings, objects, arrays, UUIDs, object ids, booleans and dates. UUIDs sort like the CQL type `uuid`, by version first and version-1 UUIDs, such as `timeuuid`, by their times. Object ids sort by their bytes, which is the order of their lowercase text. Dates sort by epoch milliseconds after booleans.

A range (`$gt`, `$gte`, `$lt`, `$lte`), whether bare or inside `$elemMatch`, finds only values of the bound’s type. Inside `$elemMatch`, two bounds of different types are refused with `The bounds have different types`. Outside `$elemMatch`, two bounds on one path act as separate conditions, so bounds of different types match no rows.

For `_id` on a table whose single-column partition key is `uuid` or `timeuuid`, Cassandra still accepts either a plain string or `{"$uuid": "..."}`.

See [special fields and limits](09-reference.md) and [word and pattern searches](05-text.md#match-a-pattern).
