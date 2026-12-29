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

Word order and adjacency are not required in `$match`. Reversing the words still finds *River Trails*.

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

## Match a phrase

Use `$phrase` in a filter to require analyzed words in order on one path or on a comma-separated list of analyzed paths. With several paths, the full phrase must appear in one of them. A phrase never crosses from one string element of an array into the next. Like `$match`, `$phrase` must be the only operator in its object and works under `$not` and `$nor` (which also match documents without text at the path).

<!-- example exactphrase -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$phrase":"river trails"}}}');
```

```text
id
1
```

<!-- end -->

Pass an object with `query` and `slop` (from 0 to 100, default 0) to allow words to move. A `slop` of 1 lets one other word stand between two phrase words, and swapping two adjacent words needs a `slop` of 2. A stop word that the analyzer leaves out between two words stands for any single word at that gap. Book 13’s summary is *Choose a safe winter route*, which has one word between *safe* and *route*.

<!-- example phraseslop -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"summary":{"$phrase":{"query":"safe route","slop":1}}}}');
```

```text
id
13
```

<!-- end -->

The index finds every document containing all words of the phrase, and Cassandra reads those documents to check word positions. Put another selective condition beside a phrase of frequent words so the query stays within its cost limit. Under `$not` or `$nor`, Cassandra reads every document that the other conditions let through.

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

## Search object members

Products or documents often carry different member names inside an object, such as product attributes. Put a path ending in `.*`, such as `attributes.*`, in `text_paths` to index the words of every direct string and string-array member of that object in one analyzed field, however many distinct member names appear across the table.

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

In a search, name one concrete member such as `attributes.shell`, never `attributes.*` or `*`. Word matches, phrases, word patterns (including `"%"`), prefix searches, fuzzy searches, ranked `$search` and negation all work on the named member without crossing into sibling members. Row 1 has *waterproof* in `attributes.fabric`, so searching `attributes.shell` returns only row 3.

<!-- example attrmatch -->

```cql
SELECT id FROM guide.specs
WHERE expr(by_spec, '{"filter":{"attributes.shell":{"$match":"waterproof"}}}');
```

```text
id
3
```

<!-- end -->

Ranked scores under `attributes.*` use the combined length of all members in that field together. If a specific member, such as `attributes.code`, is also listed by itself in `text_paths`, that member gets its own field, analyzer and field length, and its words are omitted from `attributes.*`.

A wildcard is allowed only after a dot at the end of a path (`attributes.*`, `a.b.*`), never `*` alone, `a.*.b` or `a.*.*`. You can list `attributes.*` in `typing_paths`, `index_analyzer.attributes.*` and `query_analyzer.attributes.*` when it is in `text_paths`, but `pattern_paths` refuses wildcards.

In the index, a word and its member name together take at most 1,024 bytes (including a 1-byte separator, so up to 1,023 UTF-8 bytes for ordinary names). Longer words are skipped on write with a warning and rejected in queries. A word pattern (other than `"%"`) or a fuzzy search accepts a member name of up to 499 bytes.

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

Use `$like` to match a whole string or array element (such as a code or title format), and `$match` with `like` to match a single analyzed word inside a text.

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

There is no default escape. Name a single character beside `$like` with `$escape` and put it before a literal percent, underscore or the escape itself. Book 4 has code `A_50%`.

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

In `$match`, pass `{"like": ...}` (with an optional one-character `"escape"`, without `$`) instead of `query` to match any single analyzed word at one or more analyzed paths. The path’s analyzer normalizes the literal letters between wildcards (for example, lowercasing them) without stripping word endings. A pattern beginning with `%` is compared against all words at the path (`pattern_paths` applies only to `$like`). Here `%light%` finds *flight*, *moonlight* and *light* in book summaries.

<!-- example wordlike -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"summary":{"$match":{"like":"%light%"}}},"sort":{"price":1}}');
```

```text
id
23
5
34
```

<!-- end -->

A pattern of `"%"` alone finds documents that have at least one indexed word at the path (excluding empty strings, punctuation-only strings and strings with only stop words). It works under `$not` and `$nor` as well.

<!-- example anyword -->

```cql
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"tags":{"$match":{"like":"%"}}},"sort":{"title":1}}');
```

```text
id
1
2
3
```

<!-- end -->
