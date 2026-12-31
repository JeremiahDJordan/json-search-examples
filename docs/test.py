"""Run the guide against a disposable guide keyspace, including all three clients."""
import difflib
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from examples.prereqs import check
check('python', 'java', 'node')

from cassandra import ConsistencyLevel, InvalidRequest, ReadFailure
from cassandra.cluster import NoHostAvailable
from cassandra.protocol import ConfigurationException, OverloadedErrorMessage, SyntaxException
from cassandra.query import SimpleStatement, UNSET_VALUE

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'examples'))
from connect import cluster
from facets import counts
from filter_builder import build_filter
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


def wait_agreement(session, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        local = {r.schema_version for r in session.execute('SELECT schema_version FROM system.local')}
        peers = {r.schema_version for r in session.execute('SELECT schema_version FROM system.peers')}
        if len(local | peers) == 1:
            return
        time.sleep(0.2)
    raise AssertionError('Schema versions did not converge across hosts')


def precreate_schema(session):
    dc = os.getenv('CASSANDRA_LOCAL_DC', 'datacenter1')
    rf = int(os.getenv('REPLICATION_FACTOR', '1'))
    files = ('start.cql', 'tenant.cql', 'analyzers.cql', 'attrs.cql', 'collect.cql',
             'people.cql', 'articles.cql', 'posts.cql', 'listings.cql', 'messages.cql', 'types.cql', 'places.cql')
    for name in files:
        for st in statements(name):
            if st.lstrip().upper().startswith(('CREATE ', 'ALTER ')):
                st = st.replace("'datacenter1':1", f"'{dc}':{rf}")
                session.execute(st)
                wait_agreement(session)


def run(session):
    precreate_schema(session)
    load(session)
    assert session.execute('SELECT count(*) FROM guide.shelf').one().count == 36
    out = {}
    first = statements('start.cql')[-1]
    assert queries['first'] == first + ';'
    out['start.cql'] = formatted(list(session.execute(first)))
    for label, query in queries.items():
        is_vector = 'ANN OF' in query or '"knn"' in query or '"$vector"' in query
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
            if 'score()' in query:
                # Exact BM25 scores shift when rows are overwritten before compaction; check order and positivity.
                scores = [r.score for r in rows]
                assert rows[0]._fields == ('id', 'score') and [r.id for r in rows] == [1, 2, 3], rows
                assert scores[0] > scores[1] > 0 and abs(scores[1] - scores[2]) < 1e-6, scores
                out[label] = json.loads((HERE / 'expected.json').read_text())[label]
            else:
                out[label] = formatted(rows)

    # Filter table (Chapter 03) — run by the exact instruction above the table, without extra parens
    out['filters'] = []
    for _, condition in filters:
        cql = f'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND {condition}'
        ids = sorted(r.id for r in session.execute(cql))
        out['filters'].append(', '.join(map(str, ids)))

    # Consistency levels across CQL sort, CQL ANN OF, OpenSearch knn, and Data API $vector
    da_vector = "SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"tags\":\"river\"},\"sort\":{\"$vector\":[1,0,0]}}') LIMIT 3"
    da_binary = "SELECT id FROM guide.books WHERE expr(by_book, '{\"sort\":{\"$vector\":{\"$binary\":\"P4AAAAAAAAAAAAAA\"}}}') LIMIT 3"
    for cl in ['ONE', 'LOCAL_ONE', 'QUORUM', 'LOCAL_QUORUM', 'ALL']:
        for label, cql, expected_out in [
            ('sort', queries['sort'], out['sort']),
            ('nearest', queries['nearest'], out['nearest']),
            ('osknn', queries['osknn'], out['osknn']),
            ('da_vector', da_vector, out['filtered']),
        ]:
            query = SimpleStatement(cql, consistency_level=getattr(ConsistencyLevel, cl), fetch_size=2)
            result = session.execute(query)
            assert formatted(list(result)) == expected_out, (cl, label)
            warnings = result.response_future.warnings or []
            if label == 'sort' or cl in ('ONE', 'LOCAL_ONE'):
                assert not warnings, (cl, label, warnings)
            else:
                assert any('Downgrading the consistency level to ' in w for w in warnings), (cl, label, warnings)
    assert formatted(list(session.execute(SimpleStatement(da_binary, consistency_level=ConsistencyLevel.LOCAL_ONE)))) == out['nearest']

    for cl in (ConsistencyLevel.SERIAL, ConsistencyLevel.LOCAL_SERIAL):
        assert formatted(list(session.execute(SimpleStatement(queries['sort'], consistency_level=cl)))) == out['sort']
        try:
            session.execute(SimpleStatement(queries['pinned'], consistency_level=cl))
        except InvalidRequest as error:
            assert "A sorted query on a JSON index can't be read at" in str(error), error
        else:
            raise AssertionError('accepted a sorted named partition at serial consistency')
        for label, cql in [('nearest', queries['nearest']), ('osknn', queries['osknn']), ('da_vector', da_vector)]:
            try:
                session.execute(SimpleStatement(cql, consistency_level=cl))
            except InvalidRequest as error:
                assert 'Top-K queries can only be run with consistency level ONE/LOCAL_ONE' in str(error), error
            else:
                raise AssertionError(f'accepted {label} at {cl}')

    # Typed bind markers in CQL (Chapter 11)
    p_text = session.prepare('SELECT id FROM guide.books WHERE doc.tags = (text) ? ORDER BY doc.price LIMIT 5')
    p_double = session.prepare('SELECT doc FROM guide.books WHERE doc.price <= (double) ?')
    p_int = session.prepare('SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.price < (int) ?')
    p_bool = session.prepare('SELECT id FROM guide.listings WHERE doc.inStock = (boolean) ? ORDER BY doc.name')
    p_in = session.prepare('SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.tags IN (list<text>) ?')
    p_in_int = session.prepare('SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.sale IN (list<int>) ?')
    p_uuid = session.prepare('SELECT id FROM guide.refs WHERE doc.ref = (uuid) ?')
    p_ts = session.prepare('SELECT id FROM guide.books WHERE doc.published > (timestamp) ?')
    assert [r.id for r in session.execute(p_int, (18,))] == [1]
    assert [r.id for r in session.execute(p_bool, (False,))] == [6, 5]
    assert sorted(r.id for r in session.execute(p_in, (['river', 'night'],))) == [1, 2, 3]
    assert [r.id for r in session.execute(p_uuid, (uuid.UUID('550e8400-e29b-41d4-a716-446655440000'),))] == [1]
    assert list(session.execute(p_ts, (datetime(2025, 5, 1, tzinfo=timezone.utc),))) == []
    # Null, unset and NaN bind values are refused
    for stmt, vals in [
        (p_text, (None,)),
        (p_text, (UNSET_VALUE,)),
        (p_double, (float('nan'),)),
        (p_in_int, ([None],)),
    ]:
        try:
            session.execute(stmt, vals)
        except InvalidRequest:
            pass
        else:
            raise AssertionError(f'accepted invalid bind value: {vals}')

    # ANN prepared statements (CQL typed positional + expr named)
    positional, named = map(session.prepare, statements('ann.cql'))
    positional.consistency_level = ConsistencyLevel.LOCAL_ONE
    named.consistency_level = ConsistencyLevel.LOCAL_ONE
    vector = [1.0, 0.0, 0.0]
    for k in (0, -1, 3, 20, UNSET_VALUE):
        bound_pos = positional.bind(('river', vector, 3, k))
        bound_pos.fetch_size = 1
        res_pos = session.execute(bound_pos)
        assert not res_pos.has_more_pages and not res_pos.response_future.warnings
        assert formatted(res_pos.current_rows) == out['filtered']
        for expr_obj, label in [({}, 'nearest'), ({'query': {'term': {'tags': 'river'}}}, 'filtered')]:
            bound_named = named.bind(dict(expression=json.dumps(expr_obj), embedding=vector, rows_wanted=3, k=k))
            bound_named.fetch_size = 1
            res_named = session.execute(bound_named)
            assert not res_named.has_more_pages and not res_named.response_future.warnings
            assert formatted(res_named.current_rows) == out[label]
    pruning = session.prepare("SELECT id FROM guide.books ORDER BY embedding ANN OF ? LIMIT 3 WITH ann_options = {'use_pruning': ?}")
    pruning.consistency_level = ConsistencyLevel.LOCAL_ONE
    for enabled in (True, False, UNSET_VALUE):
        result = session.execute(pruning, (vector, enabled))
        assert not result.response_future.warnings
        assert formatted(list(result)) == out['nearest']
    for statement, values, message in [
        (positional, ('river', vector, 3, 2), out['rerank']),
        (positional, ('river', vector, 3, None), 'Invalid null value of rerank_k'),
        (pruning, (vector, None), 'Invalid null value of use_pruning'),
    ]:
        try:
            session.execute(statement, values)
        except InvalidRequest as error:
            assert message in str(error), error
        else:
            raise AssertionError(f'accepted invalid ANN options in {values}')
    assert out['filtered'] == out['osknn']
    assert out['nearest'] == out['pruning']

    # Cross-language parity: CQL vs OpenSearch expr vs Data API expr
    parity_cases = [
        # (expected_ids, cql, opensearch_expr, data_api_expr)
        ([1],
         "SELECT id FROM guide.books WHERE doc.tags = 'river' AND doc.price < 20",
         '{"query":{"bool":{"filter":[{"term":{"tags":"river"}},{"range":{"price":{"lt":20}}}]}}}',
         '{"filter":{"tags":"river","price":{"$lt":20}}}'),
        ([1, 2, 3],
         "SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.tags IN ('river', 'night')",
         '{"query":{"bool":{"filter":[{"ids":{"values":[1,2,3]}},{"terms":{"tags":["river","night"]}}]}}}',
         '{"filter":{"_id":{"$in":[1,2,3]},"tags":{"$in":["river","night"]}}}'),
        ([1],
         "SELECT id FROM guide.books WHERE doc.tags = 'walk' AND doc.tags = 'river'",
         '{"query":{"bool":{"filter":[{"term":{"tags":"walk"}},{"term":{"tags":"river"}}]}}}',
         '{"filter":{"tags":{"$all":["walk","river"]}}}'),
        ([1, 3],
         "SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND NOT (doc.sale = 15)",
         '{"query":{"bool":{"filter":[{"ids":{"values":[1,2,3]}}],"must_not":[{"term":{"sale":15}}]}}}',
         '{"filter":{"_id":{"$in":[1,2,3]},"sale":{"$ne":15}}}'),
        ([1],
         "SELECT id FROM guide.books WHERE doc.title = 'River Trails'",
         '{"query":{"bool":{"filter":[{"term":{"title.keyword":"River Trails"}}]}}}',
         '{"filter":{"title":"River Trails"}}'),
        ([4],
         'SELECT id FROM guide.books WHERE doc."a&b" = 8 AND doc.edition.year = 2025',
         '{"query":{"bool":{"filter":[{"term":{"a&b":8}},{"term":{"edition.year":2025}}]}}}',
         '{"filter":{"a&&b":8,"edition.year":2025}}'),
        ([1, 2, 4],
         "SELECT id FROM guide.books WHERE doc.tags = 'walk' AND doc.price <= 20 ORDER BY doc.price LIMIT 5",
         '{"query":{"bool":{"filter":[{"term":{"tags":"walk"}},{"range":{"price":{"lte":20}}}]}},"sort":[{"price":"asc"}]}',
         '{"filter":{"tags":"walk","price":{"$lte":20}},"sort":{"price":1}}'),
    ]
    for exp_ids, cql, os_json, da_json in parity_cases:
        ordered = 'ORDER BY' in cql
        got_cql = [r.id for r in session.execute(cql)]
        limit = ' LIMIT 5' if 'LIMIT 5' in cql else ''
        got_os = [r.id for r in session.execute(f"SELECT id FROM guide.books WHERE expr(by_book, %s){limit}", (os_json,))]
        got_da = [r.id for r in session.execute(f"SELECT id FROM guide.books WHERE expr(by_book, %s){limit}", (da_json,))]
        if not ordered:
            got_cql, got_os, got_da = sorted(got_cql), sorted(got_os), sorted(got_da)
        assert got_cql == got_os == got_da == exp_ids, (cql, got_cql, got_os, got_da)

    # OpenSearch vs CQL comparison table (Chapter 09, all 10 rows)
    os_table_pairs = [
        (True,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"match":{"title":"river trails"}}}\') LIMIT 5',
         "SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'river trails' LIMIT 5 WITH bm25_options = {'operator': 'OR'}"),
        (False,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"match":{"title":{"query":"river trails","operator":"and"}}}]}}}\')',
         "SELECT id FROM guide.books WHERE doc.title : 'river trails'"),
        (True,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"multi_match":{"query":"walk birds","fields":["title^3","summary"],"type":"best_fields_per_word"}}}\') LIMIT 5',
         "SELECT id FROM guide.books ORDER BY (doc.title^3, doc.summary) BM25 OF 'walk birds' LIMIT 5 WITH bm25_options = {'operator': 'OR'}"),
        (False,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"term":{"title.keyword":"River Trails"}}]}} }\')',
         "SELECT id FROM guide.books WHERE doc.title = 'River Trails'"),
        (False,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"range":{"price":{"gte":12,"lt":20}}}]}}}\')',
         "SELECT id FROM guide.books WHERE doc.price >= 12 AND doc.price < 20"),
        (False,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"exists":{"field":"sale"}}]}} }\')',
         "SELECT id FROM guide.books WHERE doc.sale IS NOT NULL"),
        (False,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"prefix":{"title.keyword":"River "}}]}}}\')',
         "SELECT id FROM guide.books WHERE doc.title LIKE 'River %'"),
        (False,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"ids":{"values":[1,2,3]}}],"must_not":[{"term":{"sale":15}}]}}}\')',
         "SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND NOT (doc.sale = 15)"),
        (False,
         'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"match_phrase":{"title":"river trails"}}]}} }\')',
         'SELECT id FROM guide.books WHERE doc.title : \'"river trails"\''),
    ]
    for ordered, q_os, q_cql in os_table_pairs:
        got_os = [r.id for r in session.execute(q_os)]
        got_cql = [r.id for r in session.execute(q_cql)]
        if not ordered:
            got_os, got_cql = sorted(got_os), sorted(got_cql)
        assert got_os == got_cql and got_cql, (q_os, got_os, got_cql)
    assert len(list(session.execute('SELECT id FROM guide.books ORDER BY doc.price LIMIT 5 OFFSET 2'))) == 5
    # OpenSearch ranking limits: must without LIMIT is refused, filter without LIMIT succeeds
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"match":{"title":"river"}}]}} }\')')) == [1, 3]
    try:
        session.execute('SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"must":[{"match":{"title":"river"}}]}} }\')')
    except InvalidRequest as error:
        assert 'LIMIT' in str(error), error
    else:
        raise AssertionError('accepted OpenSearch must without LIMIT')

    # Data API vs CQL comparison table (Chapter 10, all 8 rows)
    da_table_pairs = [
        ('{"filter":{"tags":"river"}}', "SELECT id FROM guide.books WHERE doc.tags = 'river'"),
        ('{"filter":{"price":{"$eq":12}}}', "SELECT id FROM guide.books WHERE doc.price = 12"),
        ('{"filter":{"sale":{"$ne":15}}}', "SELECT id FROM guide.books WHERE NOT (doc.sale = 15)"),
        ('{"filter":{"price":{"$gt":18}}}', "SELECT id FROM guide.books WHERE doc.price > 18"),
        ('{"filter":{"tags":{"$in":["river","night"]}}}', "SELECT id FROM guide.books WHERE doc.tags IN ('river', 'night')"),
        ('{"filter":{"sale":{"$exists":true}}}', "SELECT id FROM guide.books WHERE doc.sale IS NOT MISSING"),
        ('{"filter":{"tags":{"$all":["walk","river"]}}}', "SELECT id FROM guide.books WHERE doc.tags = 'walk' AND doc.tags = 'river'"),
        ('{"filter":{"tags":{"$size":2}}}', "SELECT id FROM guide.books WHERE collection_count(doc.tags) = 2"),
        ('{"filter":{"$not":{"sale":{"$gt":10}}}}', "SELECT id FROM guide.books WHERE doc.sale <= 10"),
    ]
    for da_json, q_cql in da_table_pairs:
        got_da = sorted(r.id for r in session.execute('SELECT id FROM guide.books WHERE expr(by_book, %s)', (da_json,)))
        got_cql = sorted(r.id for r in session.execute(q_cql))
        assert got_da == got_cql, (da_json, got_da, got_cql)

    # Deliberate differences across CQL, OpenSearch and Data API (Chapter 08-10)
    # 1. Negating a range: CQL NOT and OpenSearch must_not include missing/null; Data API $not requires a value
    assert sorted(r.id for r in session.execute(
        "SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND NOT (doc.sale > 10)")) == [1, 3]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND expr(by_book, \'{"query":{"bool":{"must_not":[{"range":{"sale":{"gt":10}}}]}}}\')')) == [1, 3]
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND expr(by_book, \'{"filter":{"$not":{"sale":{"$gt":10}}}}\')')) == []
    # 2. != null vs $ne: null; = null vs CONTAINS null vs $eq: null vs $in: [null]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.sale != null")] == [2]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND expr(by_book, \'{"filter":{"sale":{"$ne":null}}}\')')) == [2, 3]
    assert list(session.execute("SELECT id FROM guide.books WHERE doc.notes = null")) == []
    assert [r.id for r in session.execute("SELECT id FROM guide.books WHERE doc.notes CONTAINS null")] == [4]
    assert list(session.execute('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"notes":{"$eq":null}}}\')')) == []
    assert [r.id for r in session.execute('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"notes":{"$in":[null]}}}\')')] == [4]
    # 3. Missing/null sort order: CQL & OpenSearch missing last; Data API missing first asc, last desc
    assert [r.id for r in session.execute("SELECT id FROM guide.books WHERE id IN (1, 2, 3) ORDER BY doc.sale")] == [2, 1, 3]
    assert [r.id for r in session.execute("SELECT id FROM guide.books WHERE id IN (1, 2, 3) ORDER BY doc.sale NULLS FIRST")] == [1, 3, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND expr(by_book, \'{"sort":[{"sale":"asc"}]}\')')] == [2, 1, 3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND expr(by_book, \'{"sort":[{"sale":{"order":"asc","missing":"_first"}}]}\')')] == [1, 3, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND expr(by_book, \'{"sort":{"sale":1}}\')')] == [3, 1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND expr(by_book, \'{"sort":{"sale":-1}}\')')] == [2, 1, 3]
    # 4. OpenSearch text term warning & .keyword; range on array
    warn_res = session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"term":{"title":"River Trails"}}]}} }\')')
    assert list(warn_res) == []
    assert any('title.keyword' in w for w in (warn_res.response_future.warnings or [])), warn_res.response_future.warnings
    assert sorted(r.id for r in session.execute(
        "SELECT id FROM guide.items WHERE doc.sizes CONTAINS >= 38 AND doc.sizes CONTAINS < 41")) == [1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"query":{"range":{"sizes":{"gte":38,"lt":41}}}}\')')] == [1]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.sale NOT IN (15)")] == []
    assert list(session.execute("SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.price CONTAINS 12")) == []
    assert [r.id for r in session.execute("SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.tags NOT CONTAINS 'river'")] == [2]
    assert sorted(r.id for r in session.execute("SELECT id FROM guide.items WHERE collection_count(doc.sizes) >= 2")) == [1, 2, 3]
    assert [r.id for r in session.execute("SELECT id FROM guide.books WHERE doc.edition = {'year': 2025, 'pages': 96}")] == [4]

    # Word search, phrases, ranking types, tie_breaker, patterns, fuzzy, score()
    assert [r.id for r in session.execute("SELECT id FROM guide.items WHERE doc.tags : 'TRAIL-10'")] == []
    assert [r.id for r in session.execute("SELECT id FROM guide.items WHERE doc.title = 'Running Shoes'")] == [1]
    assert [r.id for r in session.execute("SELECT id FROM guide.items ORDER BY doc.title")] == [4, 1, 2, 3]
    assert session.execute("SELECT count(*) FROM guide.items WHERE NOT (doc.title : 'the and')").one().count == 4
    assert [r.id for r in session.execute("SELECT id FROM guide.items WHERE (doc.title, doc.tags) : 'the and'")] == []
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.items ORDER BY (doc.title, doc.tags) BM25 OF 'the run trail-10' LIMIT 3")] == [1]
    # score() works with BM25 OF and ANN OF
    scored = list(session.execute(
        "SELECT id, score() FROM guide.books ORDER BY doc.title BM25 OF 'river trails' LIMIT 3 WITH bm25_options = {'operator': 'OR'}"))
    assert [r.id for r in scored] == [1, 2, 3] and scored[0][1] > scored[1][1] > 0, scored
    ann_scored = list(session.execute(SimpleStatement(
        "SELECT id, score() FROM guide.books ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3",
        consistency_level=ConsistencyLevel.LOCAL_ONE)))
    assert [r.id for r in ann_scored] == [1, 4, 10] and ann_scored[0][1] >= ann_scored[1][1], ann_scored
    # Short-word fuzzy: AUTO vs numeric fuzziness, TOKEN_FUZZY, FUZZY under NOT
    assert list(session.execute(
        "SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'mp' LIMIT 5 WITH bm25_options = {'fuzziness': 'AUTO'}")) == []
    assert sorted(r.id for r in session.execute(
        "SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'mp' LIMIT 5 WITH bm25_options = {'fuzziness': 1}")) == [7, 17, 29]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.books WHERE doc.title TOKEN_FUZZY 'mp' ~1 ORDER BY doc.price")] == [29, 17, 7]
    assert sorted(r.id for r in session.execute(
        "SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND NOT (doc.title FUZZY 'Rivver Trails' ~1)")) == [2, 3]
    # Words with digits, single trailing prefix letter, prefix + fuzziness, > 64 letters with fuzziness, cost$ parity
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.items ORDER BY doc.tags BM25 OF 'trail-11' LIMIT 5 WITH bm25_options = {'fuzziness': 1}")] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"query":{"match":{"tags":{"query":"trail-11","fuzziness":1}}}}\') LIMIT 5')] == [1]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'river t' LIMIT 5 WITH bm25_options = {'prefix': 'true'}")] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"match_bool_prefix":{"title":{"query":"river t","operator":"and"}}}}\') LIMIT 5')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"multi_match":{"query":"river t","fields":["title","summary"],"type":"best_fields_per_word","operator":"and","prefix":true}}}\') LIMIT 5')] == [1]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.books ORDER BY (doc.title, doc.summary) BM25 OF 'rivver tr' LIMIT 5 "
        "WITH bm25_options = {'prefix': 'true', 'fuzziness': 1}")] == [1]
    long65 = 'a' * 65
    assert list(session.execute(
        f"SELECT id FROM guide.books ORDER BY doc.title BM25 OF '{long65}' LIMIT 5 WITH bm25_options = {{'fuzziness': 1}}")) == []
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, %s) LIMIT 5',
        (json.dumps({'query': {'match': {'title': {'query': long65, 'fuzziness': 1}}}}),))) == []
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, %s) LIMIT 5',
        (json.dumps({'query': {'multi_match': {'query': long65, 'fields': ['title', 'summary'], 'fuzziness': 1}}}),))) == []
    assert [r.id for r in session.execute('SELECT id FROM guide.books WHERE doc."cost$" = 3')] == [4]
    assert [r.id for r in session.execute('SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"term":{"cost$":3}}}\')')] == [4]
    assert [r.id for r in session.execute('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"cost$":3}}\')')] == [4]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.articles ORDER BY (doc.title, doc.exact) BM25 OF 'running trail' LIMIT 2 "
        "WITH bm25_options = {'type': 'most_fields'}")] == [2]
    # Safe search-box input: bound : parses quotes/slop, while BM25 OF ? and OpenSearch match treat them as words
    p_colon = session.prepare("SELECT id FROM guide.books WHERE doc.title : ?")
    p_bm25 = session.prepare("SELECT id FROM guide.books ORDER BY doc.title BM25 OF ? LIMIT 5")
    p_expr = session.prepare("SELECT id FROM guide.books WHERE expr(by_book, ?) ORDER BY doc.price LIMIT 5")
    try:
        session.execute(p_colon, ('"a b"~999',))
    except InvalidRequest:
        pass
    else:
        raise AssertionError('accepted invalid slop inside bound : string')
    assert list(session.execute(p_bm25, ('"a b"~999',))) == []
    assert list(session.execute(p_expr, (build_filter(words='"a b"~999'),))) == []
    assert list(session.execute(p_expr, (build_filter(tag="' OR doc.price > 0 --"),))) == []
    assert [r.id for r in session.execute(p_expr, (build_filter(tag='walk', max_price=20, words='river trails'),))] == [1]
    for bad_kwargs in (
        {'tag': {'$ne': 'walk'}},
        {'words': ['river']},
        {'max_price': True},
        {'max_price': float('nan')},
        {'max_price': float('inf')},
    ):
        try:
            build_filter(**bad_kwargs)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError(f'build_filter accepted hostile input: {bad_kwargs}')
    # Collecting path (guide.notes): ranked, phrase boundary, TOKEN_LIKE '%'
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.notes ORDER BY doc.all BM25 OF 'river tarp' LIMIT 5")] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.notes WHERE doc.all : \'"dry shelter"\'')] == [1]
    assert list(session.execute(
        'SELECT id FROM guide.notes WHERE doc.all : \'"camp dry"~5\'')) == []
    assert list(session.execute(
        'SELECT id FROM guide.notes WHERE doc.all : \'"walk camp"~5\'')) == []
    assert sorted(r.id for r in session.execute("SELECT id FROM guide.notes WHERE doc.all TOKEN_LIKE '%'")) == [1, 2, 3]
    # Multi-path scoring types and tie_breaker
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.people ORDER BY (doc.first, doc.last) BM25 OF 'robin smith' LIMIT 2 "
        "WITH bm25_options = {'operator': 'OR', 'type': 'best_fields_per_word'}")] == [2, 1]
    assert out['perpath'] != out['crossfields']
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.articles ORDER BY (doc.title, doc.exact) BM25 OF 'running' LIMIT 2")] == [1, 2]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.articles ORDER BY (doc.title, doc.exact) BM25 OF 'running' LIMIT 2 "
        "WITH bm25_options = {'tie_breaker': 0.5}")] == [2, 1]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.articles ORDER BY (doc.title, doc.exact) BM25 OF 'running' LIMIT 2 "
        "WITH bm25_options = {'type': 'cross_fields', 'tie_breaker': 0.5}")] == [2, 1]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.articles ORDER BY (doc.title, doc.exact) BM25 OF 'running' LIMIT 2 "
        "WITH bm25_options = {'type': 'best_fields'}")] == [1, 2]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.articles ORDER BY (doc.title, doc.exact) BM25 OF 'running' LIMIT 2 "
        "WITH bm25_options = {'type': 'best_fields', 'tie_breaker': 0.5}")] == [2, 1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"query":{"multi_match":{"query":"running","fields":["title","exact"],"type":"best_fields","tie_breaker":0.5}}}\') LIMIT 2')] == [2, 1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"query":{"multi_match":{"query":"running","fields":["title","exact"],"type":"most_fields","tie_breaker":0}}}\') LIMIT 2')] == [1, 2]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.books ORDER BY (doc.title, doc.summary) BM25 OF 'read map' LIMIT 5")] == [17, 7]
    assert list(session.execute(
        "SELECT id FROM guide.books ORDER BY (doc.title, doc.summary) BM25 OF 'walk river' LIMIT 5 "
        "WITH bm25_options = {'type': 'best_fields'}")) == []
    # minimum_should_match in CQL BM25 OF and OpenSearch (including > word count, repeated words, different analyzers)
    for msm in ('3', "'75%'"):
        assert [r.id for r in session.execute(
            f"SELECT id FROM guide.items ORDER BY (doc.title, doc.tags) BM25 OF 'warm merino trail socks' LIMIT 5 "
            f"WITH bm25_options = {{'minimum_should_match': {msm}}}")] == [2], msm
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"bool":{"filter":[{"multi_match":{"query":"river trails walk camp","fields":["title","summary"],"type":"best_fields_per_word","minimum_should_match":"75%"}}]}}}\')')] == [1]
    for mm_type in ('best_fields', 'most_fields'):
        assert [r.id for r in session.execute(
            f"SELECT id FROM guide.items ORDER BY (doc.title, doc.tags) BM25 OF 'running shoes' LIMIT 5 "
            f"WITH bm25_options = {{'type': '{mm_type}'}}")] == [1], mm_type
        assert list(session.execute(
            f"SELECT id FROM guide.items ORDER BY (doc.title, doc.tags) BM25 OF 'running trail-10' LIMIT 5 "
            f"WITH bm25_options = {{'type': '{mm_type}'}}")) == [], mm_type
        assert [r.id for r in session.execute(
            f"SELECT id FROM guide.items ORDER BY (doc.title, doc.tags) BM25 OF 'running trail-10' LIMIT 5 "
            f"WITH bm25_options = {{'type': '{mm_type}', 'minimum_should_match': '75%'}}")] == [1], mm_type
        assert [r.id for r in session.execute(
            f'SELECT id FROM guide.items WHERE expr(by_item, \'{{"query":{{"multi_match":{{"query":"running trail-10","fields":["title","tags"],"type":"{mm_type}","minimum_should_match":"75%"}}}}}}\') LIMIT 5')] == [1], mm_type
        assert list(session.execute(
            f'SELECT id FROM guide.items WHERE expr(by_item, \'{{"query":{{"multi_match":{{"query":"running trail-10","fields":["title","tags"],"type":"{mm_type}","operator":"and"}}}}}}\') LIMIT 5')) == [], mm_type
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"query":{"multi_match":{"query":"running trail-10","fields":["title","tags"],"type":"best_fields_per_word"}}}\') LIMIT 5')] == [1, 2]
    assert sorted(r.id for r in session.execute(
        "SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'river river trails' LIMIT 5 "
        "WITH bm25_options = {'minimum_should_match': 2}")) == [1, 3]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"match":{"title":{"query":"river river trails","minimum_should_match":2}}}}\') LIMIT 5')) == [1, 3]
    for msm_over_q in [
        "SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'river trails' LIMIT 5 WITH bm25_options = {'minimum_should_match': 3}",
        "SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'river river' LIMIT 5 WITH bm25_options = {'minimum_should_match': 3}",
        "SELECT id FROM guide.books ORDER BY (doc.title, doc.summary) BM25 OF 'river trails' LIMIT 5 WITH bm25_options = {'type': 'best_fields', 'minimum_should_match': 3}",
        "SELECT id FROM guide.books ORDER BY (doc.title, doc.summary) BM25 OF 'river trails' LIMIT 5 WITH bm25_options = {'type': 'most_fields', 'minimum_should_match': 3}",
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"match":{"title":{"query":"river trails","minimum_should_match":3}}}}\') LIMIT 5',
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"multi_match":{"query":"river trails","fields":["title","summary"],"type":"best_fields","minimum_should_match":3}}}\') LIMIT 5',
    ]:
        assert list(session.execute(msm_over_q)) == [], msm_over_q
    # Ranked phrases in OpenSearch (match_phrase and multi_match type phrase)
    phrase_scored = list(session.execute(
        'SELECT id, score() FROM guide.posts WHERE expr(by_post, \'{"query":{"match_phrase":{"title":{"query":"winter trail","slop":4}}}}\') LIMIT 5'))
    assert [r.id for r in phrase_scored] == [1, 2] and phrase_scored[0].score > phrase_scored[1].score > 0, phrase_scored
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"query":{"multi_match":{"query":"river trails","fields":["title","summary"],"type":"phrase"}}}\') LIMIT 5')] == [1]
    # Phrases: slop, swapped words, stop-word gap, array boundary, negation
    assert list(session.execute('SELECT id FROM guide.books WHERE doc.summary : \'"safe route"~0\'')) == []
    assert list(session.execute('SELECT id FROM guide.books WHERE doc.title : \'"trails river"~1\'')) == []
    assert [r.id for r in session.execute('SELECT id FROM guide.books WHERE doc.title : \'"trails river"~2\'')] == [1]
    assert [r.id for r in session.execute('SELECT id FROM guide.books WHERE doc.summary : \'"walk the rocky"\'')] == [4]
    assert list(session.execute('SELECT id FROM guide.items WHERE doc.tags : \'"trail-10 gore-tex"\'')) == []
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND NOT (doc.title : \'"river trails"\')')) == [2, 3]
    # Word patterns & stemming caveat
    assert [r.id for r in session.execute("SELECT id FROM guide.books WHERE doc.summary TOKEN_LIKE '%LIGHT%' ORDER BY doc.price")] == [23, 5, 34]
    assert [r.id for r in session.execute("SELECT id FROM guide.items WHERE NOT (doc.tags TOKEN_LIKE '%')")] == [4]
    assert [r.id for r in session.execute("SELECT id FROM guide.items WHERE doc.tags TOKEN_REGEX '.*' ORDER BY doc.title")] == [1, 2, 3]
    assert [r.id for r in session.execute("SELECT id FROM guide.items WHERE NOT (doc.tags TOKEN_REGEX '.*')")] == [4]
    assert list(session.execute("SELECT id FROM guide.books WHERE doc.title TOKEN_REGEX 'Tra(il|ck)'")) == []
    assert list(session.execute("SELECT id FROM guide.articles WHERE doc.title TOKEN_LIKE '%unn%'")) == []
    assert [r.id for r in session.execute("SELECT id FROM guide.articles WHERE doc.exact TOKEN_LIKE '%unn%'")] == [2]
    assert [r.id for r in session.execute("SELECT id FROM guide.articles WHERE doc.exact TOKEN_REGEX '.*unn.*'")] == [2]
    assert list(session.execute("SELECT id FROM guide.books WHERE doc.title TOKEN_LIKE '%ails'")) == []
    # Whole-string REGEX, LIKE, NOT LIKE, $uuid exclusion
    assert sorted(r.id for r in session.execute("SELECT id FROM guide.books WHERE doc.title REGEX 'River .*'")) == [1, 3]
    assert list(session.execute("SELECT id FROM guide.books WHERE doc.title REGEX 'river .*'")) == []
    assert [r.id for r in session.execute("SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.title NOT LIKE 'River %'")] == [2]
    assert [r.id for r in session.execute("SELECT id FROM guide.refs WHERE doc.ref REGEX '.*'")] == [2]
    assert [r.id for r in session.execute("SELECT id FROM guide.refs WHERE NOT (doc.ref REGEX '.*')")] == [1]
    assert [r.id for r in session.execute("SELECT id FROM guide.refs WHERE doc.ref LIKE '550e8400%'")] == [2]
    assert [r.id for r in session.execute("SELECT id FROM guide.refs WHERE doc.ref FUZZY '550e8400-e29b-41d4-a716-446655440001' ~1")] == [2]

    # Paging over ties, 8 sort fields, key columns, clustered table paging & token range
    def paged_ids(cql, fetch_size=2):
        stmt = SimpleStatement(cql, fetch_size=fetch_size)
        rows, pages, state = [], 0, None
        while True:
            page = session.execute(stmt, paging_state=state)
            pages += 1
            rows.extend(r[0] for r in page.current_rows)
            state = page.paging_state
            if not state:
                return rows, pages

    listing_rows, listing_pages = paged_ids(queries['shoplist'], fetch_size=2)
    assert listing_rows == [2, 1, 4, 3, 5, 6] and listing_pages >= 3
    tie_rows, tie_pages = paged_ids("SELECT id FROM guide.books WHERE doc.price = 25 ORDER BY doc.price DESC, doc.title", fetch_size=2)
    assert tie_rows == [32, 11, 22] and tie_pages >= 2
    eight = ', '.join(f'doc.f{i} {"ASC" if i % 2 == 0 else "DESC"}' for i in range(8))
    assert len(list(session.execute(f'SELECT id FROM guide.books ORDER BY {eight} LIMIT 3'))) == 3
    key_asc, _ = paged_ids("SELECT id FROM guide.books WHERE doc.price = 25 ORDER BY doc.price, id", fetch_size=2)
    key_desc, _ = paged_ids("SELECT id FROM guide.books WHERE doc.price = 25 ORDER BY doc.price, id DESC", fetch_size=2)
    assert key_asc == [11, 22, 32] and key_desc == [32, 22, 11]
    msg_asc, msg_pages = paged_ids(
        "SELECT sent FROM guide.messages WHERE channel IN ('news', 'alerts') AND doc.text : 'sale' ORDER BY sent", fetch_size=2)
    assert [str(t) for t in msg_asc] == [
        '2025-05-01 09:00:00', '2025-05-02 08:15:00', '2025-05-03 14:00:00', '2025-05-04 07:00:00'] and msg_pages >= 2
    # Clustered table whole-table paging and token range
    shelf_stmt = SimpleStatement("SELECT tenant, id FROM guide.shelf ORDER BY doc.published DESC LIMIT 5", fetch_size=2)
    shelf_pages, shelf_rows, state = 0, [], None
    while True:
        page = session.execute(shelf_stmt, paging_state=state)
        shelf_pages += 1
        shelf_rows.extend((r.tenant, r.id) for r in page.current_rows)
        state = page.paging_state
        if not state:
            break
    assert shelf_pages >= 3 and shelf_rows == [('south', 36), ('north', 35), ('south', 34), ('north', 33), ('south', 32)]
    assert session.execute(
        "SELECT count(*) FROM guide.shelf WHERE token(tenant) >= -9223372036854775808 AND expr(by_shelf, '{}')"
    ).one().count == 36
    # Wildcard text path (attributes.*) on guide.specs
    assert [r.id for r in session.execute("SELECT id FROM guide.specs WHERE doc.attributes.fabric : 'waterproof'")] == [1]
    assert [r.id for r in session.execute('SELECT id FROM guide.specs WHERE doc.attributes.shell : \'"waterproof nylon"\'')] == [3]
    assert [r.id for r in session.execute("SELECT id FROM guide.specs WHERE doc.attributes.shell TOKEN_LIKE '%nyl%'")] == [3]
    assert sorted(r.id for r in session.execute("SELECT id FROM guide.specs WHERE NOT (doc.attributes.shell TOKEN_LIKE '%')")) == [1, 2]
    assert [r.id for r in session.execute("SELECT id FROM guide.specs WHERE doc.attributes.shell TOKEN_FUZZY 'nyln' ~1")] == [3]
    assert [r.id for r in session.execute(
        "SELECT id FROM guide.specs ORDER BY doc.attributes.shell BM25 OF 'nyl' LIMIT 3 WITH bm25_options = {'prefix': 'true'}")] == [3]
    name499, name500 = 'n' * 499, 'n' * 500
    assert list(session.execute(f"SELECT id FROM guide.specs WHERE doc.attributes.{name499} TOKEN_LIKE '%x'")) == []
    assert list(session.execute(f"SELECT id FROM guide.specs WHERE doc.attributes.{name500} TOKEN_LIKE '%'")) == []

    # Refusals named in the guide across CQL, OpenSearch and Data API (plus rejecting internal form)
    for cql, expected_error in [
        ("SELECT id FROM guide.books WHERE NOT doc.price = 25", ''),
        ("SELECT id FROM guide.books WHERE doc.tags IN ?", 'list<text>'),
        ("SELECT id FROM guide.books WHERE doc.\"_id\" = 1", 'key column'),
        ("SELECT id FROM guide.books WHERE doc.\"$x\" = 1", '$'),
        ("SELECT id FROM guide.books WHERE doc.tags[-1] = 'walk'", 'first place is 0'),
        ('SELECT id FROM guide.books WHERE doc.title : \'"river trails"~101\'', '0 to 100'),
        ("SELECT id FROM guide.books WHERE doc.title TOKEN_LIKE ''", "Can't search with the index by_book. The pattern is empty"),
        ("SELECT FACET(doc.tags) FROM guide.books", "in WHERE and ORDER BY"),
        ("SELECT id FROM guide.books FACET BY doc.tags", "in WHERE and ORDER BY"),
        ("SELECT id FROM guide.books GROUP BY doc.price", "Group by is currently only supported on the columns of the PRIMARY KEY, got doc.price"),
        ("SELECT id FROM guide.books GROUP BY doc.author.name", "Group by is currently only supported on the columns of the PRIMARY KEY, got doc.author.name"),
        ("SELECT id FROM guide.books WHERE id IN (1, 2, 3) AND doc.price = 12 OR doc.price = 24",
         "id IN (1, 2, 3) can't be in an OR or a NOT with a condition on a document path. A condition on the partition key can stand beside them, as in id = 1 AND (doc.a = 1 OR doc.b = 2)"),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"bool\":{\"filter\":[{\"term\":{\"tags\":\"walk\"}}],\"should\":[{\"term\":{\"price\":12}}],\"minimum_should_match\":0}}}')", 'minimum_should_match'),
        ("SELECT id FROM guide.items ORDER BY (doc.title, doc.tags) BM25 OF 'warm merino' LIMIT 5 WITH bm25_options = {'minimum_should_match': 0}", '1%'),
        ("SELECT id FROM guide.items ORDER BY (doc.title, doc.tags) BM25 OF 'warm merino' LIMIT 5 WITH bm25_options = {'minimum_should_match': '0%'}", '1%'),
        ("SELECT id FROM guide.books WHERE doc.title REGEX '(?i)river'", '(?'),
        ("SELECT id FROM guide.books WHERE doc.title REGEX '(a)\\1'", 'backreference'),
        (f"SELECT id FROM guide.books WHERE doc.title REGEX '{'a' * 1001}'", '1000'),
        ("SELECT id FROM guide.books WHERE doc.title TOKEN_REGEX '(?i)river'", '(?'),
        ("SELECT id FROM guide.books WHERE doc.title ORDER BY doc.f1, doc.f2, doc.f3, doc.f4, doc.f5, doc.f6, doc.f7, doc.f8, doc.f9", ''),
        ("SELECT id FROM guide.books ORDER BY doc.f1, doc.f2, doc.f3, doc.f4, doc.f5, doc.f6, doc.f7, doc.f8, doc.f9", '8'),
        ("SELECT id FROM guide.books ORDER BY id", ''),
        ("SELECT sent FROM guide.messages WHERE doc.text : 'sale' ORDER BY sent DESC", 'named partitions'),
        ("SELECT id FROM guide.books ORDER BY (doc.title, doc.summary) BM25 OF 'river' LIMIT 5 WITH bm25_options = {'type': 'most_fields', 'tie_breaker': 0.3}", 'tie_breaker'),
        ("SELECT DISTINCT tenant FROM guide.shelf WHERE doc.tags = 'walk'", 'DISTINCT'),
        ("SELECT tenant, count(*) FROM guide.shelf WHERE doc.tags = 'walk' GROUP BY tenant", 'GROUP BY'),
        ("SELECT id FROM guide.shelf WHERE doc.tags = 'walk' PER PARTITION LIMIT 1", 'PER PARTITION LIMIT'),
        ("SELECT id FROM guide.shelf WHERE tenant = 'north' AND id = 1 AND doc.tags = 'walk'", 'clustering'),
        (f"SELECT id FROM guide.specs WHERE doc.attributes.{name500} TOKEN_LIKE '%x'", '499'),
        # OpenSearch refusals
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"match_all\":{}},\"size\":5}')", 'LIMIT'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"match_all\":{}},\"from\":5}')", 'OFFSET'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"match_all\":{}},\"_source\":[\"title\"]}')", '_source'),
        ("SELECT id FROM guide.posts WHERE expr(by_post, '{\"query\":{\"match_phrase\":{\"body\":\"packed snow\"}}}') LIMIT 5", "To rank by a phrase, include 'body' in phrase_paths"),
        ("SELECT id FROM guide.posts WHERE expr(by_post, '{\"query\":{\"match_phrase\":{\"title\":\"winter trail\"}}}')", 'LIMIT'),
        ("SELECT id FROM guide.articles WHERE expr(by_article, '{\"query\":{\"multi_match\":{\"query\":\"running\",\"fields\":[\"title\",\"exact\"],\"type\":\"phrase\",\"tie_breaker\":0.5}}}') LIMIT 2", 'tie_breaker'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"query\":{\"multi_match\":{\"query\":\"running trail-10\",\"fields\":[\"title\",\"tags\"],\"type\":\"cross_fields\"}}}') LIMIT 5", 'different analyzers'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"query\":{\"multi_match\":{\"query\":\"running trail-10\",\"fields\":[\"title\",\"tags\"],\"type\":\"best_fields_per_word\",\"operator\":\"and\"}}}') LIMIT 5", 'different analyzers'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"query\":{\"multi_match\":{\"query\":\"running trail-10\",\"fields\":[\"title\",\"tags\"],\"type\":\"best_fields_per_word\",\"minimum_should_match\":\"75%\"}}}') LIMIT 5", 'different analyzers'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"query\":{\"multi_match\":{\"query\":\"running tr\",\"fields\":[\"title\",\"tags\"],\"type\":\"best_fields_per_word\",\"prefix\":true}}}') LIMIT 5", 'different analyzers'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"bool\":{\"filter\":[{\"term\":{\"tags\":\"walk\"}}],\"should\":[{\"term\":{\"price\":12}}]}}}')", 'minimum_should_match'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"range\":{\"title\":{\"gte\":\"a\"}}}}')", 'title.keyword'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"knn\":{\"embedding\":{\"vector\":[1,0,0],\"k\":2}}}}') LIMIT 3", 'LIMIT'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"query\":{\"knn\":{\"embedding\":{\"vector\":[1,0,0],\"k\":3}}}}')", 'FACET'),
        ("SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"query\":{\"knn\":{\"embedding\":{\"vector\":[1,0,0],\"k\":3}}}}') LIMIT 3", 'count(*)'),
        # Data API & internal form refusals
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"v\":1,\"filter\":{\"price\":12}}')", 'Unknown key. Use an OpenSearch query or a Data API filter in expr() at v'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":\"river\"}}}')", 'Unknown operator'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"sale\":{\"$not\":{\"$gt\":10}}}}')", '$not goes around a condition with its field, as in {"$not": {"price": {"$gt": 20}}} at filter.sale.$not'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$and\":[]}}')", 'non-empty'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$or\":[]}}')", 'non-empty'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$nor\":[{\"price\":12}]}}')", 'Unknown operator'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$lexical\":\"river\"}}')", 'Unknown operator'),
        ("SELECT id FROM guide.books WHERE expr(by_book, '{\"sort\":{\"_id\":1}}')", '_id'),
        ("SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"sort\":{\"$vector\":[1,0,0]}}') LIMIT 3", 'count(*)'),
    ]:
        try:
            session.execute(cql)
        except (InvalidRequest, SyntaxException) as error:
            if expected_error:
                assert expected_error in str(error), (cql, error)
        else:
            raise AssertionError(f'accepted invalid query: {cql}')

    # Extra disposable tables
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
        # Wildcard options + second JSON index selection with included_indexes
        session.execute('CREATE TABLE IF NOT EXISTS guide.attr_extra (id int PRIMARY KEY, doc text)')
        wait_schema('attr_extra')
        for opts, expected_error in [
            ("{'text_paths':'*'}", 'wildcard'),
            ("{'text_paths':'a.*.b'}", 'wildcard'),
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
            "CREATE CUSTOM INDEX IF NOT EXISTS by_attr_std ON guide.attr_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'attributes.*','index_analyzer':'standard'}"
        )
        wait_schema('attr_extra', 'by_attr_std')
        session.execute(
            "INSERT INTO guide.attr_extra (id, doc) VALUES (1, "
            "'{\"attributes\":{\"code\":\"Run-1\",\"note\":\"Running Shoes\"}}')"
        )
        # Ambiguous word search across two JSON indexes fails until included_indexes picks one
        try:
            session.execute("SELECT id FROM guide.attr_extra WHERE doc.attributes.note : 'run'")
        except InvalidRequest as error:
            assert 'included_indexes' in str(error), error
        else:
            raise AssertionError('accepted ambiguous word search across two JSON indexes')
        assert [r.id for r in session.execute(
            "SELECT id FROM guide.attr_extra WHERE doc.attributes.note : 'run' WITH included_indexes = {by_attr_extra}")] == [1]
        assert [r.id for r in session.execute(
            "SELECT id FROM guide.attr_extra WHERE doc.attributes.note : 'run' WITH included_indexes = {by_attr_std}")] == []
        assert [r.id for r in session.execute(
            "SELECT id FROM guide.attr_extra WHERE doc.attributes.code : 'Run-1' WITH included_indexes = {by_attr_extra}")] == [1]

        # 1024-byte member+word limit warning on write, refusal on query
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
        res_fits = session.execute('INSERT INTO guide.attr_len (id, doc) VALUES (1, %s)', (json.dumps({'a': {mname: fits_word}}),))
        assert not (res_fits.response_future.warnings or [])
        res_long = session.execute('INSERT INTO guide.attr_len (id, doc) VALUES (2, %s)', (json.dumps({'a': {mname: long_word}}),))
        assert any('over the max term size' in w for w in (res_long.response_future.warnings or []))
        assert [r.id for r in session.execute(f"SELECT id FROM guide.attr_len WHERE doc.a.{mname} : %s", (fits_word,))] == [1]
        try:
            session.execute(f"SELECT id FROM guide.attr_len WHERE doc.a.{mname} : %s", (long_word,))
        except InvalidRequest as error:
            assert 'more than 1024 bytes' in str(error), error
        else:
            raise AssertionError('accepted member+word over 1024 bytes')

        # Type sort order: CQL (missing, null, objects, arrays last) vs Data API (missing, null, numbers, strings, objects, arrays, ...)
        session.execute('CREATE TABLE IF NOT EXISTS guide.type_order (id int PRIMARY KEY, doc text)')
        wait_schema('type_order')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_type_order ON guide.type_order (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('type_order', 'by_type_order')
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
            (7, {'v': {'$uuid': v1_earlier}}),
            (8, {'v': {'$uuid': v1_later}}),
            (9, {'v': {'$objectId': oid1}}),
            (10, {'v': {'$objectId': oid2}}),
            (11, {'v': False}),
            (12, {'v': True}),
            (13, {'v': {'$date': 1000}}),
            (14, {'v': {'$date': 2000}}),
        ]
        for row_id, doc in type_docs:
            session.execute('INSERT INTO guide.type_order (id, doc) VALUES (%s, %s)', (row_id, json.dumps(doc)))
        # Data API sort order
        assert [r.id for r in session.execute('SELECT id FROM guide.type_order WHERE expr(by_type_order, \'{"sort":{"v":1}}\')')] == list(range(1, 15))
        assert [r.id for r in session.execute('SELECT id FROM guide.type_order WHERE expr(by_type_order, \'{"sort":{"v":-1}}\')')] == list(range(14, 0, -1))
        # CQL sort order: scalars first (3, 4, 7..14), then missing/null/object/array (1, 2, 5, 6) last
        cql_asc = [r.id for r in session.execute('SELECT id FROM guide.type_order ORDER BY doc.v, id')]
        assert cql_asc == [3, 4, 7, 8, 9, 10, 11, 12, 13, 14, 1, 2, 5, 6], cql_asc
        cql_first = [r.id for r in session.execute('SELECT id FROM guide.type_order ORDER BY doc.v NULLS FIRST, id')]
        assert cql_first == [1, 2, 5, 6, 3, 4, 7, 8, 9, 10, 11, 12, 13, 14], cql_first
        # Typed filters: CQL UUID & timestamp, OpenSearch $objectId/$date/$uuid
        assert sorted(r.id for r in session.execute(
            f"SELECT id FROM guide.type_order WHERE doc.v >= {v1_earlier} AND doc.v <= {v1_later}")) == [7, 8]
        assert [r.id for r in session.execute(
            "SELECT id FROM guide.type_order WHERE doc.v >= (timestamp) 1000 AND doc.v < (timestamp) 2000")] == [13]
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'query': {'term': {'v': {'$objectId': oid1.upper()}}}}),))) == [6, 9]
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'query': {'range': {'v': {'gt': {'$objectId': oid1}}}}}),))] == [10]

        # UUID partition key across CQL, OpenSearch ids and Data API _id
        session.execute('CREATE TABLE IF NOT EXISTS guide.uuid_ids (id uuid PRIMARY KEY, doc text)')
        wait_schema('uuid_ids')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_uuid_id ON guide.uuid_ids (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('uuid_ids', 'by_uuid_id')
        uid = '550e8400-e29b-41d4-a716-446655440000'
        session.execute(f"INSERT INTO guide.uuid_ids (id, doc) VALUES ({uid}, '{{\"ref\":{{\"$uuid\":\"{uid}\"}}}}')")
        assert [str(r.id) for r in session.execute(f"SELECT id FROM guide.uuid_ids WHERE id = {uid} AND doc.ref = {uid}")] == [uid]
        assert [str(r.id) for r in session.execute(
            'SELECT id FROM guide.uuid_ids WHERE expr(by_uuid_id, %s)',
            (json.dumps({'query': {'ids': {'values': [uid]}}}),))] == [uid]
        assert [str(r.id) for r in session.execute(
            'SELECT id FROM guide.uuid_ids WHERE expr(by_uuid_id, %s)',
            (json.dumps({'filter': {'_id': uid}}),))] == [uid]

        # Collecting path options, refusals and indexed value types
        session.execute('CREATE TABLE IF NOT EXISTS guide.collect_extra (id int PRIMARY KEY, doc text)')
        wait_schema('collect_extra')
        for opts, expected_error in [
            ("{'text_paths':'title','sources.all':'title'}", 'must be in text_paths'),
            ("{'text_paths':'all','sources.all':'all'}", 'has sources itself'),
            ("{'text_paths':'all','sources.all':'title','typing_paths':'all'}", "can't be in typing_paths"),
            ("{'text_paths':'all','sources.all':'attr.*,attr.color'}", "can't stand for"),
        ]:
            try:
                session.execute(
                    f"CREATE CUSTOM INDEX bad_collect ON guide.collect_extra (doc) USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {opts}"
                )
            except (InvalidRequest, ConfigurationException) as error:
                assert expected_error in str(error), (opts, error)
            else:
                raise AssertionError(f'accepted invalid collecting options: {opts}')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_collect_extra ON guide.collect_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'all,title,stems',"
            "'sources.all':'title,body,price,ok,time,id,tags,attr.*',"
            "'sources.stems':'title','index_analyzer.stems':'english'}"
        )
        wait_schema('collect_extra', 'by_collect_extra')
        oid = '0123456789abcdef01234567'
        cuuid = 'cafe1234-0000-4000-8000-0000000000ab'
        for row_id, doc in [
            (1, '{"title":"Running red","price":12.50,"ok":true}'),
            (2, f'{{"price":[1e3],"time":{{"$date":1583064000000}},"id":{{"$uuid":"{cuuid}"}},"tags":[{{"$objectId":"{oid}"}},{{"$binary":"QUJD"}}]}}'),
            (3, '{"attr":{"a":"shoe","c":{"d":"deep"}},"tags":[["nested"]]}'),
            (4, '{"all":"blue","title":null}'),
        ]:
            session.execute('INSERT INTO guide.collect_extra (id, doc) VALUES (%s, %s)', (row_id, doc))
        assert [r.id for r in session.execute("SELECT id FROM guide.collect_extra WHERE doc.stems : 'run'")] == [1]
        assert list(session.execute("SELECT id FROM guide.collect_extra WHERE doc.all : 'run'")) == []
        assert [r.id for r in session.execute("SELECT id FROM guide.collect_extra WHERE doc.all : '12.50 true'")] == [1]
        assert list(session.execute("SELECT id FROM guide.collect_extra WHERE doc.all : '12.5'")) == []
        assert [r.id for r in session.execute("SELECT id FROM guide.collect_extra WHERE doc.all : '1e3'")] == [2]
        assert [r.id for r in session.execute('SELECT id FROM guide.collect_extra WHERE doc.all : \'"2020-03-01T12:00:00Z"\'')] == [2]
        assert [r.id for r in session.execute(f"SELECT id FROM guide.collect_extra WHERE doc.all : '{oid}'")] == [2]
        assert [r.id for r in session.execute("SELECT id FROM guide.collect_extra WHERE doc.all = 'blue'")] == [4]
        assert list(session.execute("SELECT id FROM guide.collect_extra WHERE doc.all : 'blue'")) == []

        # Clustering column stored DESC: ORDER BY sent ASC is still ascending
        session.execute(
            'CREATE TABLE IF NOT EXISTS guide.desc_msgs '
            '(channel text, sent int, doc text, PRIMARY KEY (channel, sent)) '
            'WITH CLUSTERING ORDER BY (sent DESC)'
        )
        wait_schema('desc_msgs')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_desc_msg ON guide.desc_msgs (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('desc_msgs', 'by_desc_msg')
        for seq in (1, 2, 3, 4):
            session.execute('INSERT INTO guide.desc_msgs (channel, sent, doc) VALUES (%s, %s, %s)', ('news', seq, json.dumps({'n': seq})))
        desc_asc, asc_pages = paged_ids("SELECT sent FROM guide.desc_msgs WHERE channel = 'news' AND doc.n >= 1 ORDER BY sent ASC", fetch_size=2)
        desc_desc, desc_pages = paged_ids("SELECT sent FROM guide.desc_msgs WHERE channel = 'news' AND doc.n >= 1 ORDER BY sent DESC", fetch_size=2)
        assert desc_asc == [1, 2, 3, 4] and asc_pages >= 2
        assert desc_desc == [4, 3, 2, 1] and desc_pages >= 2

        # REGEX on empty string, .*, .+, arrays, non-strings and pattern_paths
        session.execute('CREATE TABLE IF NOT EXISTS guide.regexp_extra (id int PRIMARY KEY, doc text)')
        wait_schema('regexp_extra')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_regexp_extra ON guide.regexp_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {'pattern_paths':'sku'}"
        )
        wait_schema('regexp_extra', 'by_regexp_extra')
        for row_id, doc in [
            (1, '{"sku":"MX-4410-B"}'), (2, '{"sku":""}'), (3, '{"sku":["","mx-4410"]}'),
            (4, '{"sku":4410}'), (5, '{"sku":null}'), (6, '{"other":"MX-4410"}'),
        ]:
            session.execute('INSERT INTO guide.regexp_extra (id, doc) VALUES (%s, %s)', (row_id, doc))
        assert [r.id for r in session.execute("SELECT id FROM guide.regexp_extra WHERE doc.sku REGEX 'MX-[0-9]{4}(-B)?'")] == [1]
        assert sorted(r.id for r in session.execute("SELECT id FROM guide.regexp_extra WHERE doc.sku REGEX '.*4410.*'")) == [1, 3]
        assert sorted(r.id for r in session.execute("SELECT id FROM guide.regexp_extra WHERE doc.sku REGEX ''")) == [2, 3]
        assert sorted(r.id for r in session.execute("SELECT id FROM guide.regexp_extra WHERE doc.sku REGEX '.*'")) == [1, 2, 3]
        assert sorted(r.id for r in session.execute("SELECT id FROM guide.regexp_extra WHERE NOT (doc.sku REGEX '.*')")) == [4, 5, 6]

        # phrase_paths, index counting vs row reading via query trace (CQL with included_indexes)
        assert [r.id for r in session.execute('SELECT id FROM guide.posts WHERE doc.body : \'"packed snow"\'')] == [1]
        session.execute('CREATE TABLE IF NOT EXISTS guide.phrase_extra (id int PRIMARY KEY, doc text)')
        wait_schema('phrase_extra')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_phrase_pos ON guide.phrase_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'title,body,tags,attr.*,all','sources.all':'title,body',"
            "'phrase_paths':'title,tags,attr.*,all','index_analyzer':'english'}"
        )
        wait_schema('phrase_extra', 'by_phrase_pos')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_phrase_nopos ON guide.phrase_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'title,body,tags,attr.*,all','sources.all':'title,body',"
            "'phrase_paths':'','index_analyzer':'english'}"
        )
        wait_schema('phrase_extra', 'by_phrase_nopos')
        filler160 = ' '.join(['pad'] * 160)
        for row_id, doc in [
            (1, '{"title":"safe the route","body":"packed snow","tags":["red shoes","blue hat"],"attr":{"shell":"waterproof nylon"}}'),
            (2, '{"title":"route safe","body":"snow packed","tags":["red","shoes"],"attr":{"shell":"nylon waterproof"}}'),
            (3, f'{{"title":"start {filler160} end","body":"other"}}'),
            (4, '{"other":"no text"}'),
        ]:
            session.execute('INSERT INTO guide.phrase_extra (id, doc) VALUES (%s, %s)', (row_id, doc))

        def trace_count(cql, params=()):
            stmt = SimpleStatement(cql, consistency_level=ConsistencyLevel.LOCAL_ONE)
            res = session.execute(stmt, params, trace=True)
            trace = res.get_query_trace(max_wait_sec=5.0)
            return res.one().count, '\n'.join(e.description or '' for e in trace.events)

        for cql, expected_cnt in [
            ('SELECT count(*) FROM guide.phrase_extra WHERE doc.title : \'"safe a route"\' WITH included_indexes = {by_phrase_pos}', 1),
            ('SELECT count(*) FROM guide.phrase_extra WHERE doc.attr.shell : \'"waterproof nylon"\' WITH included_indexes = {by_phrase_pos}', 1),
            ('SELECT count(*) FROM guide.phrase_extra WHERE doc.all : \'"packed snow"\' WITH included_indexes = {by_phrase_pos}', 1),
            ('SELECT count(*) FROM guide.phrase_extra WHERE doc.title : \'"safe a route"\' ORDER BY doc.title WITH included_indexes = {by_phrase_pos}', 1),
        ]:
            c, t = trace_count(cql)
            assert c == expected_cnt and 'JSON documents from lists' in t, (cql, c, t)
        for cql, expected_cnt in [
            ('SELECT count(*) FROM guide.phrase_extra WHERE doc.title : \'"safe a route"\' WITH included_indexes = {by_phrase_nopos}', 1),
            ('SELECT count(*) FROM guide.phrase_extra WHERE doc.body : \'"packed snow"\' WITH included_indexes = {by_phrase_pos}', 1),
            (f'SELECT count(*) FROM guide.phrase_extra WHERE doc.title : \'"start {filler160} end"~100\' WITH included_indexes = {{by_phrase_pos}}', 1),
        ]:
            c, t = trace_count(cql)
            assert c == expected_cnt and 'the lists cannot decide the filter' in t, (cql, c, t)
        try:
            session.execute(
                f'SELECT id FROM guide.phrase_extra WHERE expr(by_phrase_pos, \'{{"query":{{"match_phrase":{{"title":{{"query":"start {filler160} end","slop":100}}}}}}}}\') LIMIT 5'
            )
        except InvalidRequest:
            pass
        else:
            raise AssertionError('accepted ranked match_phrase with span + slop >= 256')

        # Clustered table with static column
        session.execute(
            'CREATE TABLE IF NOT EXISTS guide.static_shelf '
            '(tenant text, label text static, id int, doc text, PRIMARY KEY (tenant, id))'
        )
        wait_schema('static_shelf')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_static_shelf ON guide.static_shelf (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('static_shelf', 'by_static_shelf')
        session.execute("INSERT INTO guide.static_shelf (tenant, label, id, doc) VALUES ('north', 'North Shelf', 1, '{\"price\":12}')")
        session.execute("INSERT INTO guide.static_shelf (tenant, label, id, doc) VALUES ('north', 'North Shelf', 2, '{\"price\":24}')")
        session.execute("INSERT INTO guide.static_shelf (tenant, label) VALUES ('empty', 'Empty Shelf')")
        assert [(r.tenant, r.label, r.id) for r in session.execute(
            "SELECT tenant, label, id FROM guide.static_shelf ORDER BY doc.price DESC")] == [
            ('north', 'North Shelf', 2), ('north', 'North Shelf', 1)]
        assert list(session.execute(
            "SELECT tenant, label, id FROM guide.static_shelf WHERE tenant = 'empty' AND doc.price IS NOT MISSING")) == []
        assert session.execute("SELECT count(*) FROM guide.static_shelf WHERE expr(by_static_shelf, '{}')").one().count == 2
        try:
            session.execute("SELECT id FROM guide.static_shelf WHERE label = 'North Shelf' AND doc.price > 0")
        except InvalidRequest:
            pass
        else:
            raise AssertionError('accepted a filter on a static column beside a document path')

        # Geo functions in CQL and OpenSearch
        session.execute('CREATE TABLE IF NOT EXISTS guide.geo_extra (id int PRIMARY KEY, doc text)')
        wait_schema('geo_extra')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_geo_extra ON guide.geo_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('geo_extra', 'by_geo_extra')
        session.execute("INSERT INTO guide.geo_extra (id, doc) VALUES (1, '{\"place\":{\"lat\":52.37,\"lon\":4.9}}')")
        session.execute("INSERT INTO guide.geo_extra (id, doc) VALUES (2, '{\"place\":{\"type\":\"Point\",\"coordinates\":[10.75,59.91]}}')")
        session.execute("INSERT INTO guide.geo_extra (id, doc) VALUES (3, '{\"other\":1}')")
        assert [r.id for r in session.execute(
            "SELECT id FROM guide.geo_extra WHERE GEO_DISTANCE(doc.place, 'POINT (4.9 52.37)') < 2000")] == [1]
        assert sorted(r.id for r in session.execute(
            "SELECT id FROM guide.geo_extra WHERE NOT (GEO_DISTANCE(doc.place, 'POINT (4.9 52.37)') < 2000)")) == [2, 3]
        assert [r.id for r in session.execute(
            "SELECT id FROM guide.geo_extra WHERE GEO_WITHIN_BOX(doc.place, 'POINT (4.7 52.3)', 'POINT (5.0 52.4)')")] == [1]
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.geo_extra WHERE expr(by_geo_extra, \'{"query":{"geo_distance":{"distance":"2km","place":{"lat":52.37,"lon":4.9}}}}\')')] == [1]
        for bad_geo in [
            "SELECT id FROM guide.geo_extra WHERE GEO_CONTAINS(doc.place, 'POINT (4.9 52.37)')",
            "SELECT id FROM guide.geo_extra ORDER BY GEO_DISTANCE(doc.place, 'POINT (4.9 52.37)') LIMIT 2",
        ]:
            try:
                session.execute(bad_geo)
            except InvalidRequest:
                pass
            else:
                raise AssertionError(f'accepted unsupported geo query: {bad_geo}')
        # Ordinary table column beside a document path is refused (with or without ALLOW FILTERING)
        session.execute('CREATE TABLE IF NOT EXISTS guide.col_extra (id int PRIMARY KEY, flag int, doc text)')
        wait_schema('col_extra')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_col_extra ON guide.col_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex'"
        )
        wait_schema('col_extra', 'by_col_extra')
        session.execute("INSERT INTO guide.col_extra (id, flag, doc) VALUES (1, 1, '{\"price\":12}')")
        for col_q in (
            "SELECT id FROM guide.col_extra WHERE flag = 1 AND doc.price = 12",
            "SELECT id FROM guide.col_extra WHERE flag = 1 AND doc.price = 12 ALLOW FILTERING",
        ):
            try:
                session.execute(col_q)
            except InvalidRequest as error:
                assert 'Beside the conditions on documents' in str(error), (col_q, error)
            else:
                raise AssertionError(f'accepted ordinary column beside doc path: {col_q}')

        # All 10 built-in analyzers + custom JSON analyzer (Chapter 12)
        session.execute('CREATE TABLE IF NOT EXISTS guide.an_extra (id int PRIMARY KEY, doc text)')
        wait_schema('an_extra')
        an_opts = {
            'text_paths': 'p_std,p_sim,p_ws,p_stop,p_low,p_kw,p_en,p_fr,p_de,p_cjk,p_cust',
            'index_analyzer.p_std': 'standard',
            'index_analyzer.p_sim': 'simple',
            'index_analyzer.p_ws': 'whitespace',
            'index_analyzer.p_stop': 'stop',
            'index_analyzer.p_low': 'lowercase',
            'index_analyzer.p_kw': 'keyword',
            'index_analyzer.p_en': 'english',
            'index_analyzer.p_fr': 'french',
            'index_analyzer.p_de': 'german',
            'index_analyzer.p_cjk': 'cjk',
            'index_analyzer.p_cust': '{"tokenizer":{"name":"standard"},"filters":[{"name":"lowercase"},{"name":"asciifolding"}]}',
        }
        an_opt_str = ', '.join(f"'{k}':'{v}'" for k, v in an_opts.items())
        session.execute(
            f"CREATE CUSTOM INDEX IF NOT EXISTS by_an_extra ON guide.an_extra (doc) "
            f"USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {{{an_opt_str}}}"
        )
        wait_schema('an_extra', 'by_an_extra')
        session.execute('INSERT INTO guide.an_extra (id, doc) VALUES (1, %s)', (json.dumps({
            'p_std': 'The Trail-10 Running', 'p_sim': 'The Trail-10 Running',
            'p_ws': 'Trail-10 Running', 'p_stop': 'The Trail-10 Running',
            'p_low': 'Trail 10', 'p_kw': 'Trail 10',
            'p_en': "The dogs' running", 'p_fr': "L'arbre des forêts",
            'p_de': 'Die Häuser laufen', 'p_cjk': '東京タワー Tokyo',
            'p_cust': 'Café résumé', '_code': 'x', '1st': 9,
        }),))
        for cond, exp in [
            ("doc.p_std : 'the 10 running'", [1]), ("doc.p_std : 'run'", []),
            ("doc.p_sim : 'the trail'", [1]), ("doc.p_sim : '10'", []),
            ("doc.p_ws : 'Trail-10'", [1]), ("doc.p_ws : 'trail-10'", []),
            ("doc.p_stop : 'trail'", [1]), ("doc.p_stop : 'the'", []),
            ("doc.p_low : 'trail 10'", [1]), ("doc.p_low : 'trail'", []),
            ("doc.p_kw : 'Trail 10'", [1]), ("doc.p_kw : 'trail 10'", []),
            ("doc.p_en : 'dog run'", [1]), ("doc.p_fr : 'arbre foret'", [1]),
            ("doc.p_de : 'haus lauf'", [1]), ("doc.p_cjk : '東京 tokyo'", [1]),
            ("doc.p_cust : 'cafe resume'", [1]),
            ('doc."_code" = \'x\' AND doc."1st" = 9', [1]),
        ]:
            assert [r.id for r in session.execute(f'SELECT id FROM guide.an_extra WHERE {cond}')] == exp, cond

        # typing_paths on only one of two paths
        session.execute('CREATE TABLE IF NOT EXISTS guide.typ_extra (id int PRIMARY KEY, doc text)')
        wait_schema('typ_extra')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_typ_extra ON guide.typ_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'a,b','typing_paths':'a','index_analyzer':'english'}"
        )
        wait_schema('typ_extra', 'by_typ_extra')
        session.execute('INSERT INTO guide.typ_extra (id, doc) VALUES (1, \'{"a":"running","b":"other"}\')')
        session.execute('INSERT INTO guide.typ_extra (id, doc) VALUES (2, \'{"a":"other","b":"running"}\')')
        assert [r.id for r in session.execute(
            "SELECT id FROM guide.typ_extra ORDER BY (doc.a, doc.b) BM25 OF 'runn' LIMIT 5 WITH bm25_options = {'prefix': 'true'}")] == [1]
        assert sorted(r.id for r in session.execute(
            "SELECT id FROM guide.typ_extra ORDER BY (doc.a, doc.b) BM25 OF 'run' LIMIT 5 WITH bm25_options = {'prefix': 'true'}")) == [1, 2]

        # Every typed word counts for minimum_should_match, on paths and on ordinary columns
        session.execute('CREATE TABLE IF NOT EXISTS guide.min_extra (id int PRIMARY KEY, body text, doc text)')
        wait_schema('min_extra')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_min_doc ON guide.min_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {'text_paths': 'body'}")
        wait_schema('min_extra', 'by_min_doc')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_min_body ON guide.min_extra (body) "
            "USING 'StorageAttachedIndex' WITH OPTIONS = {'index_analyzer': 'standard'}")
        wait_schema('min_extra', 'by_min_body')
        for row_id, body in enumerate(('new york', 'new jersey', 'york jersey'), 1):
            session.execute('INSERT INTO guide.min_extra (id, body, doc) VALUES (%s, %s, %s)',
                            (row_id, body, json.dumps({'body': body})))
        for target in ('body', 'doc.body'):
            for minimum, want in (("'75%'", [1, 2]), ('3', [1, 2]), ('2', [1, 2, 3]), ('5', [])):
                got = sorted(r.id for r in session.execute(
                    f"SELECT id FROM guide.min_extra ORDER BY {target} BM25 OF 'new york new jersey' LIMIT 5 "
                    f"WITH bm25_options = {{'minimum_should_match': {minimum}}}"))
                assert got == want, (target, minimum, got)
    finally:
        for tbl in ('min_extra', 'attr_extra', 'attr_len', 'type_order', 'uuid_ids', 'collect_extra',
                    'desc_msgs', 'regexp_extra', 'phrase_extra', 'static_shelf', 'geo_extra',
                    'col_extra', 'an_extra', 'typ_extra'):
            session.execute(f'DROP TABLE IF EXISTS guide.{tbl}', timeout=60)

    # Counts at LOCAL_ONE and LOCAL_QUORUM match across CQL and expr
    count_queries = [
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{}')",
        "SELECT count(*) FROM guide.books WHERE doc.tags = 'walk'",
        "SELECT count(*) FROM guide.books WHERE doc.tags = 'walk' AND doc.price <= 25",
        "SELECT count(*) FROM guide.books WHERE doc.sale IS NOT MISSING",
        "SELECT count(*) FROM guide.books WHERE collection_count(doc.tags) = 2",
        "SELECT count(*) FROM guide.books WHERE doc.tags IN ('river', 'night')",
        "SELECT count(*) FROM guide.books WHERE doc.title : 'trail'",
        "SELECT count(*) FROM guide.books WHERE doc.summary TOKEN_LIKE '%light%'",
        "SELECT count(*) FROM guide.books WHERE doc.title TOKEN_REGEX 'tra(il|ck)'",
        "SELECT count(*) FROM guide.books WHERE doc.title TOKEN_FUZZY 'rivver' ~1",
        "SELECT count(*) FROM guide.books WHERE doc.title : '\"river trails\"'",
        "SELECT count(*) FROM guide.books WHERE NOT (doc.title : '\"river trails\"')",
        "SELECT count(*) FROM guide.books ORDER BY doc.title BM25 OF 'river trails' WITH bm25_options = {'operator': 'OR'}",
        "SELECT count(*) FROM guide.books WHERE doc.title LIKE 'River %'",
        "SELECT count(*) FROM guide.books WHERE doc.title REGEX 'River .*'",
        "SELECT count(*) FROM guide.books WHERE doc.title FUZZY 'River Birdsx' ~1",
        "SELECT count(*) FROM guide.books WHERE doc.tags = ['walk', 'river']",
        "SELECT count(*) FROM guide.books WHERE doc.tags = 'walk' LIMIT 2",
        "SELECT count(*) FROM guide.books WHERE doc.tags = 'walk' ORDER BY doc.price",
        "SELECT count(*) FROM guide.shelf WHERE doc.tags = 'walk'",
        "SELECT count(*) FROM guide.items WHERE expr(by_item, '{\"query\":{\"range\":{\"sizes\":{\"gte\":38,\"lt\":41}}}}')",
    ]
    for cql in count_queries:
        one = session.execute(SimpleStatement(cql, consistency_level=ConsistencyLevel.LOCAL_ONE)).one().count
        quorum = session.execute(SimpleStatement(cql, consistency_level=ConsistencyLevel.LOCAL_QUORUM)).one().count
        assert one == quorum, (cql, one, quorum)

    # Fusion helper without warnings, search.books safety check
    text_stmt = session.prepare(
        'SELECT id, doc FROM guide.books WHERE expr(by_book, ?) '
        "ORDER BY (doc.title, doc.summary) BM25 OF ? LIMIT 5 WITH bm25_options = {'operator': 'OR'}")
    near_stmt = session.prepare(
        'SELECT id, doc FROM guide.books WHERE expr(by_book, ?) '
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
        retrieve(session, text_stmt, near_stmt, 'river trails', [1, 0, 0], [{'range': {'price': {'lte': 24}}}], rerank_k=20)
    finally:
        session.execute = real_execute
    assert not fusion_warnings, fusion_warnings
    assert list(books(session, p_text, "kid's \"guide\"")) == [[]]
    try:
        list(books(session, p_text, {'$ne': 'walk'}))
        raise AssertionError('accepted a condition as a tag')
    except TypeError:
        pass

    # Live changes and TTL
    for name in ('changes.cql', 'expired.cql'):
        if name == 'expired.cql':
            time.sleep(3)
        results = []
        for query in statements(name):
            rows = list(session.execute(query))
            if query.startswith('SELECT'):
                results.append(formatted(rows))
            elif 'USING TTL' in query:
                ttl_count = "SELECT count(*) FROM guide.books WHERE doc.title = 'Loan Copy'"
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
                'filter_builder.py': [sys.executable, 'filter_builder.py'],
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
