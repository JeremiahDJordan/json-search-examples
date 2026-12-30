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
    'wrongsort': 'Choose one order or combine results in the application.',
    'aggregates': 'Use CQL count(*) with a filter for each bucket.',
    'invalidpath': 'Search an analyzed path or recreate the index with it in text_paths.',
    'dollar': 'Rename that field before writing.',
    'limit': 'Add LIMIT to the SELECT. Use a filter alone to count.',
    'annlimit': 'Set a CQL LIMIT from 1 to 1,000.',
    'rerank': 'Set rerank_k to at least LIMIT, 0 or less to turn reranking off, or leave it unset.',
    'twoorders': 'Remove sort from the expression when using ORDER BY embedding ANN OF.',
    'badvector': 'Check the embedding model and dimension.',
    'candidates': 'Raise candidates to LIMIT or omit candidates.',
    'duplicate': 'Use an explicit $and for two tests of one path.',
    'vectorcount': 'Count the filter alone. Vector search only returns a bounded list.',
    'invalidgroup': 'Move $not outside the path.',
    'invalidversion': 'Omit v or send 1.',
    'tooexpansive': 'Supply at least one literal character.',
    'badtype': 'Use best_fields_per_word, cross_fields, best_fields or most_fields, or omit type.',
    'badregex': 'Use `$regexp` for a whole string (`.*text.*` for a part), or `$match` with `regex` for a single word.',
}


def fence(language, value):
    return f'```{language}\n{value.strip()}\n```'


def expand(name, expected):
    if name == 'filters':
        rows = ['| Test | Condition in filter | IDs |', '|---|---|---|']
        for (label, obj), ids in zip(filters, expected['filters'], strict=True):
            value = json.dumps(obj, separators=(',', ':'))
            rows.append(f'| {label} | `{value}` | {ids or "none"} |')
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
