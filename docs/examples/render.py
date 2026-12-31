"""Expand runnable examples into ordinary Markdown, or check the checked-in text."""
import json
import re
from textwrap import dedent
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
queries = dict(re.findall(r'-- (\w+)\n([^;]+;)', (HERE / 'queries.cql').read_text()))
filters = json.loads((HERE / 'filters.json').read_text())
fixes = {
    'selectpath': 'Select the document column (`SELECT doc`) and read fields in your application.',
    'baremarker': 'Add a CQL type cast before the marker, such as `(double) ?` or `IN (list<text>) ?`.',
    'invalidpath': 'Search an analyzed path or recreate the index with it in `text_paths`.',
    'dollar': 'Rename that field before writing.',
    'baddate': 'Pass whole milliseconds since 1970 inside `{"$date": ...}`, or store an ISO string directly without `$date`.',
    'limit': 'Add `LIMIT` (1 to 1,000) to the `SELECT`.',
    'annlimit': 'Set a CQL `LIMIT` from 1 to 1,000.',
    'rerank': 'Set `rerank_k` to at least `LIMIT`, `0` or less to turn reranking off, or omit it.',
    'twoorders': 'Remove `sort` from `expr` when using CQL `ORDER BY`.',
    'badvector': 'Check the embedding model and dimension.',
    'vectorcount': 'Count the filter alone without `ANN OF` or vector sort.',
    'badtype': 'Use `best_fields_per_word`, `cross_fields`, `best_fields` or `most_fields`, or omit `type`.',
    'badplace': 'Write a non-negative array index without leading zeros (`doc.tags[0]`).',
    'mixedor': 'Keep `OR` and `NOT` on paths of one document column, and put parentheses around `OR` beside `AND` (`id = 1 AND (doc.a = 1 OR doc.b = 2)`).',
    'bothlangs': 'Use `query` for OpenSearch or `filter` for the Data API, not both.',
    'ossorttext': 'Append `.keyword` when sorting or filtering a `text_paths` field by whole value in OpenSearch `expr`.',
    'aggregates': 'Use CQL `count(*)` per bucket (`FACET` counts table columns, not document paths).',
}


def fence(language, value):
    return f'```{language}\n{value.strip()}\n```'


def expand(name, expected):
    if name == 'filters':
        rows = ['| Test | Condition in WHERE | IDs |', '|---|---|---|']
        for (label, cond), ids in zip(filters, expected['filters'], strict=True):
            rows.append(f'| {label} | `{cond}` | {ids or "none"} |')
        return '\n'.join(rows)
    if name == 'errors':
        rows = ['| Server message | What to do |', '|---|---|']
        for key, action in fixes.items():
            rows.append(f'| `{expected[key]}` | {action} |')
        return '\n'.join(rows)
    if name in queries:
        code = fence('cql', queries[name])
    else:
        file, _, part = name.partition('#')
        source = (HERE / file).read_text().strip()
        if file == 'Books.java':
            source = dedent(source[source.index('            PreparedStatement query'):source.index('        }\n        catch')])
        if file == 'books.js':
            source = dedent(source[source.index('    const query ='):source.index('  } finally')])
        if part:
            source = source.split(';')[int(part)].strip() + ';'
        code = fence({'py':'python','js':'javascript'}.get(file.split('.')[-1], file.split('.')[-1]), source)
    if name in expected:
        code += '\n\n' + fence('text', expected[name])
    return code


def sync(update=False):
    expected = json.loads((HERE / 'expected.json').read_text())
    for page in sorted(ROOT.glob('[0-9]*.md')):
        source = page.read_text()
        def replace(match):
            name = match[1]
            return f'<!-- example {name} -->\n\n{expand(name, expected)}\n\n<!-- end -->'
        result = re.sub(r'<!-- example ([^ ]+) -->(?:(?!<!-- example ).)*?<!-- end -->', replace, source, flags=re.S)
        if update:
            page.write_text(result)
        elif source != result:
            raise ValueError(f'Stale example in {page.name}. Run python examples/render.py.')


if __name__ == '__main__':
    sync(update=True)
