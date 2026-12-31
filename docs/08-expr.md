# Dynamic searches with expr

Write CQL directly for fixed queries. Pass JSON to `expr(index, ?)` when a program builds filters or sorts at run time, or when porting an existing OpenSearch or Data API query.

## When to use which

| Situation | Use |
|---|---|
| Fixed conditions and sorts, typed parameters | CQL (`WHERE doc.price < (double) ? ORDER BY doc.price`) |
| Filters or sort fields chosen by a user at run time | `expr(index, ?)` with [OpenSearch](09-opensearch.md) or [Data API](10-data-api.md) |
| Two bounds on one array element, multi-word filter with `minimum_should_match` or prefix, ranked phrases, object ids | `expr(index, ?)` (OpenSearch) |
| Existing OpenSearch queries or Data API filters | `expr(index, ?)` in that language |

`expr(index, ?)` takes one UTF-8 JSON object. A top-level `"query"` selects [OpenSearch syntax](09-opensearch.md); `"filter"` selects [Data API syntax](10-data-api.md). They cannot appear together. `{}` matches every indexed document (and counts all documents from the index at `LOCAL_ONE`). With `"sort"` alone, numeric `1` / `-1` or a vector sort selects the Data API; string, array or object sort entries select OpenSearch.

## Mix CQL and expr

Keep fixed access or eligibility rules in CQL and bind only the dynamic part to `expr`:

<!-- example mixexpr -->

```cql
SELECT id FROM guide.books
WHERE doc.price <= 20
  AND expr(by_book, '{"query":{"bool":{"filter":[{"term":{"tags":"river"}}]}}}')
ORDER BY doc.price LIMIT 5;
```

```text
id
1
```

<!-- end -->

- A query can contain at most one `expr(...)`, and only in the top-level `AND` (never inside `OR` or `NOT`).
- CQL `ORDER BY` cannot combine with `"sort"` inside `expr`. When CQL has `ORDER BY` (such as `BM25 OF` or `ANN OF`), any scoring clause inside `expr` only filters.
- Limits apply to CQL and `expr` together: at most 64 conditions, depth 16, 1,000 values per list and 65,501 bytes.

## Keep input safe

The application builds the JSON structure; user input supplies validated scalar values only. Reject objects and lists from untrusted input so a JSON serializer cannot turn a user value into an operator, and reject `NaN` and infinity (`math.isfinite`) before binding or serializing numbers. Keep index names, partition keys (such as tenant IDs) and field paths under application control.

CQL `:` parses double quotes and `~N` slop even inside a bound `?` string, so untrusted input such as `"a b"~999` is refused. For a search box, pass user text to `BM25 OF ?` or OpenSearch `match` in `expr`, both of which treat quotes and `~` as ordinary text. [filter_builder.py](examples/filter_builder.py) builds a dynamic OpenSearch filter from user choices:

<!-- example filter_builder.py -->

```python
import json
import math
from connect import cluster


def build_filter(tag=None, max_price=None, words=None):
    clauses = []
    if tag is not None:
        if not isinstance(tag, str):
            raise TypeError('tag must be a string')
        clauses.append({'term': {'tags': tag}})
    if max_price is not None:
        if isinstance(max_price, bool) or not isinstance(max_price, (int, float)):
            raise TypeError('max_price must be a number')
        if not math.isfinite(max_price):
            raise ValueError('max_price must be finite')
        clauses.append({'range': {'price': {'lte': float(max_price)}}})
    if words is not None:
        if not isinstance(words, str):
            raise TypeError('words must be a string')
        if words.strip():
            clauses.append({'match': {'title': {'query': words, 'operator': 'and'}}})
    body = {'query': {'bool': {'filter': clauses}}} if clauses else {}
    return json.dumps(body, allow_nan=False)


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        prepared = session.prepare(
            'SELECT id FROM guide.books WHERE expr(by_book, ?) ORDER BY doc.price LIMIT 5')
        expr = build_filter(tag='walk', max_price=20, words='river trails')
        print([row.id for row in session.execute(prepared, (expr,))])
```

```text
[1]
```

<!-- end -->

## Where CQL and expr differ

| Topic | CQL | OpenSearch (`query`) | Data API (`filter`) |
|---|---|---|---|
| Word search default | All words (`:` and `BM25 OF`) | Any word (`match`, `multi_match`) | Not in this language |
| Multi-field ranking default | `best_fields_per_word` | `best_fields` | Not in this language |
| Range on an array | Ignores arrays; use `CONTAINS <` | Matches one element meeting both bounds | Ignores arrays |
| Whole-string match / sort on `text_paths` | `doc.title = '...'`, `ORDER BY doc.title` | Requires `title.keyword` | `{"title": "..."}`, `{"title": 1}` |
| Null vs missing | `IS NULL` (both), `= null` (explicit), `IS MISSING` | `exists` finds any value except `null` and empty or null-only containers; `""` counts as a value | Explicit null vs missing (see page 10) |
| Negated equality | `!=` requires a value; `NOT (p = v)` includes missing | `must_not` includes missing and `null` | Includes missing and `null` |
| Negated range | `NOT (p > 10)` includes missing and `null` | `must_not` includes missing and `null` | Inverts range; still requires a value |
| Missing / null sort order | Last in both directions (`NULLS FIRST` overrides) | Last by default (`missing: "_first"` overrides) | First ascending, last descending |

Continue with [Coming from OpenSearch](09-opensearch.md) or [Coming from the Data API](10-data-api.md).
