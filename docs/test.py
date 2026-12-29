"""Run the guide against a disposable guide keyspace, including all three clients."""
import difflib
import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock, patch

from examples.prereqs import check
check('python', 'java', 'node')

from cassandra import ConsistencyLevel, InvalidRequest, ReadFailure
from cassandra.cluster import NoHostAvailable
from cassandra.protocol import OverloadedErrorMessage
from cassandra.query import SimpleStatement, UNSET_VALUE

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'examples'))
from connect import cluster
from facets import counts
from fusion import fuse
from load import load, statements
from render import HERE, filters, fixes, queries, sync
from search import books, read


def check_retry():
    busy = ReadFailure('busy', error_code_map={'127.0.0.1': 506})
    overloaded = NoHostAvailable('busy', {'node': OverloadedErrorMessage(0x1001, 'busy', None)})
    other = ReadFailure('other', error_code_map={'127.0.0.1': 505})
    session = Mock()
    with patch('search.time.sleep'):
        session.execute.side_effect = [busy, overloaded, 'done']
        assert read(session, 'query') == 'done'
        for errors in [[busy] * 3, [other], [ReadFailure('unknown')], [InvalidRequest('bad')]]:
            session.execute.side_effect = errors
            try:
                read(session, 'query')
                raise AssertionError('error swallowed')
            except Exception as exc:
                assert exc is errors[-1]


def formatted(rows):
    if not rows:
        return 'No rows'
    names = rows[0]._fields
    return ' | '.join(names) + '\n' + '\n'.join(' | '.join(map(str, row)) for row in rows)


def run(session):
    load(session)
    assert session.execute('SELECT count(*) FROM guide.shelf').one().count == 36
    out = {}
    first = statements('start.cql')[-1]
    assert queries['first'] == first + ';'
    out['start.cql'] = formatted(list(session.execute(first)))
    for label, query in queries.items():
        try:
            rows = list(session.execute(query))
        except InvalidRequest as error:
            if label not in fixes:
                raise
            out[label] = str(error).split('message="', 1)[-1].removesuffix('"')
        else:
            assert label not in fixes, label
            out[label] = formatted(rows)
    prepared = session.prepare('SELECT id FROM guide.books WHERE expr(by_book, ?)')
    out['filters'] = []
    for _, condition in filters:
        expr = {'filter': {'_id': {'$in': [1, 2, 3]}, **condition}}
        ids = sorted(r.id for r in session.execute(prepared, (json.dumps(expr),)))
        out['filters'].append(', '.join(map(str, ids)))
    for cl in ['ONE', 'LOCAL_ONE', 'QUORUM', 'LOCAL_QUORUM', 'ALL']:
        for label in ('sort', 'nearest', 'jsonvector'):
            query = SimpleStatement(queries[label], consistency_level=getattr(ConsistencyLevel, cl), fetch_size=2)
            assert formatted(list(session.execute(query))) == out[label]
    for cl in (ConsistencyLevel.SERIAL, ConsistencyLevel.LOCAL_SERIAL):
        for label in ('free', 'sort'):
            query = SimpleStatement(queries[label], consistency_level=cl)
            assert formatted(list(session.execute(query))) == out[label]
        try:
            session.execute(SimpleStatement(queries['pinned'], consistency_level=cl))
        except InvalidRequest as error:
            assert "A sorted query on a JSON index can't be read at" in str(error)
        else:
            raise AssertionError('accepted a sorted named partition at serial consistency')
    try:
        counts(session, prepared, float('nan'))
    except ValueError:
        pass
    else:
        raise AssertionError('accepted an invalid price')
    positional, named = map(session.prepare, statements('ann.cql'))
    vector = [1.0, 0.0, 0.0]
    for expr, label in [({}, 'nearest'), ({'filter': {'tags': 'river'}}, 'filtered')]:
        for candidates in (3, 20, UNSET_VALUE):
            for bound in (positional.bind((json.dumps(expr), vector, 3, candidates)),
                          named.bind(dict(expression=json.dumps(expr), embedding=vector,
                                          rows_wanted=3, k=candidates))):
                bound.fetch_size = 1
                result = session.execute(bound)
                assert not result.has_more_pages
                assert formatted(result.current_rows) == out[label]
    pruning = session.prepare("SELECT id FROM guide.books WHERE expr(by_book, '{}') "
                              "ORDER BY embedding ANN OF ? LIMIT 3 WITH ann_options = {'use_pruning': ?}")
    for statement, values, message in [
        (positional, ('{}', vector, 3, 2), out['rerank']),
        (positional, ('{}', vector, 3, None), 'Invalid null value of rerank_k'),
        (pruning, (vector, True), out['pruning']),
        (pruning, (vector, False), out['pruning']),
    ]:
        try:
            session.execute(statement, values)
        except InvalidRequest as error:
            assert message in str(error), error
        else:
            raise AssertionError(f'accepted invalid ANN options in {values}')
    assert out['filtered'] == out['jsonvector']
    assert out['nearest'] == out['binary']
    for name in ('words', 'sort', 'nearest', 'tenant'):
        page = session.execute(SimpleStatement(queries[name], fetch_size=1))
        if name == 'nearest':
            assert len(page.current_rows) == 3 and not page.has_more_pages
        assert formatted(list(page)) == out[name]
    assert list(books(session, prepared, "kid's \"guide\"")) == [[]]
    try:
        list(books(session, prepared, {'$ne': 'walk'}))
        raise AssertionError('accepted a condition as a tag')
    except TypeError:
        pass
    for name in ('changes.cql', 'expired.cql'):
        if name == 'expired.cql':
            time.sleep(3)
        results = []
        for query in statements(name):
            rows = list(session.execute(query))
            if query.startswith('SELECT'):
                results.append(formatted(rows))
        out[name] = '\n\n'.join(results)
    return out


def main():
    check_retry()
    assert fuse([2, 1], [3, 1]) == [1, 2, 3]
    with cluster() as client:
        results = run(client.connect())
    commands = {'search.py': [sys.executable, 'search.py'],
                'fusion.py': [sys.executable, 'fusion.py'],
                'facets.py': [sys.executable, 'facets.py'],
                'books.js': ['node', 'books.js'],
                'Books.java': ['./run-java.sh']}
    for name, command in commands.items():
        completed = subprocess.run(command, cwd=HERE, text=True, stdout=subprocess.PIPE)
        if completed.returncode:
            sys.exit(f'{name} failed. See the diagnostic above.')
        results[name] = completed.stdout.strip()
    assert results['Books.java'] == results['books.js'] == '1\n2\n4\n26\n11'
    actual = json.dumps(results, indent=2) + '\n'
    expected = (HERE / 'expected.json').read_text()
    if actual != expected:
        sys.exit(''.join(difflib.unified_diff(expected.splitlines(True), actual.splitlines(True))))
    sync()
    print(f'Passed {len(queries)} CQL cases, {len(filters)} filters, writes and TTL, paging, '
          'consistency, simulated overload, Python, Java, Node.js and Markdown output checks.')


if __name__ == '__main__':
    main()
