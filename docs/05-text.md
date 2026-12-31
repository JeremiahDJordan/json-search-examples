# Search for words

An analyzer splits text into searchable words. `index_analyzer` and `query_analyzer` apply to all [text paths](02-index.md#choose-options) by default, and individual paths can set their own (`index_analyzer.tags`). The default `standard` splits and lowercases text. The catalog uses `english`, which drops common stop words and stems words to a shared root so *TRAIL* finds *Trails*. Every path in `text_paths` can also be sorted and compared as a whole value. See [analyzers](12-reference.md#analyzers).

<!-- example stem -->

```cql
SELECT id FROM guide.books
WHERE doc.title : 'TRAIL' ORDER BY doc.price;
```

```text
id
1
2
```

<!-- end -->

Check write warnings for `over the max term size`. Words longer than 1,024 UTF-8 bytes after analysis are skipped on write and rejected in queries.

## Filter by words

Use `:` to require words while keeping another order, such as price. By default **all** analyzed words must appear, in any order (`doc.title : 'trails river'` finds book 1). A parenthesized list of paths lets words appear in different fields, with each path using its own analyzer. A word dropped by one analyzer, such as a stop word, is not required unless every word is dropped. Wrap `:` in `NOT (...)` to exclude matching documents, including rows that omit the path. Word searches also look inside arrays of objects.

<!-- example match -->

```cql
SELECT id FROM guide.books
WHERE (doc.title, doc.summary) : 'river walk';
```

```text
id
1
```

<!-- end -->

On [guide.items](02-index.md#choose-options), `title` uses `english` and `tags` uses `whitespace`. Searching both for `the run trail-10` drops `the`, stems `run` to match *Running Shoes* and keeps `trail-10` intact.

<!-- example mixedanalyzers -->

```cql
SELECT id FROM guide.items
WHERE (doc.title, doc.tags) : 'the run trail-10';
```

```text
id
1
```

<!-- end -->

For any word in a filter, combine `:` conditions with `OR`. For dynamic “any word” or “n of m words” filters, use [`expr`](09-opensearch.md).

## Match a phrase

Put double quotes inside the string after `:` to require analyzed words in order on one path (`doc.title : '"river trails"'` finds book 1) or across `(a, b) :`, where the full phrase must appear in one listed path.

Append `~N` (`0` to `100`) to set **slop**, the number of word positions terms may move. A slop of `1` allows one extra word between two phrase words, and `2` swaps adjacent words. Phrases never cross array elements. Book 13’s summary is *Choose a safe winter route*.

<!-- example phraseslop -->

```cql
SELECT id FROM guide.books WHERE doc.summary : '"safe route"~1';
```

```text
id
13
```

<!-- end -->

Under an analyzer that drops stop words (such as `english`), a stop word **between** two words leaves a one-position gap, while a leading or trailing stop word disappears completely. That means `'"in ten minutes"'` also matches *Ten Minutes in Paris*. If exact phrases must keep stop words, index that path with `standard`, either as its own analyzer or through a collecting path listed in `phrase_paths`.

By default, every path in `text_paths` except collecting paths stores word positions. When a path stores positions, phrases are resolved from the index, also inside `NOT`.

Set `phrase_paths` to choose the exact paths that keep positions, or `''` for none; see [posts.cql](examples/posts.cql), where only `title` keeps positions. Without stored positions, or when the distance from the first to the last word of the phrase plus slop is 256 or more, Cassandra reads candidate documents. Inside `NOT`, it reads every document that the other conditions let through. CQL `BM25 OF` reads text as words and has no phrase ranking; to rank by a phrase, use OpenSearch `match_phrase` or `multi_match` of type `phrase` in [`expr`](09-opensearch.md).

## Rank results

Use `ORDER BY ... BM25 OF` with a `LIMIT` up to 1,000 to rank hits by **BM25**, a relevance score that favors rarer words and shorter fields. Select `score()` to return each row’s score (compare scores only within one query, as exact values shift with reloads and compaction).

> **Important:** CQL `BM25 OF` requires **all** words by default (`'operator': 'AND'`). Pass `WITH bm25_options = {'operator': 'OR'}` to match **any** word.

<!-- example words -->

```cql
SELECT id, score() FROM guide.books
ORDER BY doc.title BM25 OF 'river trails' LIMIT 5
WITH bm25_options = {'operator': 'OR'};
```

```text
id | score
1 | 1.9861836433410645
2 | 0.9930918216705322
3 | 0.9930918216705322
```

<!-- end -->

List multiple paths in parentheses and append `^weight` (default `1`) to boost a field. Omit `bm25_options` to require all words (`ORDER BY (doc.title, doc.summary) BM25 OF 'walk river' LIMIT 5` returns book 1). Ranking over several fields of one JSON document needs no table option; `allow_multi_column_bm25` is only for ranking over several table columns.

<!-- example weighted -->

```cql
SELECT id FROM guide.books
ORDER BY (doc.title^3, doc.summary) BM25 OF 'walk birds' LIMIT 5
WITH bm25_options = {'operator': 'OR'};
```

```text
id
35
23
3
1
2
```

<!-- end -->

To require part of the query, set `minimum_should_match` to a positive integer or a percentage from `"1%"` to `"100%"` (`0` and `"0%"` are refused). Percentages round down to at least 1 word, and a count above the number of words matches nothing.

Every typed word counts, repetitions too: `'new york new jersey'` at `'75%'` needs three of its four words, so a text with *new* and *york* matches and one with only *york* and *jersey* doesn't. Terms that an analyzer puts at one position, such as synonyms, are one word. BM25 over ordinary columns counts the same way. On `guide.items`, `"75%"` requires three of four words and matches *Trail Socks*.

<!-- example minwords -->

```cql
SELECT id FROM guide.items
ORDER BY (doc.title, doc.tags) BM25 OF 'warm merino trail socks' LIMIT 5
WITH bm25_options = {'minimum_should_match': '75%'};
```

```text
id
2
```

<!-- end -->

## Complete the last word

Set `'prefix': 'true'` in `bm25_options` to treat the final word as a prefix. `typing_paths` keeps unstemmed lowercase words for prefixes; when searching several paths, paths in `typing_paths` match the unfinished word against their typing field while other paths match against their normal analyzed words. `'prefix': 'true'` combines with `'fuzziness'` so earlier words allow typing mistakes while the last word matches as a prefix. For prefix matching as a filter without ranking, use OpenSearch `match_bool_prefix` in [`expr`](09-opensearch.md).

<!-- example prefix -->

```cql
SELECT id FROM guide.books
ORDER BY doc.title BM25 OF 'river tr' LIMIT 5
WITH bm25_options = {'prefix': 'true'};
```

```text
id
1
```

<!-- end -->

## Allow typing mistakes

In `bm25_options`, enable fuzzy matching with these options:

- `'fuzziness'`: `'AUTO'` allows 0 edits under 3 letters, 1 under 6 and 2 on longer words; an explicit `0`, `1` or `2` applies to short words too while keeping at least one character unchanged. Words over 64 letters are searched without typing errors.
- `'prefix_length'`: leading characters that must match exactly (`0` by default, up to `20`).
- `'max_expansions'`: cap on expanded terms (`1`–`200`, default `50`). Smaller caps can omit matches; check client warnings.

<!-- example fuzzy -->

```cql
SELECT id FROM guide.books
ORDER BY (doc.title, doc.summary) BM25 OF 'rivver' LIMIT 5
WITH bm25_options = {'fuzziness': 1, 'prefix_length': 1, 'max_expansions': 20};
```

```text
id
1
3
```

<!-- end -->

In filters, `FUZZY` matches a whole string or string array element as written, and `TOKEN_FUZZY` matches one normalized word without stemming. Both take optional `~0`, `~1` or `~2` (default `2`, including on short strings) and refuse inputs over 64 characters. For multi-word fuzzy filters, use OpenSearch `match` in [`expr`](09-opensearch.md).

<!-- example strings -->

```cql
SELECT id FROM guide.books
WHERE doc.title FUZZY 'Rivver Trails' ~1;
```

```text
id
1
```

<!-- end -->

<!-- example tokenfuzzy -->

```cql
SELECT id FROM guide.books
WHERE doc.title TOKEN_FUZZY 'rivre' ~1 ORDER BY doc.price;
```

```text
id
1
3
```

<!-- end -->

## How several paths are scored

Set `'type'` in `bm25_options` to choose how paths combine. `'tie_breaker'` (`0` by default, up to `1`) adds that share of each word’s other paths under `best_fields_per_word` or `cross_fields`, and adds that share of the other matching paths under `best_fields`. `bm25_options` refuses `tie_breaker` with `most_fields`.

| Type | How paths combine | When to use it |
|---|---|---|
| `best_fields_per_word` (default) | Best path per word, using per-path word rarity. | Fields with different roles, such as title and summary. |
| `cross_fields` | Best path per word, sharing the largest rarity count across paths. | Parts of one thing, such as first and last name. |
| `best_fields` | Best matching path plus `tie_breaker` times the other matching paths; each path checks all or `minimum_should_match` words under its own analyzer. | Words that should match together in one field. |
| `most_fields` | Sum of all matching paths, with per-path rarity; each path checks all or `minimum_should_match` words under its own analyzer. | One text indexed with two analyzers. |

With `best_fields` and `most_fields`, each path needs the required words by itself, split by its own query analyzer, so the paths can use different analyzers. Both accept all words (`'operator': 'AND'`) and `minimum_should_match`.

In [people.cql](examples/people.cql), *Smith* appears five times in `last` and once in `first` (row 2 *Smith Clark*), so per-path rarity ranks row 2 ahead of row 1 (*Robin Smith*). `cross_fields` shares the larger count across both paths and puts *Robin Smith* first.

<!-- example crossfields -->

```cql
SELECT id FROM guide.people
ORDER BY (doc.first, doc.last) BM25 OF 'robin smith' LIMIT 2
WITH bm25_options = {'operator': 'OR', 'type': 'cross_fields'};
```

```text
id
1
3
```

<!-- end -->

In `guide.books`, book 7 splits *read* and *map* across `summary` and `title`, while book 17 has both in `summary`. `best_fields` keeps only book 17.

<!-- example bestfields -->

```cql
SELECT id FROM guide.books
ORDER BY (doc.title, doc.summary) BM25 OF 'read map' LIMIT 5
WITH bm25_options = {'type': 'best_fields'};
```

```text
id
17
```

<!-- end -->

In [articles.cql](examples/articles.cql), `title` uses `english` and `exact` collects `title` with `standard`. `most_fields` sums both paths, placing *Running on the steep rocky mountain trail* (2) ahead of *Run* (1).

<!-- example mostfields -->

```cql
SELECT id FROM guide.articles
ORDER BY (doc.title, doc.exact) BM25 OF 'running' LIMIT 2
WITH bm25_options = {'type': 'most_fields'};
```

```text
id
2
1
```

<!-- end -->

## Search object members

Put a trailing wildcard such as `attributes.*` in `text_paths` to index every direct string and string-array member of an object in one analyzed field. In queries, name one concrete member (never `attributes.*`). All members share one combined length and rarity unless a member is listed separately in `text_paths`.

<!-- example attrs.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.specs (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_spec ON guide.specs (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'attributes.*',
    'index_analyzer':'english'
};

INSERT INTO guide.specs (id,doc) VALUES
(1,'{"attributes":{"fabric":"waterproof mesh","sole":"rubber"}}');

INSERT INTO guide.specs (id,doc) VALUES
(2,'{"attributes":{"yarn":"merino wool","weight":"light"}}');

INSERT INTO guide.specs (id,doc) VALUES
(3,'{"attributes":{"shell":"waterproof nylon","seams":"taped"}}');
```

<!-- end -->

<!-- example attrmatch -->

```cql
SELECT id FROM guide.specs WHERE doc.attributes.shell : 'waterproof';
```

```text
id
3
```

<!-- end -->

## Collect several paths

A path in `text_paths` with `sources.<path>` collects values from other paths into one analyzed field; a single source gives that text a second analyzer. It indexes strings, numbers as written, booleans, ISO 8601 UTC dates, UUIDs, object ids and one-level arrays of them, and phrases never cross values or sources. It duplicates its sources’ words in the index, and whole-value filters on a same-named document member still read that member directly. See [reference limits](12-reference.md#limits-and-defaults) for collecting path restrictions.

<!-- example collect.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.notes (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_note ON guide.notes (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,all',
    'sources.all':'title,body,tags,attributes.*',
    'index_analyzer':'english'
};

INSERT INTO guide.notes (id,doc) VALUES
(1,'{"title":"River Camp","body":"Dry shelter near the ford","tags":["walk","camp"],"attributes":{"gear":"tarp"}}');

INSERT INTO guide.notes (id,doc) VALUES
(2,'{"title":"Ridge Camp","body":"Windy ledge above timberline","tags":["camp"],"attributes":{"gear":"bivy"}}');

INSERT INTO guide.notes (id,doc) VALUES
(3,'{"title":"Trail Guide","body":"Check water crossings","tags":["walk"],"attributes":{"season":"spring"}}');
```

<!-- end -->

<!-- example collectmatch -->

```cql
SELECT id FROM guide.notes WHERE doc.all : 'river tarp';
```

```text
id
1
```

<!-- end -->

## Match a pattern

| Operator | Matches | Letters |
|---|---|---|
| `LIKE` / `NOT LIKE` | Whole string or array element (`%`, `_`, optional `ESCAPE`) | Case-sensitive, as written |
| `REGEX` / `RLIKE` | Whole string or array element | Case-sensitive, as written |
| `TOKEN_LIKE` | One analyzed word (`%`, `_`, optional `ESCAPE`) | Literal letters normalized by the analyzer |
| `TOKEN_REGEX` / `TOKEN_RLIKE` | One analyzed word | As written against indexed words |

Prefer a literal start. For leading wildcards in `LIKE` and `REGEX`, `pattern_paths` helps patterns with three fixed characters in a row, or a two-character suffix (where an end-of-string marker makes the third character). Add `ESCAPE '!'` to match literal `%` or `_` (`doc.code LIKE 'A!_50!%' ESCAPE '!'` finds book 4). `TOKEN_LIKE` and `TOKEN_REGEX` scan all words at the path when there is no fixed start; `TOKEN_LIKE '%'` and `TOKEN_REGEX '.*'` match documents with at least one indexed word.

For case-insensitive pattern matching, use character classes (`doc.title REGEX '.*[Pp][Ii][Ee]'`), `TOKEN_LIKE` on a text path, or a lowercase copy in the document.

<!-- example like -->

```cql
SELECT id FROM guide.books
WHERE doc.title LIKE '%Tra_ls' ORDER BY doc.price;
```

```text
id
1
2
```

<!-- end -->

<!-- example wordlike -->

```cql
SELECT id FROM guide.books
WHERE doc.summary TOKEN_LIKE '%light%' ORDER BY doc.price;
```

```text
id
23
5
34
```

<!-- end -->

`REGEX` matches the whole string (`.*text.*` for a part, `.*` for any string including `""`). Supported syntax includes `.`, `?`, `*`, `+`, `{n,m}`, `|`, `( )`, `[ ]`, `[^ ]`, `\d`, `\w`, `\s`, `\D`, `\W`, `\S`, `\` escapes and `"..."` literals. Characters such as `^`, `$`, `@`, `#`, `&`, `~`, `<` and `>` are literal. Groups starting with `(?`, backreferences and lazy quantifiers are refused; see [reference limits](12-reference.md#limits-and-defaults) for length limits.

<!-- example wholeregexp -->

```cql
SELECT id FROM guide.books
WHERE doc.code REGEX '[A-Z]_[0-9]{2}%';
```

```text
id
4
```

<!-- end -->

<!-- example wordregex -->

```cql
SELECT id FROM guide.books
WHERE doc.title TOKEN_REGEX 'tra(il|ck)' ORDER BY doc.price;
```

```text
id
1
2
10
```

<!-- end -->

Both `TOKEN_LIKE` and `TOKEN_REGEX` see the words stored in the index. Under a stemming analyzer such as `english`, `doc.body TOKEN_LIKE '%unn%'` does not find *running* because the index stores `run`. Index the text with `standard` too, for example through a collecting path, if you need patterns over full words. `typing_paths` does not apply to word patterns.
