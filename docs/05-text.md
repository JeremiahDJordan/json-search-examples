# Search for words

`index_analyzer` and `query_analyzer` apply to all [text paths](02-index.md#choose-options) by default, and individual paths can set their own with a dot and the path name, such as `index_analyzer.tags`. The default `standard` splits and lowercases text. The catalog uses `english`, which removes common words and reduces related forms to a stem. Here *TRAIL* finds both titles containing *Trails*. Every path in `text_paths` can also be sorted and compared as a whole value. See [analyzer choices](09-reference.md#analyzers).

<!-- example stem -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":"TRAIL"}},"sort":{"price":1}}');
```

```text
id
1
2
```

<!-- end -->

Check write warnings for `over the max term size`. If a word from `text_paths` exceeds 1,024 UTF-8 bytes after analysis, Cassandra stores the document and indexes the other words. The long word is missing from word searches. This can happen with the `keyword` analyzer, which treats a whole string as one word.

## Filter or rank

Use `$match` to require words while keeping another order, such as price. By default **all** analyzed words must occur. A comma-separated list lets words occur in different fields. Book 1 has *river* in its title and *walk* in its summary.

<!-- example match -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title,summary":{"$match":"river walk"}}}');
```

```text
id
1
```

<!-- end -->

There is no phrase operator. Word order and adjacency are not required. Reversing the words still finds *River Trails*.

<!-- example phrase -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":"trails river"}}}');
```

```text
id
1
```

<!-- end -->

Wrap `$match` in `$not` or `$nor` to exclude documents with those words. Negated word filters also return documents that omit the path or have no string there. See [negation](03-filters.md#missing-null-and-negation).

<!-- example negative -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]},"$not":{"title":{"$match":"river"}}}}');
```

```text
id
2
```

<!-- end -->

For best matches first, put the words in `sort`. By default **any** word can match. Always give a limit up to 1,000.

<!-- example words -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"title":"river trails"}}') LIMIT 5;
```

```text
id
1
2
3
```

<!-- end -->

The title containing both words comes first. BM25, the ranking formula, favors rarer words and shorter fields. Each repetition adds less. Cassandra takes each word’s best score across the fields and sums those scores. Rankings can change as the catalog grows.

## Search several fields

Use `$search` with a path string, an array of paths or a map from paths to weights. Weights default to 1. A weight of 3 multiplies that field’s contribution by three. It does not require a title match.

<!-- example weighted -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":{"title":3,"summary":1},"query":"walk birds"}}}') LIMIT 5;
```

```text
id
23
3
35
1
2
```

<!-- end -->

Set `matchCriteria` to `all` to require every analyzed word. Both `$match` and `$search` also accept `any`. If analysis removes every word, nothing matches.

<!-- example allwords -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":["title","summary"],"query":"walk river","matchCriteria":"all"}}}') LIMIT 5;
```

```text
id
1
```

<!-- end -->

A single `$match` or `$search` can span paths with different analyzers. Cassandra cuts the query text with each path’s analyzer. With `all` words, a document needs each word of the query on at least one of the paths in the form produced by that path’s analyzer. If one path’s analyzer leaves out a word, such as a stop word in `english`, that word is not required for `all` words unless that analyzer leaves out every word of the query.

On the [items table](02-index.md#choose-options), `title` uses `english` and `tags` uses `whitespace`. Searching both for `the run trail-10` drops the stop word `the`, stems `run` to match *Running Shoes* in `title` and keeps `trail-10` whole in `tags`.

<!-- example mixedanalyzers -->

```cql
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"title,tags":{"$match":"the run trail-10"}}}');
```

```text
id
1
```

<!-- end -->

## Complete the last word

With `prefix: true`, only the final word can be incomplete. `typing_paths` keeps original lowercased prefixes through stemming. Other paths use normal analysis. One letter is enough if it is the whole query. After a longer word, a single letter is left out until the next one is typed, so *river t* gives the same results as *river*, also with `all`.

<!-- example prefix -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":"title","query":"river tr","prefix":true,"matchCriteria":"all"}}}') LIMIT 5;
```

```text
id
1
```

<!-- end -->

## Allow typing mistakes

Use `fuzzy` inside a word query. One edit inserts, removes or replaces a character, or swaps neighbors. The default permits two edits and protects the first character. Words shorter than three characters allow none. Words of three to five allow one. Words with digits or over 64 characters stay exact in a word query. With prefix enabled, the last word uses prefix matching instead.

<!-- example fuzzy -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":["title","summary"],"query":"rivver","fuzzy":{"maxEdits":1,"prefixLength":1},"maxExpansions":20}}}') LIMIT 5;
```

```text
id
1
3
```

<!-- end -->

Ranked prefix and fuzzy searches choose alternative words to score. Smaller `maxExpansions` values can change the order or omit matches. Check driver warnings for skipped words or rows. A `$match` filter checks all alternatives and refuses this option.

Use case-sensitive `$fuzzy` on a whole string or direct string array element. The same short-word limits apply. Edits can affect digits. Inputs over 64 characters are refused. Here *Trials* swaps two letters.

<!-- example strings -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$fuzzy":{"value":"River Trials","maxEdits":1}}}}');
```

```text
id
1
```

<!-- end -->

## Match a pattern

Case-sensitive `$like` tests a whole string or string array element. `%` matches any number of characters and `_` one. Prefer a literal start. With a leading wildcard, `pattern_paths` can help for three consecutive literal characters or a two-character literal suffix.

<!-- example like -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$like":"%Tra_ls"}},"sort":{"price":1}}');
```

```text
id
1
2
```

<!-- end -->

There is no default escape. Name a single character beside `$like` and put it before a literal percent, underscore or the escape itself. Book 4 has code `A_50%`.

<!-- example escaped -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"code":{"$like":"A!_50!%","$escape":"!"}}}');
```

```text
id
4
```

<!-- end -->
