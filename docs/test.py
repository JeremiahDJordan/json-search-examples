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
        use_local_one = is_vector or label == 'countindex'
        stmt = SimpleStatement(query, consistency_level=ConsistencyLevel.LOCAL_ONE) if use_local_one else query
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
    # Wildcard text paths (attributes.*) on guide.specs
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"attributes.fabric":{"$match":"waterproof"}}}\')')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"attributes.shell":{"$phrase":"waterproof nylon"}}}\')')] == [3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"attributes.shell":{"$phrase":{"query":"nylon waterproof","slop":0}}}}\')')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"attributes.shell":{"$match":{"like":"%nyl%"}}}}\')')] == [3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"attributes.shell":{"$match":{"like":"%"}}}}\')')] == [3]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"$not":{"attributes.shell":{"$match":{"like":"%"}}}}}\')')) == [1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"attributes.shell":{"$match":{"query":"nyln","fuzzy":{"maxEdits":1}}}}}\')')] == [3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"sort":{"$search":{"path":"attributes.shell","query":"nyl","prefix":true}}}\') LIMIT 3')] == [3]
    # 499-byte member name works for word pattern and fuzzy; 500-byte name is refused
    name499 = 'n' * 499
    name500 = 'n' * 500
    assert list(session.execute(
        f'SELECT id FROM guide.specs WHERE expr(by_spec, \'{{"filter":{{"attributes.{name499}":{{"$match":{{"like":"%x"}}}}}}}}\')')) == []
    assert list(session.execute(
        f'SELECT id FROM guide.specs WHERE expr(by_spec, \'{{"filter":{{"attributes.{name499}":{{"$match":{{"query":"nylon","fuzzy":{{}}}}}}}}}}\')')) == []
    assert list(session.execute(
        f'SELECT id FROM guide.specs WHERE expr(by_spec, \'{{"filter":{{"attributes.{name500}":{{"$match":{{"like":"%"}}}}}}}}\')')) == []
    # $uuid vs plain string on guide.refs
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$uuid":"550E8400-E29B-41D4-A716-446655440000"}}}\')')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$like":"550e8400%"}}}\')')] == [2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$fuzzy":{"value":"550e8400-e29b-41d4-a716-446655440001","maxEdits":1}}}}\')')] == [2]
    # Limits and refusals for phrases, word patterns, $elemMatch, clustered tables, wildcard text paths and typed bounds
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
        ("SELECT id FROM guide.specs WHERE expr(by_spec, '{\"filter\":{\"attributes.*\":{\"$match\":\"waterproof\"}}}')", 'wildcard'),
        ("SELECT id FROM guide.specs WHERE expr(by_spec, '{\"filter\":{\"attributes.*\":{\"$phrase\":\"waterproof nylon\"}}}')", 'wildcard'),
        ("SELECT id FROM guide.specs WHERE expr(by_spec, '{\"sort\":{\"$search\":{\"path\":\"attributes.*\",\"query\":\"waterproof\"}}}') LIMIT 3", 'wildcard'),
        (f'SELECT id FROM guide.specs WHERE expr(by_spec, \'{{"filter":{{"attributes.{name500}":{{"$match":{{"like":"%x"}}}}}}}}\')', 'can have 499'),
        (f'SELECT id FROM guide.specs WHERE expr(by_spec, \'{{"filter":{{"attributes.{name500}":{{"$match":{{"query":"nylon","fuzzy":{{}}}}}}}}}}\')', 'can have 499'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"},"$lt":"z"}}}}\')', 'The bounds have different types'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$objectId":"0123456789abcdef01234567"},"$lt":"z"}}}}\')', 'The bounds have different types'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"},"$lt":{"$objectId":"0123456789abcdef01234567"}}}}}\')', 'The bounds have different types'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$date":1000},"$lt":2000}}}}\')', 'The bounds have different types'),
    ]:
        try:
            session.execute(cql)
        except InvalidRequest as error:
            assert expected_error in str(error), (cql, error)
        else:
            raise AssertionError(f'accepted invalid query: {cql}')
    # Extra disposable tables for wildcard option limits, 1024-byte term limit, full type sort order, and uuid _id
    def wait_schema(table, index=None):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if index is None:
                has_obj = bool(list(session.execute(
                    "SELECT table_name FROM system_schema.tables WHERE keyspace_name = 'guide' AND table_name = %s",
                    (table,))))
            else:
                has_obj = bool(list(session.execute(
                    "SELECT index_name FROM system_schema.indexes WHERE keyspace_name = 'guide' AND table_name = %s AND index_name = %s",
                    (table, index))))
            local = {r.schema_version for r in session.execute('SELECT schema_version FROM system.local')}
            peers = {r.schema_version for r in session.execute('SELECT schema_version FROM system.peers')}
            if has_obj and len(local | peers) == 1:
                return
            time.sleep(0.2)
        raise AssertionError(f'Schema did not reach all hosts for guide.{table} ({index})')

    try:
        session.execute('CREATE TABLE IF NOT EXISTS guide.attr_extra (id int PRIMARY KEY, doc text)')
        wait_schema('attr_extra')
        for opts, expected_error in [
            ("{'text_paths':'*'}", 'wildcard'),
            ("{'text_paths':'a.*.b'}", 'wildcard'),
            ("{'text_paths':'a.*.*'}", 'wildcard'),
            ("{'pattern_paths':'attributes.*'}", 'wildcard'),
            ("{'text_paths':'a','typing_paths':'a.*'}", 'must be in'),
        ]:
            try:
                session.execute(
                    f"CREATE CUSTOM INDEX bad_attr ON guide.attr_extra (doc) USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {opts}"
                )
            except InvalidRequest as error:
                assert expected_error in str(error), (opts, error)
            else:
                raise AssertionError(f'accepted invalid index options: {opts}')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_attr_extra ON guide.attr_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'attributes.*,attributes.code','typing_paths':'attributes.*',"
            "'index_analyzer':'english','index_analyzer.attributes.code':'whitespace'}"
        )
        wait_schema('attr_extra', 'by_attr_extra')
        session.execute(
            "INSERT INTO guide.attr_extra (id, doc) VALUES (1, "
            "'{\"attributes\":{\"code\":\"Run-1\",\"note\":\"Running Shoes\"}}')"
        )
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.attr_extra WHERE expr(by_attr_extra, \'{"filter":{"attributes.code":{"$match":"Run-1"}}}\')')] == [1]
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.attr_extra WHERE expr(by_attr_extra, \'{"filter":{"attributes.code":{"$match":"run-1"}}}\')')] == []
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.attr_extra WHERE expr(by_attr_extra, \'{"filter":{"attributes.note":{"$match":{"query":"runni","prefix":true}}}}\')')] == [1]

        session.execute('CREATE TABLE IF NOT EXISTS guide.attr_len (id int PRIMARY KEY, doc text)')
        wait_schema('attr_len')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_attr_len ON guide.attr_len (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'a.*','index_analyzer':'{\"tokenizer\":{\"name\":\"whitespace\",\"args\":{\"maxTokenLen\":\"2000\"}}}'}"
        )
        wait_schema('attr_len', 'by_attr_len')
        mname = 'n' * 100
        fits_word = 'x' * (1024 - 101)
        long_word = fits_word + 'x'
        res_fits = session.execute(
            'INSERT INTO guide.attr_len (id, doc) VALUES (1, %s)',
            (json.dumps({'a': {mname: fits_word}}),)
        )
        assert not (res_fits.response_future.warnings or []), res_fits.response_future.warnings
        res_long = session.execute(
            'INSERT INTO guide.attr_len (id, doc) VALUES (2, %s)',
            (json.dumps({'a': {mname: long_word}}),)
        )
        assert any('over the max term size' in w for w in (res_long.response_future.warnings or [])), res_long.response_future.warnings
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.attr_len WHERE expr(by_attr_len, %s)',
            (json.dumps({'filter': {f'a.{mname}': {'$match': fits_word}}}),))] == [1]
        try:
            session.execute(
                'SELECT id FROM guide.attr_len WHERE expr(by_attr_len, %s)',
                (json.dumps({'filter': {f'a.{mname}': {'$match': long_word}}}),))
        except InvalidRequest as error:
            assert 'more than 1024 bytes' in str(error), error
        else:
            raise AssertionError('accepted member+word over 1024 bytes in query')

        session.execute('CREATE TABLE IF NOT EXISTS guide.type_order (id int PRIMARY KEY, doc text)')
        wait_schema('type_order')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_type_order ON guide.type_order (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('type_order', 'by_type_order')
        # v1 UUIDs: later timestamp with smaller time_low sorts before earlier timestamp
        v1_later = '00000001-0001-11ef-8000-000000000000'
        v1_earlier = 'ffffffff-0000-11ef-8000-000000000000'
        oid1 = '0123456789abcdef01234567'
        oid2 = '8123456789abcdef01234567'
        type_docs = [
            (1, {}),
            (2, {'v': None}),
            (3, {'v': 1}),
            (4, {'v': oid1}),
            (5, {'v': {'a': 1}}),
            (6, {'v': [{'$uuid': v1_later}, {'$objectId': oid1}, oid1, {'$date': 1500}]}),
            (7, {'v': {'$uuid': v1_later}}),
            (8, {'v': {'$uuid': v1_earlier}}),
            (9, {'v': {'$objectId': oid1}}),
            (10, {'v': {'$objectId': oid2}}),
            (11, {'v': False}),
            (12, {'v': True}),
            (13, {'v': {'$date': 1000}}),
            (14, {'v': {'$date': 2000}}),
        ]
        for row_id, doc in type_docs:
            session.execute('INSERT INTO guide.type_order (id, doc) VALUES (%s, %s)', (row_id, json.dumps(doc)))
        asc_ids = [r.id for r in session.execute('SELECT id FROM guide.type_order WHERE expr(by_type_order, \'{"sort":{"v":1}}\')')]
        desc_ids = [r.id for r in session.execute('SELECT id FROM guide.type_order WHERE expr(by_type_order, \'{"sort":{"v":-1}}\')')]
        assert asc_ids == list(range(1, 15)), asc_ids
        assert desc_ids == list(range(14, 0, -1)), desc_ids
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$objectId': oid1.upper()}}}),))) == [6, 9]
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$like': '01234567%'}}}),))) == [4, 6]
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$gte': {'$uuid': v1_later}, '$lte': {'$uuid': v1_earlier}}}}),))) == [7, 8]
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$gt': {'$objectId': oid1}}}}),))) == [10]
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$gte': {'$date': 1000}, '$lt': {'$date': 2000}}}}),))) == [13]
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$elemMatch': {'$gte': {'$uuid': v1_later}, '$lte': {'$uuid': v1_earlier}}}}}),))] == [6]
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$elemMatch': {'$gte': {'$date': 1000}, '$lte': {'$date': 2000}}}}}),))] == [6]
        # Bare range with bounds of different types is two separate conditions and matches nothing
        assert list(session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$gte': {'$uuid': v1_later}, '$lt': 'z'}}}),))) == []

        session.execute('CREATE TABLE IF NOT EXISTS guide.uuid_ids (id uuid PRIMARY KEY, doc text)')
        wait_schema('uuid_ids')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_uuid_id ON guide.uuid_ids (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('uuid_ids', 'by_uuid_id')
        uid = '550e8400-e29b-41d4-a716-446655440000'
        session.execute(
            f"INSERT INTO guide.uuid_ids (id, doc) VALUES ({uid}, "
            f"'{{\"ref\":{{\"$uuid\":\"{uid}\"}}}}')"
        )
        for id_lit in (uid, {'$uuid': uid}):
            assert [str(r.id) for r in session.execute(
                'SELECT id FROM guide.uuid_ids WHERE expr(by_uuid_id, %s)',
                (json.dumps({'filter': {'_id': id_lit}}),))] == [uid]
        assert [str(r.id) for r in session.execute(
            'SELECT id FROM guide.uuid_ids WHERE expr(by_uuid_id, %s)',
            (json.dumps({'filter': {'_id': uid, 'ref': uid}}),))] == []
    finally:
        for tbl in ('attr_extra', 'attr_len', 'type_order', 'uuid_ids'):
            session.execute(f'DROP TABLE IF EXISTS guide.{tbl}')
    # Counts at LOCAL_ONE and LOCAL_QUORUM match for index-counted filters and row-reading filters
    count_queries = [
        # Covered by index counting
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":\"walk\"}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":\"walk\",\"price\":{\"$lte\":25}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"sale\":{\"$exists\":true}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":{\"$size\":2}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":{\"$in\":[\"river\",\"night\"]}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":\"trail\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"query\":\"trai\",\"prefix\":true}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"summary\":{\"$match\":{\"like\":\"%light%\"}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"like\":\"%\"}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"query\":\"rivver\",\"fuzzy\":{}}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$or\":[{\"price\":12},{\"price\":24}]}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$not\":{\"tags\":\"walk\"}}}')",
        "SELECT count(*) FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{\"$gte\":38,\"$lt\":41}}}}')",
        # Still reads rows
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$like\":\"River %\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$fuzzy\":\"River Birdsx\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$phrase\":\"river trails\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"location\":{\"$geoWithin\":{\"circle\":{\"center\":{\"lat\":52.37,\"lon\":4.9},\"radius\":2000}}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":[\"walk\",\"river\"]}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"edition\":{\"year\":2025,\"pages\":96}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"_id\":{\"$in\":[1,2,3]}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":\"walk\"}}') LIMIT 2",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":\"walk\"},\"sort\":{\"price\":1}}')",
        "SELECT count(*) FROM guide.shelf WHERE expr(by_shelf, '{\"filter\":{\"tags\":\"walk\"}}')",
    ]
    for cql in count_queries:
        one = session.execute(SimpleStatement(cql, consistency_level=ConsistencyLevel.LOCAL_ONE)).one().count
        quorum = session.execute(SimpleStatement(cql, consistency_level=ConsistencyLevel.LOCAL_QUORUM)).one().count
        assert one == quorum, (cql, one, quorum)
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
            elif 'USING TTL' in query:
                ttl_count = "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":\"Loan Copy\"}}')"
                one = session.execute(SimpleStatement(ttl_count, consistency_level=ConsistencyLevel.LOCAL_ONE)).one().count
                quorum = session.execute(SimpleStatement(ttl_count, consistency_level=ConsistencyLevel.LOCAL_QUORUM)).one().count
                assert one == quorum == 1, (one, quorum)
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
