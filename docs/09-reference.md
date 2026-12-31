# Expression reference

Use one `expr` per read. Bind a single UTF-8 text value. Extra CQL column filters are refused even with `ALLOW FILTERING`. A query may name partitions with `=` or `IN`, read a token range or scan the whole table. Sorted queries reject `GROUP BY`.

<!-- example example -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"v":1,"filter":{"_id":{"$in":[1,2,3]},"price":{"$lt":20}},"sort":{"price":1}}');
```

```text
id
1
2
```

<!-- end -->

## Grammar

Brackets mark optional parts. A vertical bar separates choices. Quote JSON names, include each once and omit unused commas.

```text
expression = { [v: 1], [filter: filter], [sort: order], [candidates: integer] }
filter     = { zero or more members }
member     = path: literal | path: { one or more tests }
           | paths: { $match: words | word-pattern }
           | paths: { $phrase: phrase }
           | $and: array of filters | $or: array of filters | $nor: array of filters | $not: filter
test       = operator: operand
order      = {} | { one to eight field-orders } | { text-path: string }
           | { $search: search } | { $vector: vector }
field-order = sort-field: 1 or -1
            | sort-field: { [order: "asc" or "desc"], [missing: "_first" or "_last"] }
sort-field = path | $key.column
words      = string | { query: string, [word options] }
word-pattern = { like: string, [escape: string] } | { regex: string }
phrase     = string | { query: string, [slop: integer] }
search     = { path: fields, query: string,
               [type: "best_fields_per_word" | "cross_fields" | "best_fields" | "most_fields"],
               [tie_breaker: number], [word options], [maxExpansions: integer] }
fields     = text-path | array of text-paths | object of text-paths and weights
word options = [matchCriteria: "all" or "any" | minimumShouldMatch: integer or "0%".."100%"],
               [prefix: boolean], [fuzzy: edits]
edits      = { [maxEdits: integer], [prefixLength: integer], [exactEdits: boolean] }
vector     = array of numbers | { $binary: base64 string }
```

Empty or omitted filters, empty conjunctions and empty `$nor` arrays accept every valid document. Empty disjunctions accept none. An empty or omitted sort leaves ordering to the CQL statement. Only a `$vector` sort allows `candidates`. Separate `$match` and `$phrase` paths with commas.

## Vector order in CQL

<!-- example ann.cql#1 -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, :expression)
ORDER BY embedding ANN OF :embedding LIMIT :rows_wanted
WITH ann_options = {'rerank_k': :k};
```

<!-- end -->

Bind a filter expression or `'{}'` to `:expression` and a vector matching the indexed column to `:embedding`. Omit JSON `sort` and `candidates`. Bind an integer from 1 to 1,000 to `:rows_wanted`. Bind an integer of at least `:rows_wanted` (up to the `sai_ann_rerank_k_max_value` guardrail, 4,000 by default) to `:k`, or `0` or less to turn reranking off.

Use a literal, a named marker or [a positional marker](06-vectors.md#choose-candidates) for the value of `rerank_k` (CQL `int`) or `use_pruning` (CQL `boolean`). Omit an option or leave its marker unset for automatic selection. A null value is invalid. Both vector forms return [one page](04-sorting.md#read-a-page) regardless of fetch size, read one replica, and return rows with equal scores in any order.

## Operators

| Name | Operand and effect |
|---|---|
| `$eq`, `$ne` | Literal equality or its inverse. A bare literal implies equality. |
| `$gt`, `$gte`, `$lt`, `$lte` | Strict or inclusive lower and upper bounds of the same ordered type. |
| `$in`, `$nin` | Array of alternatives. Match any or none. |
| `$all`, `$size` | Nonempty array of required values, or an exact nonnegative array length. |
| `$elemMatch` | Range (`$gt`, `$gte`, `$lt`, `$lte`, one or two bounds of the same type) or a single `$eq` or `$in` on an array element (matches arrays only). Negation matches all other documents. |
| `$exists` | Boolean. Null counts as present. |
| `$and`, `$or`, `$nor`, `$not` | All filters, any filter, none of the filters, or one inverted filter. Negation matches every document the inner filter does not, including missing paths, nulls and other types (also around ranges). |
| `$like`, `$escape` | Whole-string wildcard pattern and optional one-character escape. Works under `$not` and `$nor`. |
| `$regexp` | Whole-string regular expression (or direct string array element). Case-sensitive (`.*text.*` for a part, `.*` for any string including `""`). Works under `$not` and `$nor`. |
| `$fuzzy` | Whole string, or an object with `value` and optional edit settings (`maxEdits`, `prefixLength`, `exactEdits`). Works under `$not` and `$nor`. |
| `$match` | Analyzed words (defaults to all) or a word pattern (`like` with optional `escape`, or `regex`; `"%"` and `".*"` match any indexed word). Must be the only operator in its object. Under `$not` or `$nor`, also matches documents without text at the path. |
| `$phrase` | Analyzed words in order at one of the listed paths, with optional `slop` (0–100). Must be the only operator in its object. Under `$not` or `$nor`, also matches documents without text at the path. |
| `$search` | Sort by word score. Defaults to any. |
| `$vector` | Sort by similarity to the supplied vector. |

See [worked filters](03-filters.md), [all index options and defaults](02-index.md#choose-options) and [ranking examples](05-text.md).

## Special fields

- `_id` requires a one-column partition key without clustering columns. Use numbers for numeric keys, booleans for boolean keys, strings for text, ASCII, inet, date and time, hex strings starting with `0x` for blobs, strings or `$uuid` for UUIDs, and **`{"$date":1000}`** for a timestamp one second after the epoch.
- Test `_id` for equality, membership or existence. Ranges require text, ASCII, numeric, boolean or timestamp keys. No null, subpath, array test, `$elemMatch`, pattern or sort.
- At the document root, `$vector`, `$vectorize` and `$lexical` allow only existence checks. A document member named `$vector` does not populate the vector column.
- Single-member extended values include `$date` (integer milliseconds), `$uuid` (hyphenated UUID) and `$objectId` (24 hex digits). Each is a [type of its own](03-filters.md#dates-uuids-and-object-ids), distinct from strings. A `$binary` literal is refused in filters. In a `$vector` sort it holds the [query vector](06-vectors.md#put-the-vector-in-json).
- `$key.<column>` in `sort` orders by a primary key column in CQL type order (`1` and `"asc"` are always ascending for clustering columns, even when stored descending). It can come first only when partitions are named with `=` or `IN`, and refuses `missing`.

## Analyzers

`index_analyzer` and `query_analyzer` apply to all `text_paths`. Set a path’s own analyzer with a dot and the path name, such as `'index_analyzer.tags': 'whitespace'`, `'query_analyzer.body': 'english'` or `'index_analyzer.attributes.*': 'english'`. The path must be in `text_paths`. A path with its own `index_analyzer` uses it for queries too unless it also sets its own `query_analyzer`, and does not inherit the index-wide `query_analyzer`. A member listed by itself beside a wildcard path such as `attributes.*` gets its own field and analyzer. A collecting path (`sources.<path>`) uses its own analyzer on the collected values, and a collecting path with one source gives that text a second analyzer. All `text_paths` can also be sorted and compared as whole values.

When one `$match` or `$search` spans paths with different query analyzers, Cassandra cuts the query with each path’s analyzer. Under `matchCriteria: "all"`, a document needs each word on at least one path in that path’s analyzed form. A word that one path’s analyzer leaves out, such as a stop word, is not required unless that analyzer leaves out every word of the query.

Built-ins include `standard`, `simple`, `whitespace`, `stop`, `lowercase`, `keyword`, `english`, `french`, `german` and `cjk`. A custom JSON string accepts `tokenizer`, `filters` and `charFilters`. For lowercase words without accents use `{"tokenizer":{"name":"standard"},"filters":[{"name":"lowercase"},{"name":"asciifolding"}]}`.

## Limits and defaults

| Area | Limit in this build |
|---|---|
| New document | 4,000,000 UTF-8 bytes, 16 nested containers including root, 2,000 object members overall, 1,000 elements per array, 10,000 indexed values, 100,000 parsed values, 1,000,000 distinct words and pattern pieces (32,000,000 bytes). Collecting paths count their words again toward the word and byte limits, and lower the 20,000-byte unchecked size threshold used with custom analyzers or wildcard text paths. |
| Paths and numbers | Document path up to 1,000 characters, number up to 100 characters and representable as a signed 64-bit integer or finite double |
| Expression | 65,501 bytes, version 1, 64 field operators, 256 filter objects, 16 nested logical groups, 1,000 values per list |
| Index | 64 analyzed fields including extra fields for typing. A path in `text_paths` (and in `typing_paths`, `phrase_paths` or per-path analyzer options for it) may end in `.*` to index all direct members of an object in one field; `pattern_paths` refuses wildcards, and `*` alone or mid-path wildcards are refused. By default all `text_paths` except collecting paths keep word positions for `$phrase`; `phrase_paths` names the exact subset of `text_paths` that keep them (or `''` for none), and refuses paths not in `text_paths`, repeated paths and invalid wildcards. `sources.<path>` collects values from listed paths (including `.*` wildcards) into one path in `text_paths`, which counts toward the 64-field limit, cannot end in `.*`, cannot be a source itself and cannot be in `typing_paths`. Inside `sources.<path>`, a wildcard cannot stand for a member listed alongside it or for a sibling collecting path. If a document has a member with the same name as a collecting path, value tests compare that member while text searches read only its sources. |
| Sort | Up to 8 fields (document paths or `$key.<column>`) in written order, first 256 UTF-8 bytes of strings. Long form accepts `order` (`"asc"` default or `"desc"`) and `missing` (`"_first"` or `"_last"`, grouping absent, `null`, objects and arrays together; refused on `$key.<column>`; no fallback value). Default ascending order is missing, null, numbers, strings, objects, arrays, UUIDs, object ids, booleans, dates. Ties break stably by ascending token, partition key and clustering order. A sort starting with `$key.<column>` requires named partitions (`=` or `IN`). Text-score (`$search` or path string) and `$vector` sorts cannot have other fields and require CQL LIMIT 1–1,000. JSON `candidates` defaults to automatic and accepts LIMIT through 1,000. CQL `rerank_k` defaults to automatic, accepts 0 or less to turn reranking off, or at least LIMIT up to `sai_ann_rerank_k_max_value` (default 4,000). |
| Text | 1–16 paths, weights 0.01–100 (default 1), 512 analyzed words, 1,024 bytes per analyzed word. By default (`"type": "best_fields_per_word"`), `$search` over several paths counts each word at its best path using per-path rarity (members of a wildcard path count as one path); `"cross_fields"` uses the largest of a word’s counts across all searched paths. Both accept `"tie_breaker"` from 0 (default) to 1 to add that share of what the word’s other paths would add. `"most_fields"` counts all paths of a word in full and refuses `tie_breaker`, `matchCriteria: "all"` and any `minimumShouldMatch` above 1. `"best_fields"` gives a document the score of the one path where its words together add the most (requiring all words or `minimumShouldMatch` words on that path), refuses `tie_breaker`, and matches the default for one path or one word. For a wildcard text path, queries must name one member (never `*`), scores use the combined length of all members unless a member is named separately in `text_paths`, a word and its member name together take at most 1,024 bytes in the index, and a word pattern (other than `like: "%"` or `regex: ".*"`) or fuzzy search accepts a member name of up to 499 bytes. On a collecting path, phrases never cross between values or sources, and numbers (as written), booleans, ISO 8601 dates, UUIDs and object ids are indexed alongside strings. Phrase slop 0–100; `$phrase` uses stored word positions when the path keeps them and the phrase plus slop spans fewer than 256 places, and checks documents otherwise. Cassandra skips longer words and [warns on write](05-text.md). Queries reject them. |
| Word options | `matchCriteria` (`"all"` default in `$match`, `"any"` default in `$search`) or `minimumShouldMatch` (positive integer or `"0%"` to `"100%"` rounded down, always at least 1 and at most the analyzed word count; repeated query words count each time; analyzer-dropped words do not count unless no other word is left; refused beside `matchCriteria`). Prefix and fuzzy off by default. A final prefix after a longer word needs two characters, a query of one letter is a prefix. Enable fuzzy with an object (`{}` for defaults). Edits 1 or 2 (default 2), protected prefix 0–20 (default 1). By default words under 3 characters allow 0 edits and words of 3–5 allow at most 1; `exactEdits` (boolean, default `false`, also in `$fuzzy`) lets short words use up to `maxEdits` edits while keeping at least one character of both words. |
| `maxExpansions` | Only in `$search` with fuzzy or prefix enabled. Fuzzy 1–200 (default 50), prefix 1–1,000 (default 200). Defaults can shrink to fit 8,000 word and field combinations. |
| String patterns | Up to 1,000 characters for `$like`, `$regexp` and `$match` word patterns (`like` and `regex`), and 1–64 for whole-value fuzzy. Empty or percent-only `$like`, empty `$match` `like` patterns, `(?` groups, backreferences and overly complex patterns are refused. `$regexp` matches a whole string or direct string array element (case-sensitive, `""` matches empty strings, `.*` matches every string, `pattern_paths` helps for three consecutive fixed characters or a two-character suffix, and `$regex` is refused with a hint). A `$match` pattern of `like: "%"` or `regex: ".*"` finds texts with any indexed word. `regex` matches one whole analyzed word (see [pattern matching](05-text.md#match-a-pattern)) and is refused in `$search`. |
| Clustered tables | Static columns are allowed on the table and can be selected (not filtered on); a partition with only a static row has no document. Queries cannot use `DISTINCT`, `GROUP BY`, `PER PARTITION LIMIT`, clustering column restrictions or `_id`. |

## Permissions and index builds

In addition to `SELECT`, a masked document column requires `SELECT_MASKED` or `UNMASK` on the table for every `expr` read, even when selecting only IDs. Restricting a masked partition key, including through `_id`, sorting by a masked key column or ranking by a masked vector requires the same permission. Otherwise Cassandra denies the read. Pages of a sorted query need `UNMASK` if the document or a primary key column is masked. Without it, a query with a `LIMIT` up to 1,000 returns its rows in one page, and one that needs pages is refused.

Validate old JSON before building. Invalid rows can remain unreadable through the index. Wait for schema agreement and the build on every node before [switching indexes](02-index.md#choose-options). Too few ready replicas for the chosen consistency can cause a read failure with reason 503 (`INDEX_BUILD_IN_PROGRESS`) or 6 (`INDEX_NOT_AVAILABLE`). Vector queries also need a ready vector SAI or can fail with reason 6.

When importing SSTables, `nodetool import --require-index-components` (or `-ri`) requires a complete set of files for each JSON index on the table. If you see `Missing JSON index to import for index`, include the missing files with the SSTable before retrying.

## Consistency and changes

Set ONE, LOCAL_ONE, QUORUM, LOCAL_QUORUM or ALL in the driver. With three local replicas, LOCAL_QUORUM reads and writes overlap on at least one. ONE can see older data. Sorted queries naming partitions reject SERIAL and LOCAL_SERIAL. An unsorted single-partition read accepts them. Table-wide reads without vector order can accept them without providing linearizability.

Vector searches (`ORDER BY ... ANN OF` and `$vector`) are an exception. They read one replica (`ONE` or `LOCAL_ONE`). A higher level such as `LOCAL_QUORUM` is lowered to one replica with a warning to the client, and `SERIAL` and `LOCAL_SERIAL` are refused. When a replica fails, another one is asked. Right after a write, a vector search can still miss the change, because it asks only one replica, which may not have it yet. A read by key at `LOCAL_QUORUM` shows it.

`SELECT count(*)` with only `expr(...)` can [count from the index](07-recipes.md#count-from-the-index) at `ONE` and `LOCAL_ONE` (one replica per token range). Set `-Dcassandra.index.json.count_from_lists=false` to turn index counting off (it is on by default). Per-index metrics `CountedFromLists` and `CountedByReading` record the two paths, and query tracing shows why a count read rows.

Edits replace the text cell. Reads recheck candidates. A deleted or expired document stops matching. Expiring only the vector removes it from vector rankings. On clustered tables, a batch deleting a range or partition and writing inside it needs a later timestamp on the write.

Reserve ID 37. These results follow the five reads in order.

<!-- example changes.cql -->

```cql
INSERT INTO guide.books (id,doc) VALUES (37,'{"title":"Trial Copy"}');
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Trial Copy"}}');
UPDATE guide.books SET doc = '{"title":"Revised Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Trial Copy"}}');
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Revised Copy"}}');
DELETE doc FROM guide.books WHERE id = 37;
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"_id":37}}');
UPDATE guide.books USING TTL 2 SET doc = '{"title":"Loan Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Loan Copy"}}');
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

Wait three seconds and run the last check.

<!-- example expired.cql -->

```cql
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Loan Copy"}}');
DELETE FROM guide.books WHERE id = 37;
```

```text
No rows
```

<!-- end -->

## Diagnose a refusal

See the [statements](examples/queries.cql) and [overload and cost errors](08-drivers.md#handle-overload).

<!-- example errors -->

| Server message | What to do |
|---|---|
| `A sort by text score cannot have other fields, at path 'sort'` | Choose one order or combine results in the application. |
| `This release does not support aggregations, at path 'aggs'` | Use CQL count(*) with a filter for each bucket. |
| `No index analyzes the path 'tags', at path 'filter.tags.$match'` | Search an analyzed path or recreate the index with it in text_paths. |
| `Invalid document in column doc: Member name that starts with $ at the root` | Rename that field before writing. |
| `A sort by the score of a text needs a LIMIT of at most 1000 rows. It can't be used with COUNT(*) or another aggregate, which reads all rows whatever the LIMIT of the query is` | Add LIMIT to the SELECT. Use a filter alone to count. |
| `SAI based ORDER BY clause requires a LIMIT that is not greater than 1000. LIMIT was NO LIMIT` | Set a CQL LIMIT from 1 to 1,000. |
| `Invalid rerank_k value 2 greater than 0 and less than limit 3` | Set rerank_k to at least LIMIT, 0 or less to turn reranking off, or leave it unset. |
| `The query has two orders: "sort" in the expression, and ORDER BY` | Remove sort from the expression when using ORDER BY embedding ANN OF. |
| `$vector has 2 numbers, but the vectors in column embedding have 3` | Check the embedding model and dimension. |
| `The query has a LIMIT of 3 and needs at least as many candidates, not 2` | Raise candidates to LIMIT or omit candidates. |
| `Duplicate member name, at path 'filter.tags'` | Use an explicit $and for two tests of one path. |
| `Top-K queries can not be run with aggregation` | Count the filter alone. Vector search only returns a bounded list. |
| `Unknown operator, at path 'filter.title.$not'` | Move $not outside the path. |
| `Unknown version, the only one is 1, at path 'v'` | Omit v or send 1. |
| `The pattern must have a character other than %, at path 'filter.title.$like'` | Supply at least one literal character. |
| `None of "best_fields_per_word", "cross_fields", "best_fields", "most_fields", at path 'sort.$search.type'` | Use best_fields_per_word, cross_fields, best_fields or most_fields, or omit type. |
| `Unknown operator, use $regexp, which matches the whole string (.*text.* for a part), at path 'filter.title.$regex'` | Use `$regexp` for a whole string (`.*text.*` for a part), or `$match` with `regex` for a single word. |

<!-- end -->

For `$regexp` and `$match` with `regex`, Cassandra also refuses patterns longer than 1,000 characters, `(?` groups, backreferences, invalid or overly complex regular expressions, `$regexp` on `_id` or inside `$elemMatch`, and `regex` inside `$search` or beside `query` or `like`.

For `$search` and `$match` options, Cassandra refuses `minimumShouldMatch` beside `matchCriteria`, invalid `minimumShouldMatch` values (must be an integer of 1 or more or `"0%"` to `"100%"`), `tie_breaker` outside 0 to 1 or not a number, `tie_breaker` with `"most_fields"` or `"best_fields"`, `"matchCriteria": "all"` or `minimumShouldMatch` above 1 with `"most_fields"`, and `type` or `tie_breaker` inside `$match`.

Unsupported features include explicit score boosts, replacement values for missing sort fields, offsets, `after` and expression-level consistency. See [paging](04-sorting.md), [client-side fusion](06-vectors.md) and [facet counts](07-recipes.md).
