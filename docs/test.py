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
from fusion import fuse, retrieve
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
        is_vector = 'ANN OF' in query or '$vector' in query
        stmt = SimpleStatement(query, consistency_level=ConsistencyLevel.LOCAL_ONE) if is_vector else query
        try:
            result = session.execute(stmt)
            rows = list(result)
        except InvalidRequest as error:
            if label not in fixes:
                raise
            out[label] = str(error).split('message="', 1)[-1].removesuffix('"')
        else:
            assert label not in fixes, label
            if is_vector:
                assert not result.response_future.warnings, (label, result.response_future.warnings)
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
            result = session.execute(query)
            assert formatted(list(result)) == out[label]
            warnings = result.response_future.warnings or []
            if label == 'sort' or cl in ('ONE', 'LOCAL_ONE'):
                assert not warnings, (cl, label, warnings)
            else:
                assert any('Downgrading the consistency level to ' in w for w in warnings), (cl, label, warnings)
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
        for label in ('nearest', 'jsonvector'):
            try:
                session.execute(SimpleStatement(queries[label], consistency_level=cl))
            except InvalidRequest as error:
                assert 'Top-K queries can only be run with consistency level ONE/LOCAL_ONE' in str(error), error
            else:
                raise AssertionError(f'accepted {label} at {cl}')
    try:
        counts(session, prepared, float('nan'))
    except ValueError:
        pass
    else:
        raise AssertionError('accepted an invalid price')
    positional, named = map(session.prepare, statements('ann.cql'))
    positional.consistency_level = ConsistencyLevel.LOCAL_ONE
    named.consistency_level = ConsistencyLevel.LOCAL_ONE
    vector = [1.0, 0.0, 0.0]
    for expr, label in [({}, 'nearest'), ({'filter': {'tags': 'river'}}, 'filtered')]:
        for candidates in (0, -1, 3, 20, UNSET_VALUE):
            for bound in (positional.bind((json.dumps(expr), vector, 3, candidates)),
                          named.bind(dict(expression=json.dumps(expr), embedding=vector,
                                          rows_wanted=3, k=candidates))):
                bound.fetch_size = 1
                result = session.execute(bound)
                assert not result.has_more_pages
                assert not result.response_future.warnings, (label, candidates, result.response_future.warnings)
                assert formatted(result.current_rows) == out[label]
    pruning = session.prepare("SELECT id FROM guide.books WHERE expr(by_book, '{}') "
                              "ORDER BY embedding ANN OF ? LIMIT 3 WITH ann_options = {'use_pruning': ?}")
    pruning.consistency_level = ConsistencyLevel.LOCAL_ONE
    for enabled in (True, False, UNSET_VALUE):
        result = session.execute(pruning, (vector, enabled))
        assert not result.response_future.warnings, (enabled, result.response_future.warnings)
        assert formatted(list(result)) == out['nearest']
    for statement, values, message in [
        (positional, ('{}', vector, 3, 2), out['rerank']),
        (positional, ('{}', vector, 3, None), 'Invalid null value of rerank_k'),
        (pruning, (vector, None), 'Invalid null value of use_pruning'),
    ]:
        try:
            session.execute(statement, values)
        except InvalidRequest as error:
            assert message in str(error), error
        else:
            raise AssertionError(f'accepted invalid ANN options in {values}')
    assert out['filtered'] == out['jsonvector']
    assert out['nearest'] == out['binary']
    assert out['nearest'] == out['pruning']
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"tags":{"$match":"TRAIL-10"}}}\')')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"title":"Running Shoes"}}\')')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"sort":{"title":1}}\')')] == [4, 1, 2, 3]
    assert session.execute(
        'SELECT count(*) FROM guide.items WHERE expr(by_item, \'{"filter":{"$nor":[]}}\')').one().count == 4
    assert session.execute(
        'SELECT count(*) FROM guide.items WHERE expr(by_item, \'{"filter":{"$not":{"title":{"$match":"the and"}}}}\')').one().count == 4
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$nor":[{"sale":{"$gt":20}}]}}\')')] == [2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"sort":{"$search":{"path":["title","tags"],"query":"the run trail-10","matchCriteria":"all"}}}\') LIMIT 3')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"title,tags":{"$match":"the and"}}}\')')] == []
    for bad in ('{"filter":{"$not":{"title":{"$fuzzy":"River"}}}}',
                '{"filter":{"$nor":[{"title":{"$fuzzy":"River"}}]}}'):
        try:
            session.execute(f"SELECT id FROM guide.books WHERE expr(by_book, '{bad}')")
        except InvalidRequest as error:
            assert "can't be negated" in str(error), error
        else:
            raise AssertionError(f'accepted negated fuzzy: {bad}')
    # Phrases: slop one too small, swapped words, stop word gap, array boundary, negation, limits
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"summary":{"$phrase":{"query":"safe route","slop":0}}}}\')')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$phrase":{"query":"trails river","slop":1}}}}\')')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$phrase":{"query":"trails river","slop":2}}}}\')')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"summary":{"$phrase":"walk the rocky"}}}\')')] == [4]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"tags":{"$phrase":"trail-10 gore-tex"}}}\')')] == []
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$not":{"title":{"$phrase":"river trails"}}}}\')')) == [2, 3]
    # Word patterns: analyzer lowercasing, escape, negation of any-word
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"summary":{"$match":{"like":"%LIGHT%"}}},"sort":{"price":1}}\')')] == [23, 5, 34]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"tags":{"$match":{"like":"trail!_%","escape":"!"}}}}\')')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"$not":{"tags":{"$match":{"like":"%"}}}}}\')')] == [4]
    # $elemMatch: bare range ignores elements, negation includes missing array
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"sizes":{"$gte":38}}}\')')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"$not":{"sizes":{"$elemMatch":{"$gte":38,"$lt":41}}}},"sort":{"title":1}}\')')] == [4, 2, 3]
    # Clustered table: whole-table paging across partitions and token range
    shelf_stmt = SimpleStatement(
        "SELECT tenant, id FROM guide.shelf WHERE expr(by_shelf, '{\"sort\":{\"published\":-1}}') LIMIT 5",
        fetch_size=2)
    shelf_pages, shelf_rows = 0, []
    state = None
    while True:
        page = session.execute(shelf_stmt, paging_state=state)
        shelf_pages += 1
        shelf_rows.extend((r.tenant, r.id) for r in page.current_rows)
        state = page.paging_state
        if not state:
            break
    assert shelf_pages >= 3 and len({t for t, _ in shelf_rows}) == 2
    assert shelf_rows == [('south', 36), ('north', 35), ('south', 34), ('north', 33), ('south', 32)]
    assert session.execute(
        "SELECT count(*) FROM guide.shelf WHERE token(tenant) >= -9223372036854775808 AND expr(by_shelf, '{}')"
    ).one().count == 36
    # Limits and refusals for phrases, word patterns, $elemMatch, and clustered tables
    for cql, expected_error in [
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$phrase\":{\"query\":\"river trails\",\"slop\":101}}}}')", '0 to 100'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$phrase\":{\"query\":\"river trails\",\"slop\":-1}}}}')", 'Not an integer of 0 or more'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"like\":\"\"}}}}')", 'a character other than %'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"like\":\"%\",\"escape\":\"ab\"}}}}')", 'one character'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"like\":\"a\",\"query\":\"a\"}}}}')", 'Not beside like'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{}}}}')", 'Not an object with a range'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{\"$eq\":39}}}}')", 'other conditions on an element than $gt, $gte, $lt and $lte'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{\"$gt\":38,\"$gte\":39}}}}')", 'A second bound on the same side'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{\"$gte\":38,\"$lt\":\"41\"}}}}')", 'The bounds have different types'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"_id\":{\"$elemMatch\":{\"$gt\":1}}}}')", 'The operator is not accepted on _id'),
        ("SELECT DISTINCT tenant FROM guide.shelf WHERE expr(by_shelf, '{}')", 'DISTINCT'),
        ("SELECT tenant, count(*) FROM guide.shelf WHERE expr(by_shelf, '{}') GROUP BY tenant", 'GROUP BY'),
        ("SELECT id FROM guide.shelf WHERE expr(by_shelf, '{}') PER PARTITION LIMIT 1", 'PER PARTITION LIMIT'),
        ("SELECT id FROM guide.shelf WHERE tenant = 'north' AND id = 1 AND expr(by_shelf, '{}')", 'restriction of the clustering columns'),
        ("SELECT id FROM guide.shelf WHERE expr(by_shelf, '{\"filter\":{\"_id\":\"north\"}}')", "can't be used on a table with clustering columns"),
    ]:
        try:
            session.execute(cql)
        except InvalidRequest as error:
            assert expected_error in str(error), (cql, error)
        else:
            raise AssertionError(f'accepted invalid query: {cql}')
    for name in ('words', 'sort', 'nearest', 'tenant'):
        cl = ConsistencyLevel.LOCAL_ONE if name == 'nearest' else ConsistencyLevel.LOCAL_QUORUM
        page = session.execute(SimpleStatement(queries[name], consistency_level=cl, fetch_size=1))
        assert not page.response_future.warnings, (name, page.response_future.warnings)
        if name == 'nearest':
            assert len(page.current_rows) == 3 and not page.has_more_pages
        assert formatted(list(page)) == out[name]
    text_stmt = session.prepare('SELECT id,doc FROM guide.books WHERE expr(by_book, ?) LIMIT 5')
    near_stmt = session.prepare(
        'SELECT id,doc FROM guide.books WHERE expr(by_book, ?) '
        "ORDER BY embedding ANN OF ? LIMIT 5 WITH ann_options = {'rerank_k': ?}")
    near_stmt.consistency_level = ConsistencyLevel.LOCAL_ONE
    fusion_warnings = []
    real_execute = session.execute
    def checked_execute(*args, **kwargs):
        res = real_execute(*args, **kwargs)
        if res.response_future.warnings:
            fusion_warnings.extend(res.response_future.warnings)
        return res
    session.execute = checked_execute
    try:
        retrieve(session, text_stmt, near_stmt, 'river trails', [1, 0, 0], {'price': {'$lte': 24}}, candidates=20)
    finally:
        session.execute = real_execute
    assert not fusion_warnings, fusion_warnings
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
