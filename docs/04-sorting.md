# Sort and page

Use one member in `sort`. A numeric 1 requests ascending order. Use -1 for descending. A string requests a ranked word search. Without a sort, do not depend on a particular order.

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

Equal values use ascending partition token, then partition key, then the table’s clustering order. This tie-break stays the same in both directions. These books all cost $25.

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
