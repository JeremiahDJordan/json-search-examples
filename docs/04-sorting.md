# Sort and page

A `sort` object orders results by up to eight fields in the order written, by the score of a word search or by vector similarity. For field sorts, `1` requests ascending order and `-1` requests descending order. Without a sort, do not depend on a particular order.

<!-- example sort -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk"},"sort":{"price":1}}') LIMIT 5;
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

List up to eight fields in `sort`. Cassandra compares them in the order written, breaking ties in one field with the next. Here books sort by price ascending, then by title ascending, placing *Cloud Watching* (33) ahead of *Spring Blooms* (14) at $15.

<!-- example twosort -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"price":1,"title":1}}') LIMIT 5;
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

A text-score sort (`$search` or a path with a search string) and `$vector` cannot be combined with other sort fields.

## Missing values and ties

Ascending order runs from missing through null, numbers, strings, objects, arrays, UUIDs, object ids, booleans and dates. Descending reverses those groups. Objects tie with other objects and arrays tie with other arrays. Sort on a specific scalar path for a meaningful order. String sorting uses only the first 256 UTF-8 bytes.

For the first three books, the sale price is absent on 3, null on 1 and 15 on 2.

<!-- example ascending -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]}},"sort":{"sale":1}}');
```

```text
id
3
1
2
```

<!-- end -->

<!-- example descending -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]}},"sort":{"sale":-1}}');
```

```text
id
2
1
3
```

<!-- end -->

To place absent paths and `null` together at either end in either direction, pass an object with `order` (`"asc"`, the default, or `"desc"`) and `missing` (`"_first"` or `"_last"`). With `missing` set, absent fields and `null` share the same place (they tie with each other and let the next sort field decide), unlike the default where absent fields come first ascending and last descending with `null` next to them as a separate value. Other search engines default to missing values last in both directions. Providing a replacement value in place of a missing one is not supported.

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

Sorting with `inStock` descending, `price` ascending with `"missing": "_last"`, and `name` ascending puts in-stock priced items first, places both unpriced items at the end of the in-stock group ordered by name (4 before 3), and follows with out-of-stock items.

<!-- example shoplist -->

```cql
SELECT id FROM guide.listings
WHERE expr(by_listing, '{"sort":{"inStock":-1,"price":{"order":"asc","missing":"_last"},"name":1}}');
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

Rows equal in all sort fields come in ascending partition token, partition key and table clustering order. This tie-break stays the same in both directions, so pages never repeat or skip an unchanged row. You do not need to add a key column just for a stable order. These books all cost $25.

<!-- example ties -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"price":25},"sort":{"price":-1}}');
```

```text
id
11
22
32
```

<!-- end -->

## Sort by key columns

Prefix a primary key column name with `$key.` (such as `$key.id` or `$key.sent`) to sort by that column in the order of its CQL type. For a clustering column, `1` and `"asc"` are always ascending even when the table stores the column in descending clustering order. Because a key column always has a value, `"missing"` is refused on `$key.` fields.

A key column can come **first** in `sort` only when the query names its partitions with `=` or `IN`. Over the whole table without named partitions, a sort starting with a key column is refused.

In [messages.cql](examples/messages.cql), each channel is a partition clustered by timestamp `sent`.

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

Naming the channel partition lets the query find the two newest messages containing *sale* by sorting on `$key.sent` descending.

<!-- example channelmsg -->

```cql
SELECT sent FROM guide.messages WHERE channel = 'news'
AND expr(by_message, '{"filter":{"text":{"$match":"sale"}},"sort":{"$key.sent":-1}}') LIMIT 2;
```

```text
sent
2025-05-03 14:00:00
2025-05-02 08:15:00
```

<!-- end -->

## Cost of multi-field sorts

The first field in `sort` drives the scan. When many rows share the same first value (such as `{"status": 1, "created": -1}`), a sort by document fields without a filter walks the second field within that group instead of reading every tied row. With a filter, or with a key column second, each page goes through the matching rows that share the first value, so avoid adding a key column solely for tie-breaking when the first field has few distinct values.

## Read a page

CQL `LIMIT` caps the entire result. The driver's page size asks for a batch. With a size of two, the first query gives two rows, two more, then one. See the [Python paging loop](08-drivers.md#python). Continue while the driver supplies a paging state, even if a page is short. Use the same statement and values. Treat the state as opaque and keep it on the server side of your application.

If the operator sets `page_weight_fail_threshold`, a sorted page ends when the rows reach or exceed that byte limit. Follow the paging state to resume with the next row. With paging disabled, a `LIMIT` smaller than the page size, or a vector search, there is no next page. You can get fewer rows than requested even when more match.

A large primary key at the end of a page can make the paging state too large. For an error beginning `The query can't go on after this page`, change the page size to end on another row.

There is no offset or page number. A later read can see changes. A document that moves across the page boundary may appear twice or be missed. Restart for a fresh ordering.

Path sorts can page without a limit. Text ranking needs a limit of 1 to 1,000 and can page. Vector results need the same limit range and arrive in one page even with a smaller fetch size.

If you monitor range reads, `RoundTripsPerReadHistogram` excludes sorted JSON pages because Cassandra reads them out of token order.

## Count matches

Omit `sort` when counting. A path sort is accepted and leaves the total unchanged. Text and vector sorts are refused even with `LIMIT`. At `LOCAL_QUORUM` or higher, or with a `LIMIT` or path sort, a count reads all matching rows. At `ONE` or `LOCAL_ONE` without a sort or limit, Cassandra can [count from the index](07-recipes.md#count-from-the-index).

<!-- example countwalk -->

```cql
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk"}}') LIMIT 2;
```

```text
count
11
```

<!-- end -->

To count titles containing either word, use a [word filter](05-text.md) with `matchCriteria` set to `any`. For prefixes or typos, ranking may consider fewer matching words than `$match`, so a filter can count more hits.

<!-- example countwords -->

```cql
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":{"query":"river trails","matchCriteria":"any"}}}}');
```

```text
count
3
```

<!-- end -->
