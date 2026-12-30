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

The index keeps the places of the words and compares them, also under `$not` and `$nor`, so no document is read for a phrase. By default all `text_paths` (including wildcard paths such as `attributes.*`) keep word positions, except collecting paths (`sources.<path>`), whose words would otherwise be stored twice.

Use `phrase_paths` to name which `text_paths` keep word positions, or `''` for none. When `phrase_paths` is set, only the named paths keep them, so name a collecting path together with any others if you want positions on it too. Leave out long texts where nobody searches for phrases; see [index options](02-index.md#choose-options).

At a path without word positions, `$phrase` still works. The index finds every document containing all words of the phrase and Cassandra reads those documents, so a phrase of frequent words can be too expensive without another condition, and under `$not` or `$nor` Cassandra reads every document that the other conditions let through. A phrase whose words, together with its `slop`, are 256 places apart or more is checked in the documents as well.

In [posts.cql](examples/posts.cql), `phrase_paths` keeps word positions only on `title` and leaves them off `body`.

<!-- example posts.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.posts (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_post ON guide.posts (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,body',
    'phrase_paths':'title',
    'index_analyzer':'english'
};

INSERT INTO guide.posts (id,doc) VALUES
(1,'{"title":"Winter trail report","body":"Packed snow on the ridge"}');

INSERT INTO guide.posts (id,doc) VALUES
(2,'{"title":"Trail conditions in winter","body":"Muddy near the creek"}');

INSERT INTO guide.posts (id,doc) VALUES
(3,'{"title":"Summer camp notes","body":"Dry wood near the ridge"}');
```

<!-- end -->

Searching `title` for `winter trail` checks word positions in the index and returns only post 1 (post 2 has the words in another order). Phrase searches on `body` still work by reading candidate documents.

<!-- example phrasepath -->

```cql
SELECT id FROM guide.posts
WHERE expr(by_post, '{"filter":{"title":{"$phrase":"winter trail"}}}');
```

```text
id
1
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
35
23
3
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

To require part of the query instead of all or any words, pass `minimumShouldMatch` in `$match` or `$search` in place of `matchCriteria` (they cannot appear together). Give either a positive integer such as `3` or a share from `"0%"` to `"100%"` such as `"75%"`, rounded down. A document always needs at least one word and never more than the analyzed words in the query. A word typed twice counts twice. A word that the analyzer leaves out, such as a stop word, does not count unless no other word is left. With `"type": "best_fields"`, one path must contain that many words, and `"type": "most_fields"` takes no more than `1`.

On the [items table](02-index.md#choose-options), searching `title` and `tags` for four words (`warm merino trail socks`) with `"matchCriteria": "all"` returns nothing, because no item mentions *warm*. With `"minimumShouldMatch": "75%"`, three of the four words are enough and *Trail Socks* (item 2, tagged `merino`) matches.

<!-- example minwords -->

```cql
SELECT id FROM guide.items
WHERE expr(by_item, '{"sort":{"$search":{"path":["title","tags"],"query":"warm merino trail socks","minimumShouldMatch":"75%"}}}') LIMIT 5;
```

```text
id
2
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

### How several paths are scored

A ranked `$search` over several paths combines their scores according to `"type"`.

| Type | How paths combine | When to use it |
|---|---|---|
| `best_fields_per_word` (default) | Each word takes its best path, counting word rarity at each path by itself. | Fields with different roles, such as a title and a summary. |
| `cross_fields` | Each word takes its best path, sharing the largest rarity count across all searched paths. | Parts of one thing, such as a first and last name or a street and city. |
| `best_fields` | The document takes the score of one path, where the searched words together add the most. | Words that should match together in the same field. |
| `most_fields` | All paths of a word count in full, with per-path rarity. | One text indexed in several ways, such as two analyzers. |

By default (`"type": "best_fields_per_word"`, the same as omitting `"type"`), each word counts at its best path and its rarity is counted at each path by itself, so a common word that is unusual in a title counts more there. All members of a wildcard text path count as one path for this.

With `"best_fields_per_word"` or `"cross_fields"`, set `"tie_breaker"` to a number from `0` (the default) to `1` to add that share of what the word’s other paths would add. At `0`, only the word’s best path counts. At `0.3`, each other path where the word appears adds 30% of its score.

When the paths are parts of one thing, such as a first and last name or a street and city, set `"type": "cross_fields"` in `$search`. Each word then shares one rarity count across all searched paths, using the largest of its counts there, so a word that is common in one part does not look artificially rare in another. If you know `cross_fields` from another search engine, the idea is the same here.

In [people.cql](examples/people.cql), *Smith* is common in `last` (five rows) and appears once in `first` (row 2).

<!-- example people.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.people (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_person ON guide.people (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {'text_paths':'first,last'};

INSERT INTO guide.people (id,doc) VALUES (1,'{"first":"Robin","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (2,'{"first":"Smith","last":"Clark"}');
INSERT INTO guide.people (id,doc) VALUES (3,'{"first":"Robin","last":"Baker"}');
INSERT INTO guide.people (id,doc) VALUES (4,'{"first":"Anna","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (5,'{"first":"Paul","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (6,'{"first":"Nora","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (7,'{"first":"Owen","last":"Smith"}');
```

<!-- end -->

With the default per-path rarity, searching `first` and `last` for `robin smith` ranks *Smith Clark* (row 2) above *Robin Smith* (row 1), because `smith` is rare in `first`.

<!-- example perpath -->

```cql
SELECT id FROM guide.people
WHERE expr(by_person, '{"sort":{"$search":{"path":["first","last"],"query":"robin smith"}}}') LIMIT 2;
```

```text
id
2
1
```

<!-- end -->

With `"type": "cross_fields"`, `smith` takes its larger count across both paths, so *Robin Smith* (row 1) comes first.

<!-- example crossfields -->

```cql
SELECT id FROM guide.people
WHERE expr(by_person, '{"sort":{"$search":{"path":["first","last"],"query":"robin smith","type":"cross_fields"}}}') LIMIT 2;
```

```text
id
1
3
```

<!-- end -->

With `"type": "best_fields"`, a document takes the score of one path, the one where the searched words together add the most. With `"matchCriteria": "all"`, that single path must contain every word, and with `minimumShouldMatch`, that single path must contain at least that many words. `"best_fields"` refuses `tie_breaker`. When searching one path or one word, `"best_fields"` behaves the same as the default search.

In `guide.books`, book 7 (*Summit Maps* / *Read contours on foot*) has *Maps* in `title` and *Read* in `summary`, while book 17 (*Ice Maps* / *Read a glacier map*) has both words in `summary`. Under the default type, searching `title` and `summary` for `read map` with `"matchCriteria": "all"` returns both `17` and `7`. With `"type": "best_fields"`, only `17` matches, because one path must contain both words.

<!-- example bestfields -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":["title","summary"],"query":"read map","matchCriteria":"all","type":"best_fields"}}}') LIMIT 5;
```

```text
id
17
```

<!-- end -->

With `"type": "most_fields"`, all paths of a word count in full. Use it for one text indexed in several ways, such as two analyzers set up through a [collecting path](#collect-several-paths) with one source. `"most_fields"` refuses `tie_breaker`, `"matchCriteria": "all"` and any `minimumShouldMatch` above `1`.

In [articles.cql](examples/articles.cql), `title` uses `english` (so *running* stems to *run*) and `exact` collects `title` with `standard` (so *running* stays distinct from *run*).

<!-- example articles.cql -->

```cql
CREATE TABLE IF NOT EXISTS guide.articles (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_article ON guide.articles (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,exact',
    'sources.exact':'title',
    'index_analyzer.title':'english',
    'index_analyzer.exact':'standard'
};

INSERT INTO guide.articles (id,doc) VALUES (1,'{"title":"Run"}');
INSERT INTO guide.articles (id,doc) VALUES (2,'{"title":"Running on the steep rocky mountain trail"}');
INSERT INTO guide.articles (id,doc) VALUES (3,'{"title":"Lake map"}');
INSERT INTO guide.articles (id,doc) VALUES (4,'{"title":"Pack gear"}');
```

<!-- end -->

Searching `title` and `exact` for `running` with the default type puts row 1 (*Run*) ahead of row 2 (*Running on the steep rocky mountain trail*), because row 1 is shorter and row 2 counts only its single better path. With `"type": "most_fields"`, both paths count in full, so matching both the stem and the exact word puts row 2 first.

<!-- example mostfields -->

```cql
SELECT id FROM guide.articles
WHERE expr(by_article, '{"sort":{"$search":{"path":["title","exact"],"query":"running","type":"most_fields"}}}') LIMIT 2;
```

```text
id
2
1
```

<!-- end -->

When you want one combined field length across several parts and do not need per-path weights, use a [collecting path](#collect-several-paths).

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

Ranked scores under `attributes.*` use the combined length of all members in that field together, and all members count as one path for word rarity. If a specific member, such as `attributes.code`, is also listed by itself in `text_paths`, that member gets its own field, analyzer and field length, and its words are omitted from `attributes.*`.

A wildcard is allowed only after a dot at the end of a path (`attributes.*`, `a.b.*`), never `*` alone, `a.*.b` or `a.*.*`. You can list `attributes.*` in `typing_paths`, `phrase_paths`, `index_analyzer.attributes.*` and `query_analyzer.attributes.*` when it is in `text_paths`, but `pattern_paths` refuses wildcards.

In the index, a word and its member name together take at most 1,024 bytes (including a 1-byte separator, so up to 1,023 UTF-8 bytes for ordinary names). Longer words are skipped on write with a warning and rejected in queries. A word pattern (other than `"%"`) or a fuzzy search accepts a member name of up to 499 bytes.

## Collect several paths

A path in `text_paths` can collect values from other paths through the option `sources.<path>`, so one field covers several parts of a document. The source paths do not need to be in `text_paths` themselves, and a collecting path with a single source gives that text a second analyzer (for example `english` beside `whitespace` or `standard`).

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

Here `all` collects `title`, `body`, `tags` and every direct member of `attributes`. Searching `all` finds *river* from `title` and *tarp* from `attributes.gear` in one match.

<!-- example collectmatch -->

```cql
SELECT id FROM guide.notes
WHERE expr(by_note, '{"filter":{"all":{"$match":"river tarp"}}}');
```

```text
id
1
```

<!-- end -->

A collecting path supports `$match`, `$phrase` and ranked search (`$search` or `sort`) with its own analyzer, and counts from the index under the same rules as other text paths (omitting word positions unless it is named in `phrase_paths`, so `$phrase` on it reads documents unless listed there). It indexes strings, numbers as written (so `1000` does not find `1e3` and `12.5` does not find `12.50`), booleans (`true` and `false`), dates in ISO 8601 UTC (`2020-03-01T12:00:00Z`), UUIDs, object ids and one-level arrays of those. Nulls, `$binary` values, nested arrays and deeper objects are skipped. Each value stays separate for phrases, so no phrase crosses from one source, array element or object member into the next, even with `slop`.

A collecting path fits best when a search spans the whole document with one combined length and one BM25 score across all parts, or when an `all` search must find words spread across several fields and dynamic object members (`attributes.*`) without naming each field in the query. Name separate paths in `$search` instead when fields need different weights (a collecting path scores every source equally) or when extra index space matters. Every collecting path stores another copy of its sources’ words and counts them again toward the per-document word and byte limits.

A collecting path must be listed in `text_paths`. It cannot end in `.*`, cannot be a source of itself or of another collecting path, and cannot be in `typing_paths`. Inside `sources.<path>`, a wildcard such as `attributes.*` cannot stand for a member listed alongside it or for a sibling collecting path. If a document has a member with the same name as the collecting path, value filters and value sorts compare that member, while text searches on the path search only its sources.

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

Set `"exactEdits": true` inside `fuzzy` (in `$match` or `$search`) or inside `$fuzzy` to let short words use up to `maxEdits` edits just like longer words, as long as at least one character of both words stays unchanged. A one-character word still allows no edits, a two-character word allows at most one, and a three- to five-character word allows up to two. Without `exactEdits`, the two-letter query `mp` allows no edits and matches nothing; with it, one edit finds *Maps* in titles.

<!-- example exactedits -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":{"query":"mp","fuzzy":{"exactEdits":true}}}},"sort":{"price":1}}');
```

```text
id
29
17
7
```

<!-- end -->

Use case-sensitive `$fuzzy` on a whole string or direct string array element. The same short-word limits and `"exactEdits": true` option apply. Edits can affect digits. Inputs over 64 characters are refused. `$fuzzy` also works under `$not` and `$nor`. Here *Trials* swaps two letters.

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

Use `$like` or `$regexp` to match a whole string or direct string array element (such as a code or title format), and `$match` with `like` or `regex` to match a single analyzed word inside a text.

| Operator | Matches | Letters |
|---|---|---|
| `$like` | Whole string or array element | Case-sensitive, as written |
| `$regexp` | Whole string or array element | Case-sensitive, as written |
| `$match` with `like` | One analyzed word | Literal letters normalized by the path’s analyzer |
| `$match` with `regex` | One analyzed word | As written against the indexed words |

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

In `$match`, pass `{"like": ...}` (with an optional one-character `"escape"`, without `$`) instead of `query` to match any single analyzed word at one or more analyzed paths. The path’s analyzer normalizes the literal letters between wildcards (for example, lowercasing them) without stripping word endings. A pattern beginning with `%` is compared against all words at the path (`pattern_paths` applies only to `$like` and `$regexp`). Here `%light%` finds *flight*, *moonlight* and *light* in book summaries.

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

### Regular expressions

Both `$regexp` (for a whole string or direct string array element) and `$match` with `regex` (for a single analyzed word) use the same syntax and limits as `REGEX` in CQL: `.`, `?`, `*`, `+`, `{n,m}`, `|`, `( )`, `[ ]`, `[^ ]`, `\d`, `\w`, `\s` and their negations `\D`, `\W`, `\S`, `\` escapes and `"..."` for literal text. Characters such as `^`, `$`, `@`, `#`, `&`, `~`, `<` and `>` are literal. Groups starting with `(?` (such as `(?:...)`, `(?i)` or lookarounds), backreferences and lazy quantifiers are not supported, patterns can be up to 1,000 characters, and invalid or overly complex patterns are refused.

Use `$regexp` in a filter to match a whole string or direct string array element, such as `{"sku": {"$regexp": "MX-[0-9]{4}(-B)?"}}`. Upper and lower case differ. Use `.*text.*` to match part of a string, `.*` to match every string including an empty one, and `""` to match only an empty string. `$regexp` matches only strings (not `$uuid`, `$objectId`, `$date` or numbers), and works under `$not` and `$nor` (which read every document the other conditions let through, as with `$like` and `$fuzzy`). A path in `pattern_paths` helps an expression with three fixed characters in a row or a two-character fixed suffix, just as it helps `$like`. `$regex` is refused with a hint to use `$regexp`, because `$regex` matches parts of strings in other databases.

Book 4’s code `A_50%` matches `[A-Z]_[0-9]{2}%` without needing an escape for `_` or `%`.

<!-- example wholeregexp -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"code":{"$regexp":"[A-Z]_[0-9]{2}%"}}}');
```

```text
id
4
```

<!-- end -->

To match a single analyzed word instead of a whole string, pass `{"regex": ...}` in `$match`, such as `{"body": {"$match": {"regex": "err(or)?[0-9]{3}"}}}`. The expression must match one whole analyzed word, never the whole string or a sequence across words, so an expression containing a space finds nothing when the analyzer splits on spaces, and `""` matches nothing. Unlike `like`, which applies the analyzer’s letter normalization to its literal characters, `regex` is compared as written against the words left by the analyzer, so with `standard` or `english`, `err.*` finds *Error* while `Err.*` finds nothing.

Prefer an expression starting with fixed letters. Any expression without a fixed literal start is compared against all words at the path, as `like: "%..."` is. `".*"` alone finds documents that have at least one indexed word at the path. `regex` is a filter only, works under `$not` and `$nor` and in `count(*)`, cannot be used in `$search`, and produces no score.

Here `tra(il|ck)` matches the stemmed words `trail` (*River Trails*, *Night Trails*) and `track` (*Dune Tracks*) in book titles.

<!-- example wordregex -->

```cql
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":{"regex":"tra(il|ck)"}}},"sort":{"price":1}}');
```

```text
id
1
2
10
```

<!-- end -->

Both `like` and `regex` in `$match` see the words as the index stores them. With a stemming analyzer such as `english`, `{"body": {"$match": {"like": "%unn%"}}}` does not find *running*, because the index stores it as `run`. For patterns over full words, index the text with `standard` too, for example through a [collecting path](#collect-several-paths) with that one source. Listing the path in `typing_paths` does not help, because word patterns look only at the words of the path itself.
