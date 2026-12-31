# Sort, page and count

Use `ORDER BY` to sort by up to eight document paths and primary key columns in the order written. `ASC` is the default; add `DESC` for descending. Without `ORDER BY`, do not depend on a particular order.

<!-- example sort -->

```cql
SELECT id FROM guide.books
WHERE doc.tags = 'walk' ORDER BY doc.price LIMIT 5;
```

```text
id
1
2
4
26
11
```

<!-- end -->

## Sort by several fields

List up to eight fields in `ORDER BY`. Cassandra compares them in the order written, breaking ties in one field with the next. Here books sort by price ascending, then by title ascending, placing *Cloud Watching* (33) ahead of *Spring Blooms* (14) at $15.

<!-- example twosort -->

```cql
SELECT id FROM guide.books
ORDER BY doc.price, doc.title LIMIT 5;
```

```text
id
1
6
33
14
18
```

<!-- end -->

A text-score sort (`BM25 OF`) or vector sort (`ANN OF`) cannot be combined with other sort fields.

## Missing values and ties

Missing paths, `null`, objects and arrays all sort **last** in both directions by default. Write `NULLS FIRST` on a field to place them first instead. Unlike ordinary column SAI, rows without a value are never dropped.

Scalar types sort in a fixed ascending order: numbers, strings, UUIDs, object ids, booleans, dates. `DESC` reverses those groups while keeping missing values at the end unless `NULLS FIRST` is written. Strings sort by their first 256 UTF-8 bytes. Sort on a fixed scalar path such as `doc.tags[0]`, not on an array itself.

For the first three books, `sale` is `null` on 1, `15` on 2 and absent on 3. By default, book 2 comes first and books 1 and 3 follow in token order:

<!-- example ascending -->

```cql
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) ORDER BY doc.sale;
```

```text
id
2
1
3
```

<!-- end -->

Write `DESC NULLS FIRST` to reverse non-null values while placing missing and `null` rows first:

<!-- example descnullsfirst -->

```cql
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) ORDER BY doc.sale DESC NULLS FIRST;
```

```text
id
1
3
2
```

<!-- end -->

In [listings.cql](examples/listings.cql), items 3 and 4 are in stock without a price (`price` absent on 3 and `null` on 4).

<!-- example listings.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.listings (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_listing ON guide.listings (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex';

INSERT INTO guide.listings (id,doc) VALUES (1,'{"name":"Wool Hat","inStock":true,"price":25}');
INSERT INTO guide.listings (id,doc) VALUES (2,'{"name":"Camp Mug","inStock":true,"price":25}');
INSERT INTO guide.listings (id,doc) VALUES (3,'{"name":"Custom Tent","inStock":true}');
INSERT INTO guide.listings (id,doc) VALUES (4,'{"name":"Bespoke Pack","inStock":true,"price":null}');
INSERT INTO guide.listings (id,doc) VALUES (5,'{"name":"Trail Rope","inStock":false,"price":18}');
INSERT INTO guide.listings (id,doc) VALUES (6,'{"name":"Guide Sled","inStock":false}');
```

<!-- end -->

Sorting by `inStock` descending, `price` ascending and `name` ascending puts in-stock priced items first, places both unpriced items together at the end of the in-stock group ordered by `name` (4 before 3), and follows with out-of-stock items.

<!-- example shoplist -->

```cql
SELECT id FROM guide.listings
ORDER BY doc.inStock DESC, doc.price, doc.name;
```

```text
id
2
1
4
3
5
6
```

<!-- end -->

Rows equal in all sort fields come in ascending partition token, partition key and table clustering order. This tie-break stays the same in both directions, so pages never repeat or skip an unchanged row (for example, the three $25 books always return as `11, 22, 32`).

## Sort by key columns

Write a primary key column’s own name in `ORDER BY` to sort by it in CQL type order. For a clustering column, `ASC` is always ascending even when the table stores it descending. A key column can come **first** in `ORDER BY` only when partitions are named with `=` or `IN`; over the whole table without named partitions, starting with a key column is refused.

In [messages.cql](examples/messages.cql), each channel is a partition clustered by timestamp `sent`. Naming the channel partition lets the query find the two newest messages containing *sale*.

<!-- example messages.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.messages (
    channel text, sent timestamp, doc text, PRIMARY KEY (channel, sent)
);

CREATE CUSTOM INDEX IF NOT EXISTS by_message ON guide.messages (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {'text_paths':'text','index_analyzer':'english'};

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-01T09:00:00Z','{"text":"Spring sale starts today"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-01T11:30:00Z','{"text":"Trail map updated"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-02T08:15:00Z','{"text":"Weekend sale on packs"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-03T14:00:00Z','{"text":"Flash sale ends tonight"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('alerts','2025-05-04T07:00:00Z','{"text":"Sale notice for staff"}');
```

<!-- end -->

<!-- example channelmsg -->

```cql
SELECT sent FROM guide.messages
WHERE channel = 'news' AND doc.text : 'sale'
ORDER BY sent DESC LIMIT 2;
```

```text
sent
2025-05-03 14:00:00
2025-05-02 08:15:00
```

<!-- end -->

## Cost of multi-field sorts

The first field in `ORDER BY` drives the scan. When many rows share one first value, such as `inStock = true`, sorting by `doc.inStock DESC, doc.price` with no `WHERE` filter walks `price` within that group instead of reading every in-stock row.

If the query also has a `WHERE` filter, or puts a primary key column second, each page reads through matching rows that share the first value. Avoid adding a key column solely as a tie-breaker when the first field has few distinct values; Cassandra already breaks ties deterministically by token and key.

## Read a page

CQL `LIMIT` caps the entire result, while the driver’s `fetch_size` asks for one batch; see the [Python paging loop](11-drivers.md#python). Add `OFFSET N` after `LIMIT` to skip the first `N` rows (`ORDER BY doc.price LIMIT 5 OFFSET 2`). Keep reading while the driver returns a paging state, even after a short page, using the same statement and bound values. Treat the paging state as opaque and keep it on the server side of your application.

- **Limits by sort kind:** path sorts can page without a limit; text ranking needs `LIMIT` 1–1,000 and can page; vector searches need `LIMIT` 1–1,000 and return one page.
- **Byte-limited pages:** if an operator enables a per-page byte limit, a sorted page can stop early with fewer rows; follow the paging state to resume. When that byte limit is hit on an unpaged query, a query whose `LIMIT` is smaller than `fetch_size`, or a vector search, there is no next page and fewer rows can come back.
- **Changes while paging:** a later page can see concurrent writes. See [reference limits](12-reference.md#limits-and-defaults) for oversized paging states.

## Count matches

`SELECT count(*)` drops `ORDER BY` on document paths or `BM25 OF` and counts all matching rows, ignoring `LIMIT` and `max_expansions`. Counting with `ANN OF` is refused. There is no `GROUP BY` or `FACET` over document paths; count one value at a time or page through rows in your application (see [Shop with facet counts](07-recipes.md#shop-with-facet-counts)).

At `ONE` or `LOCAL_ONE` without a `LIMIT`, Cassandra can [count from the index](07-recipes.md#count-from-the-index). A bare `SELECT count(*) FROM guide.books` reads all rows; `WHERE expr(by_book, '{}')` counts all indexed documents from the index lists.

<!-- example countwalk -->

```cql
SELECT count(*) FROM guide.books
WHERE doc.tags = 'walk' LIMIT 2;
```

```text
count
11
```

<!-- end -->

To count titles containing either word in CQL, combine two `:` conditions with `OR` (or use `ORDER BY ... BM25 OF` with `'operator': 'OR'`).

<!-- example countwords -->

```cql
SELECT count(*) FROM guide.books
WHERE doc.title : 'river' OR doc.title : 'trails';
```

```text
count
3
```

<!-- end -->
