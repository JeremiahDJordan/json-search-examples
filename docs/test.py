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
from cassandra.protocol import ConfigurationException, OverloadedErrorMessage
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
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$nor":[{"sale":{"$gt":20}}]}}\')')) == [1, 2, 3]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$nor":[{"sale":{"$gt":10}}]}}\')')) == [1, 3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"sort":{"$search":{"path":["title","tags"],"query":"the run trail-10","matchCriteria":"all"}}}\') LIMIT 3')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"title,tags":{"$match":"the and"}}}\')')] == []
    # $fuzzy works under $not and $nor
    for negated in (
        '{"filter":{"_id":{"$in":[1,2,3]},"$not":{"title":{"$fuzzy":{"value":"River Trials","maxEdits":1}}}}}',
        '{"filter":{"_id":{"$in":[1,2,3]},"$nor":[{"title":{"$fuzzy":{"value":"River Trials","maxEdits":1}}}]}}',
    ):
        assert sorted(r.id for r in session.execute(
            f"SELECT id FROM guide.books WHERE expr(by_book, '{negated}')")) == [2, 3]
    # exactEdits: short words in $match, $search and $fuzzy
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"mp","fuzzy":{}}}}}\')')) == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"mp","fuzzy":{"exactEdits":true}}}}\') LIMIT 5')] and \
        sorted(r.id for r in session.execute(
            'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"mp","fuzzy":{"exactEdits":true}}}}\') LIMIT 5')) == [7, 17, 29]
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"rvr","fuzzy":{}}}}}\')')) == []
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"rvr","fuzzy":{"exactEdits":true}}}}}\')')) == [1, 3]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"rvr","fuzzy":{"exactEdits":true}}}}\') LIMIT 5')) == [1, 3]
    # One-character word still allows no edits because at least one character must stay
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"r","fuzzy":{"exactEdits":true,"prefixLength":0}}}}}\')')) == []
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"tags":{"$fuzzy":{"value":"sa","exactEdits":false}}}}\')')) == []
    assert 4 in [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"tags":{"$fuzzy":{"value":"sa","exactEdits":true}}}}\')')]
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"tags":{"$fuzzy":{"value":"s","exactEdits":true,"prefixLength":0}}}}\')')) == []
    # Collecting path (guide.notes): cross-source match, ranked search, phrase boundary, any-word
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.notes WHERE expr(by_note, \'{"sort":{"$search":{"path":"all","query":"river tarp","matchCriteria":"all"}}}\') LIMIT 5')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.notes WHERE expr(by_note, \'{"filter":{"all":{"$phrase":"dry shelter"}}}\')')] == [1]
    assert list(session.execute(
        'SELECT id FROM guide.notes WHERE expr(by_note, \'{"filter":{"all":{"$phrase":{"query":"camp dry","slop":5}}}}\')')) == []
    assert list(session.execute(
        'SELECT id FROM guide.notes WHERE expr(by_note, \'{"filter":{"all":{"$phrase":{"query":"walk camp","slop":5}}}}\')')) == []
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.notes WHERE expr(by_note, \'{"filter":{"all":{"$match":{"like":"%"}}}}\')')) == [1, 2, 3]
    # Multi-path scoring types and tie_breaker (guide.people, guide.books, guide.articles)
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin smith","type":"best_fields_per_word"}}}\') LIMIT 2')] == [2, 1]
    assert out['perpath'] != out['crossfields']
    # tie_breaker on default and cross_fields, and most_fields on text indexed twice (guide.articles)
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running"}}}\') LIMIT 2')] == [1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","tie_breaker":0}}}\') LIMIT 2')] == [1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","tie_breaker":0.1}}}\') LIMIT 2')] == [1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","tie_breaker":0.5}}}\') LIMIT 2')] == [2, 1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","tie_breaker":1}}}\') LIMIT 2')] == [2, 1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","type":"cross_fields","tie_breaker":0.5}}}\') LIMIT 2')] == [2, 1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"maps","type":"cross_fields","tie_breaker":0.5}}}\') LIMIT 1')] == [17]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin smith","type":"cross_fields","tie_breaker":0.5,"matchCriteria":"all"}}}\') LIMIT 2')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin smith","type":"cross_fields","tie_breaker":1,"matchCriteria":"all"}}}\') LIMIT 2')] == [1]
    # best_fields vs default on guide.books: all-words single path, any-words single path, one path, one word
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"read map","matchCriteria":"all"}}}\') LIMIT 5')] == [17, 7]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"walk river","matchCriteria":"all","type":"best_fields"}}}\') LIMIT 5')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"walk river"}}}\') LIMIT 1')] == [1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"walk river","type":"best_fields"}}}\') LIMIT 1')] == [35]
    # With one path or one word, best_fields is the default search
    for expr_default, expr_best in [
        ('{"sort":{"$search":{"path":"title","query":"river trails"}}}',
         '{"sort":{"$search":{"path":"title","query":"river trails","type":"best_fields"}}}'),
        ('{"sort":{"$search":{"path":"title","query":"river trails","matchCriteria":"all"}}}',
         '{"sort":{"$search":{"path":"title","query":"river trails","matchCriteria":"all","type":"best_fields"}}}'),
        ('{"sort":{"$search":{"path":["title","summary"],"query":"river"}}}',
         '{"sort":{"$search":{"path":["title","summary"],"query":"river","type":"best_fields"}}}'),
        ('{"sort":{"$search":{"path":["title","summary"],"query":"river","matchCriteria":"all"}}}',
         '{"sort":{"$search":{"path":["title","summary"],"query":"river","matchCriteria":"all","type":"best_fields"}}}'),
    ]:
        assert [r.id for r in session.execute(f"SELECT id FROM guide.books WHERE expr(by_book, '{expr_default}') LIMIT 5")] == \
               [r.id for r in session.execute(f"SELECT id FROM guide.books WHERE expr(by_book, '{expr_best}') LIMIT 5")], expr_best
    # Multi-field sort: missing options in both directions, null tie, pages of 2 over ties, 8 fields, key columns
    for order_opt, missing_opt, title_dir, expected_ids in [
        ('asc', '_first', 1, [3, 1, 2]),
        ('asc', '_first', -1, [1, 3, 2]),
        ('asc', '_last', 1, [2, 3, 1]),
        ('asc', '_last', -1, [2, 1, 3]),
        ('desc', '_first', 1, [3, 1, 2]),
        ('desc', '_first', -1, [1, 3, 2]),
        ('desc', '_last', 1, [2, 3, 1]),
        ('desc', '_last', -1, [2, 1, 3]),
    ]:
        expr = json.dumps({
            'filter': {'_id': {'$in': [1, 2, 3]}},
            'sort': {'sale': {'order': order_opt, 'missing': missing_opt}, 'title': title_dir},
        })
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.books WHERE expr(by_book, %s)', (expr,))] == expected_ids, (order_opt, missing_opt, title_dir)
    # Objects and arrays share the place of missing values when it is named
    for edition, expected_ids in [({}, [2, 1, 4]), ({'missing': '_last'}, [4, 2, 1]), ({'missing': '_first'}, [4, 2, 1])]:
        expr = json.dumps({'filter': {'_id': {'$in': [1, 2, 4]}}, 'sort': {'edition': edition, 'title': 1}})
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.books WHERE expr(by_book, %s)', (expr,))] == expected_ids, edition
    # Default order in long form is asc; empty object is asc with default missing order (absent, null, 15)
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]}},"sort":{"sale":{}}}\')')] == [3, 1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]}},"sort":{"sale":{"order":"desc"}}}\')')] == [2, 1, 3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]}},"sort":{"sale":{"missing":"_last"},"title":-1}}\')')] == [2, 1, 3]
    # Pages of 2 over ties (guide.listings and guide.books)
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
    assert listing_rows == [2, 1, 4, 3, 5, 6] and listing_pages >= 3, (listing_rows, listing_pages)
    tie_rows, tie_pages = paged_ids(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"price":25},"sort":{"price":-1,"title":1}}\')',
        fetch_size=2)
    assert tie_rows == [32, 11, 22] and tie_pages >= 2, (tie_rows, tie_pages)
    # 8 sort fields accepted
    eight = json.dumps({'sort': {f'f{i}': 1 if i % 2 == 0 else -1 for i in range(8)}})
    assert len(list(session.execute('SELECT id FROM guide.books WHERE expr(by_book, %s) LIMIT 3', (eight,)))) == 3
    # Key column as second field (paged) and first on named partitions
    key_asc, _ = paged_ids(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"price":25},"sort":{"price":1,"$key.id":1}}\')',
        fetch_size=2)
    key_desc, _ = paged_ids(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"price":25},"sort":{"price":1,"$key.id":-1}}\')',
        fetch_size=2)
    assert key_asc == [11, 22, 32] and key_desc == [32, 22, 11], (key_asc, key_desc)
    msg_asc, msg_pages = paged_ids(
        "SELECT sent FROM guide.messages WHERE channel IN ('news','alerts') "
        "AND expr(by_message, '{\"filter\":{\"text\":{\"$match\":\"sale\"}},\"sort\":{\"$key.sent\":1}}')",
        fetch_size=2)
    assert [str(t) for t in msg_asc] == [
        '2025-05-01 09:00:00', '2025-05-02 08:15:00', '2025-05-03 14:00:00', '2025-05-04 07:00:00'] and msg_pages >= 2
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
    # Word regex in $match: whole word only, empty string, space, non-fixed start, .* any-word, $not and $nor
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"rai"}}}}\')')) == []
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":""}}}}\')')) == []
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"river trail"}}}}\')')) == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"summary":{"$match":{"regex":".*light.*"}}},"sort":{"price":1}}\')')] == [23, 5, 34]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"tags":{"$match":{"regex":".*"}}},"sort":{"title":1}}\')')] == [1, 2, 3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"$not":{"tags":{"$match":{"regex":".*"}}}}}\')')] == [4]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$not":{"title":{"$match":{"regex":"tra(il|ck)"}}}}}\')')] == [3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$nor":[{"title":{"$match":{"regex":"tra(il|ck)"}}}]}}\')')] == [3]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"tags":{"$match":{"regex":"trail-[0-9]{2}"}}},"sort":{"title":1}}\')')] == [1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.specs WHERE expr(by_spec, \'{"filter":{"attributes.shell":{"$match":{"regex":".*nyl.*"}}}}\')')] == [3]
    # Word regex compared as written against analyzed words (separate block)
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"Tra(il|ck)"}}}}\')')) == []
    # Patterns see indexed words: stemming drops endings, standard collecting path keeps them, typing_paths does not help
    assert list(session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"filter":{"title":{"$match":{"like":"%unn%"}}}}\')')) == []
    assert list(session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"filter":{"title":{"$match":{"regex":".*unn.*"}}}}\')')) == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"filter":{"exact":{"$match":{"like":"%unn%"}}}}\')')] == [2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"filter":{"exact":{"$match":{"regex":".*unn.*"}}}}\')')] == [2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"trails","prefix":true}}},"sort":{"price":1}}\')')] == [1, 2]
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"like":"%ails"}}}}\')')) == []
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":".*ails"}}}}\')')) == []
    # minimumShouldMatch in $match and $search: integers, shares, clamping, repeated words, stop words, best_fields, most_fields
    assert list(session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"title,tags":{"$match":{"query":"warm merino trail socks","matchCriteria":"all"}}}}\')')) == []
    for minimum in ('3', '"75%"', '"99%"'):
        assert [r.id for r in session.execute(
            f'SELECT id FROM guide.items WHERE expr(by_item, \'{{"filter":{{"title,tags":{{"$match":{{"query":"warm merino trail socks","minimumShouldMatch":{minimum}}}}}}}}}\')')] == [2], minimum
        assert [r.id for r in session.execute(
            f'SELECT id FROM guide.items WHERE expr(by_item, \'{{"sort":{{"$search":{{"path":["title","tags"],"query":"warm merino trail socks","minimumShouldMatch":{minimum}}}}}}}\') LIMIT 5')] == [2], minimum
    for minimum in ('4', '9999999999', '"100%"'):
        assert list(session.execute(
            f'SELECT id FROM guide.items WHERE expr(by_item, \'{{"sort":{{"$search":{{"path":["title","tags"],"query":"warm merino trail socks","minimumShouldMatch":{minimum}}}}}}}\') LIMIT 5')) == [], minimum
    # Share rounded down and always at least 1: 49% of 4 -> 1, 50% of 4 -> 2, 0% -> 1
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title,summary":{"$match":{"query":"river trails walk camp","minimumShouldMatch":"0%"}}}}\')')) == [1, 2, 3, 4, 18, 26, 30, 35]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title,summary":{"$match":{"query":"river trails walk camp","minimumShouldMatch":"49%"}}}}\')')) == [1, 2, 3, 4, 18, 26, 30, 35]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title,summary":{"$match":{"query":"river trails walk camp","minimumShouldMatch":"50%"}}}}\')')) == [1, 2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title,summary":{"$match":{"query":"river trails walk camp","minimumShouldMatch":"75%"}}}}\')')] == [1]
    # Word typed twice counts twice
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river river trails","minimumShouldMatch":2}}}}\')')) == [1, 3]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"river river trails","minimumShouldMatch":2}}}\') LIMIT 5')) == [1, 3]
    # Analyzer-dropped word does not count unless no other word is left
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"the river trails","minimumShouldMatch":2}}}}\')')] == [1]
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"the and","minimumShouldMatch":1}}}}\')')) == []
    # best_fields requires minimumShouldMatch words on a single path
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"read map snow","minimumShouldMatch":2}}}\') LIMIT 5')] == [17, 7]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"read map snow","minimumShouldMatch":2,"type":"best_fields"}}}\') LIMIT 5')] == [17]
    # most_fields accepts minimumShouldMatch 1 and "0%"
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","type":"most_fields","minimumShouldMatch":1}}}\') LIMIT 2')] == [2, 1]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","type":"most_fields","minimumShouldMatch":"0%"}}}\') LIMIT 2')] == [2, 1]
    # $regexp on whole strings, case sensitivity, partial .*text.*, arrays, pattern_paths, $not/$nor, and $uuid exclusion
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"River .*"}}}\')')] == [1, 3] or \
        sorted(r.id for r in session.execute(
            'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"River .*"}}}\')')) == [1, 3]
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"river .*"}}}\')')) == []
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"River"}}}\')')) == []
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":".*Trai.*"}}}\')')) == [1, 2]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":".*ds"}}}\')')) == [3, 23]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"tags":{"$regexp":"(river|snow)"}}}\')')) == [1, 3, 13, 17, 28]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$not":{"title":{"$regexp":"River .*"}}}}\')')) == [2]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$in":[1,2,3]},"$nor":[{"title":{"$regexp":"River .*"}},{"title":{"$regexp":"Night .*"}}]}}\')')) == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$regexp":".*"}}}\')')] == [2]
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"$not":{"ref":{"$regexp":".*"}}}}\')')] == [1]
    # $elemMatch: bare range ignores elements, single $eq/$in matches arrays only, negation includes missing array
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"sizes":{"$gte":38}}}\')')] == []
    assert [r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"sizes":{"$elemMatch":{"$eq":39}}}}\')')] == [1]
    assert sorted(r.id for r in session.execute(
        'SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"sizes":{"$elemMatch":{"$in":[36,39]}}}}\')')) == [1, 2]
    assert list(session.execute(
        'SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"price":{"$elemMatch":{"$eq":12}}}}\')')) == []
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
    assert list(session.execute(
        f'SELECT id FROM guide.specs WHERE expr(by_spec, \'{{"filter":{{"attributes.{name500}":{{"$match":{{"regex":".*"}}}}}}}}\')')) == []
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
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{}}}}')", 'Not an object with a condition'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{\"$eq\":39,\"$lt\":41}}}}')", 'other conditions on an element than one $eq or $in or a range of $gt, $gte, $lt and $lte'),
        ("SELECT id FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{\"$ne\":39}}}}')", 'other conditions on an element than one $eq or $in or a range of $gt, $gte, $lt and $lte'),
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
        (f'SELECT id FROM guide.specs WHERE expr(by_spec, \'{{"filter":{{"attributes.{name500}":{{"$match":{{"regex":"x*"}}}}}}}}\')', 'can have 499'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"},"$lt":"z"}}}}\')', 'The bounds have different types'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$objectId":"0123456789abcdef01234567"},"$lt":"z"}}}}\')', 'The bounds have different types'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"},"$lt":{"$objectId":"0123456789abcdef01234567"}}}}}\')', 'The bounds have different types'),
        ('SELECT id FROM guide.refs WHERE expr(by_ref, \'{"filter":{"ref":{"$elemMatch":{"$gte":{"$date":1000},"$lt":2000}}}}\')', 'The bounds have different types'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$fuzzy":{"value":"ab","exactEdits":1}}}}\')', 'Not a boolean'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"ab","fuzzy":{"exactEdits":1}}}}}\')', 'Not a boolean'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"ab","fuzzy":{"exactEdits":1}}}}\') LIMIT 3', 'Not a boolean'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","type":"other"}}}\') LIMIT 2', 'None of "best_fields_per_word", "cross_fields", "best_fields", "most_fields"'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","type":true}}}\') LIMIT 2', 'None of "best_fields_per_word", "cross_fields", "best_fields", "most_fields"'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","type":null}}}\') LIMIT 2', 'None of "best_fields_per_word", "cross_fields", "best_fields", "most_fields"'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"filter":{"first":{"$match":{"query":"robin","type":"cross_fields"}}}}\')', 'Unknown key'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"filter":{"first":{"$match":{"query":"robin","tie_breaker":0.5}}}}\')', 'Unknown key'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","rarityPerPath":true}}}\') LIMIT 2', 'Unknown key'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","tie_breaker":-0.1}}}\') LIMIT 2', 'Not from 0 to 1'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","tie_breaker":1.1}}}\') LIMIT 2', 'Not from 0 to 1'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","tie_breaker":"0.5"}}}\') LIMIT 2', 'Not a number'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","tie_breaker":true}}}\') LIMIT 2', 'Not a number'),
        ('SELECT id FROM guide.people WHERE expr(by_person, \'{"sort":{"$search":{"path":["first","last"],"query":"robin","tie_breaker":null}}}\') LIMIT 2', 'Not a number'),
        ('SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","type":"most_fields","tie_breaker":0}}}\') LIMIT 2', 'where all paths count in full'),
        ('SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":"title","query":"running","type":"most_fields","tie_breaker":0.5}}}\') LIMIT 2', 'where all paths count in full'),
        ('SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running","type":"most_fields","matchCriteria":"all"}}}\') LIMIT 2', 'does not support "all" with "most_fields"'),
        ('SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":"title","query":"running","type":"most_fields","matchCriteria":"all"}}}\') LIMIT 2', 'does not support "all" with "most_fields"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":["title","summary"],"query":"read map","type":"best_fields","tie_breaker":0}}}\') LIMIT 2', 'does not support a tie_breaker with "best_fields"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"river","type":"best_fields","tie_breaker":0.1}}}\') LIMIT 2', 'does not support a tie_breaker with "best_fields"'),
        # Multi-field sort, missing options and key column refusals
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"a":1,"b":1,"c":1,"d":1,"e":1,"f":1,"g":1,"h":1,"i":1}}\')', 'More than 8 sort fields'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":1,"price":-1}}\')', 'Duplicate member name'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"river"},"price":1}}\') LIMIT 3', 'A sort by text score cannot have other fields'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":1,"$vector":[1,0,0]}}\') LIMIT 3', 'A sort by $vector cannot have other fields'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":{"order":"up"}}}\')', "Expected 'asc' or 'desc'"),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":{"missing":"0"}}}\')', "Expected '_first' or '_last'"),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":{"missing":0}}}\')', "Expected '_first' or '_last'"),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":{"other":1}}}\')', 'Unknown sort option'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":1,"$key.id":{"missing":"_last"}}}\')', 'A key column always has a value'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":1,"$key.doc":1}}\')', 'Unknown key column'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":1,"$key.missing":1}}\')', 'Unknown key column'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":1,"$key.":1}}\')', 'Expected one column name after $key.'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"price":1,"$key.a.b":1}}\')', 'Expected one column name after $key.'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$key.id":1}}\')', 'starts with a partition key column'),
        ('SELECT sent FROM guide.messages WHERE expr(by_message, \'{"sort":{"$key.sent":-1}}\')', 'starts with a clustering column needs named partitions'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"_id":1}}\')', 'a sort on _id'),
        # Regex limits and refusals
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"(?:tra)il"}}}}\')', '(?'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"(?i)trail"}}}}\')', '(?'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"(a)\\\\1"}}}}\')', 'backreference'),
        (f'SELECT id FROM guide.books WHERE expr(by_book, \'{{"filter":{{"title":{{"$match":{{"regex":"{"a" * 1001}"}}}}}}}}\')', '1000'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"(a"}}}}\')', ''),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"(a|b)*a(a|b){20}"}}}}\')', 'too complex'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":1}}}}\')', 'Not a string'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"a","query":"a"}}}}\')', 'Not beside regex'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"regex":"a","like":"a"}}}}\')', 'Not beside like'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","regex":"tra.*"}}}\') LIMIT 3', 'Not an object with a query'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"trail","regex":"tra.*"}}}\') LIMIT 3', 'Unknown key'),
        # minimumShouldMatch refusals
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":1,"matchCriteria":"any"}}}}\')', 'Not beside matchCriteria'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"river","minimumShouldMatch":1,"matchCriteria":"all"}}}\') LIMIT 3', 'Not beside matchCriteria'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":0}}}}\')', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":-1}}}}\')', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":1.5}}}}\')', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":"2"}}}}\')', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":"101%"}}}}\')', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":"-25%"}}}}\')', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$match":{"query":"river","minimumShouldMatch":"2<75%"}}}}\')', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"sort":{"$search":{"path":"title","query":"river","minimumShouldMatch":null}}}\') LIMIT 3', 'Neither an integer of 1 or more nor a share of the words from "0%" to "100%"'),
        ('SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running fast","type":"most_fields","minimumShouldMatch":2}}}\') LIMIT 2', 'does not support a minimumShouldMatch above 1 with "most_fields"'),
        ('SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running fast","type":"most_fields","minimumShouldMatch":"50%"}}}\') LIMIT 2', 'does not support a minimumShouldMatch above 1 with "most_fields"'),
        ('SELECT id FROM guide.articles WHERE expr(by_article, \'{"sort":{"$search":{"path":["title","exact"],"query":"running fast","type":"most_fields","minimumShouldMatch":"1%"}}}\') LIMIT 2', 'does not support a minimumShouldMatch above 1 with "most_fields"'),
        # $regexp and $regex refusals
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regex":"River"}}}\')', 'Unknown operator, use $regexp, which matches the whole string (.*text.* for a part)'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$options":"i","$regex":"river"}}}\')', 'Unknown operator, use $regexp, which matches the whole string (.*text.* for a part)'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":1}}}\')', 'Not a string'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"_id":{"$regexp":"1"}}}\')', 'The operator is not accepted on _id'),
        ('SELECT id FROM guide.items WHERE expr(by_item, \'{"filter":{"tags":{"$elemMatch":{"$regexp":"merino"}}}}\')', 'other conditions on an element than one $eq or $in or a range of $gt, $gte, $lt and $lte'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"(?i)river"}}}\')', '(?'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"(a)\\\\1"}}}\')', 'backreference'),
        (f'SELECT id FROM guide.books WHERE expr(by_book, \'{{"filter":{{"title":{{"$regexp":"{"a" * 1001}"}}}}}}\')', '1000'),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"(a"}}}\')', ''),
        ('SELECT id FROM guide.books WHERE expr(by_book, \'{"filter":{"title":{"$regexp":"(a|b)*a(a|b){20}"}}}\')', 'too complex'),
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
        # v1 UUIDs sort by their times, not by their text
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
            (json.dumps({'filter': {'v': {'$gte': {'$uuid': v1_earlier}, '$lte': {'$uuid': v1_later}}}}),))) == [7, 8]
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$gt': {'$objectId': oid1}}}}),))) == [10]
        assert sorted(r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$gte': {'$date': 1000}, '$lt': {'$date': 2000}}}}),))) == [13]
        assert [r.id for r in session.execute(
            'SELECT id FROM guide.type_order WHERE expr(by_type_order, %s)',
            (json.dumps({'filter': {'v': {'$elemMatch': {'$gte': {'$uuid': v1_earlier}, '$lte': {'$uuid': v1_later}}}}}),))] == [6]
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

        session.execute('CREATE TABLE IF NOT EXISTS guide.collect_extra (id int PRIMARY KEY, doc text)')
        wait_schema('collect_extra')
        for opts, expected_error in [
            ("{'text_paths':'title','sources.all':'title'}", 'must be in text_paths'),
            ("{'text_paths':'all','sources':'title'}", 'sources'),
            ("{'text_paths':'all','sources.all':''}", 'Empty or repeated path'),
            ("{'text_paths':'all','sources.all':'title,title'}", 'Empty or repeated path'),
            ("{'text_paths':'all','sources.all':'*'}", 'wildcard'),
            ("{'text_paths':'all.*','sources.all.*':'title'}", "can't have sources"),
            ("{'text_paths':'all','sources.all':'title','typing_paths':'all'}", "can't be in typing_paths"),
            ("{'text_paths':'all','sources.all':'all'}", 'has sources itself'),
            ("{'text_paths':'all,more','sources.all':'more','sources.more':'title'}", 'has sources itself'),
            ("{'text_paths':'all','sources.all':'attr.*,attr.color'}", "can't stand for"),
            ("{'text_paths':'attr.all','sources.attr.all':'attr.*'}", "can't stand for"),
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
        # Second analyzer on one source
        assert [r.id for r in session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"stems":{"$match":"run"}}}\')')] == [1]
        assert list(session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$match":"run"}}}\')')) == []
        # Numbers as written, boolean, ISO 8601 date, UUID, objectId; skips $binary, nested array, deep object
        assert [r.id for r in session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$match":"12.50 true"}}}\')')] == [1]
        assert list(session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$match":"12.5"}}}\')')) == []
        assert [r.id for r in session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$match":"1e3"}}}\')')] == [2]
        assert list(session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$match":"1000"}}}\')')) == []
        assert [r.id for r in session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$phrase":"2020-03-01T12:00:00Z"}}}\')')] == [2]
        assert [r.id for r in session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$match":"cafe1234"}}}\')')] == [2]
        assert [r.id for r in session.execute(f'SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{{"filter":{{"all":{{"$match":"{oid}"}}}}}}\')')] == [2]
        for skipped in ('QUJD', 'deep', 'nested'):
            assert list(session.execute(f'SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{{"filter":{{"all":{{"$match":"{skipped}"}}}}}}\')')) == []
        # Same-name member: value filter reads it, text search ignores it
        assert [r.id for r in session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":"blue"}}\')')] == [4]
        assert list(session.execute('SELECT id FROM guide.collect_extra WHERE expr(by_collect_extra, \'{"filter":{"all":{"$match":"blue"}}}\')')) == []

        # Clustering column stored descending: 1 is still ascending by CQL type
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
            session.execute(
                'INSERT INTO guide.desc_msgs (channel, sent, doc) VALUES (%s, %s, %s)',
                ('news', seq, json.dumps({'n': seq})),
            )
        desc_asc, asc_pages = paged_ids(
            "SELECT sent FROM guide.desc_msgs WHERE channel = 'news' "
            "AND expr(by_desc_msg, '{\"sort\":{\"$key.sent\":1}}')",
            fetch_size=2)
        desc_desc, desc_pages = paged_ids(
            "SELECT sent FROM guide.desc_msgs WHERE channel = 'news' "
            "AND expr(by_desc_msg, '{\"sort\":{\"$key.sent\":-1}}')",
            fetch_size=2)
        assert desc_asc == [1, 2, 3, 4] and asc_pages >= 2, (desc_asc, asc_pages)
        assert desc_desc == [4, 3, 2, 1] and desc_pages >= 2, (desc_desc, desc_pages)

        # $regexp empty string, .*, .+, arrays, non-strings and pattern_paths
        session.execute('CREATE TABLE IF NOT EXISTS guide.regexp_extra (id int PRIMARY KEY, doc text)')
        wait_schema('regexp_extra')
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_regexp_extra ON guide.regexp_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {'pattern_paths':'sku'}"
        )
        wait_schema('regexp_extra', 'by_regexp_extra')
        for row_id, doc in [
            (1, '{"sku":"MX-4410-B"}'),
            (2, '{"sku":""}'),
            (3, '{"sku":["","mx-4410"]}'),
            (4, '{"sku":4410}'),
            (5, '{"sku":null}'),
            (6, '{"other":"MX-4410"}'),
        ]:
            session.execute('INSERT INTO guide.regexp_extra (id, doc) VALUES (%s, %s)', (row_id, doc))
        assert [r.id for r in session.execute('SELECT id FROM guide.regexp_extra WHERE expr(by_regexp_extra, \'{"filter":{"sku":{"$regexp":"MX-[0-9]{4}(-B)?"}}}\')')] == [1]
        assert sorted(r.id for r in session.execute('SELECT id FROM guide.regexp_extra WHERE expr(by_regexp_extra, \'{"filter":{"sku":{"$regexp":".*4410.*"}}}\')')) == [1, 3]
        assert sorted(r.id for r in session.execute('SELECT id FROM guide.regexp_extra WHERE expr(by_regexp_extra, \'{"filter":{"sku":{"$regexp":""}}}\')')) == [2, 3]
        assert sorted(r.id for r in session.execute('SELECT id FROM guide.regexp_extra WHERE expr(by_regexp_extra, \'{"filter":{"sku":{"$regexp":".*"}}}\')')) == [1, 2, 3]
        assert sorted(r.id for r in session.execute('SELECT id FROM guide.regexp_extra WHERE expr(by_regexp_extra, \'{"filter":{"sku":{"$regexp":".+"}}}\')')) == [1, 3]
        assert sorted(r.id for r in session.execute('SELECT id FROM guide.regexp_extra WHERE expr(by_regexp_extra, \'{"filter":{"$not":{"sku":{"$regexp":".*"}}}}\')')) == [4, 5, 6]

        # phrase_paths options, refusals, parity with/without positions, 256-place width, collecting and wildcard paths
        assert [r.id for r in session.execute('SELECT id FROM guide.posts WHERE expr(by_post, \'{"filter":{"body":{"$phrase":"packed snow"}}}\')')] == [1]
        session.execute('CREATE TABLE IF NOT EXISTS guide.phrase_extra (id int PRIMARY KEY, doc text)')
        wait_schema('phrase_extra')
        for opts, expected_error in [
            ("{'text_paths':'a','phrase_paths':'a,b'}", 'must be in text_paths'),
            ("{'phrase_paths':'a'}", 'must be in text_paths'),
            ("{'text_paths':'a','phrase_paths':'a.*'}", 'must be in text_paths'),
            ("{'text_paths':'a','phrase_paths':'*'}", 'wildcard'),
            ("{'text_paths':'a','phrase_paths':'a,a'}", 'Empty or repeated path'),
            ("{'text_paths':'a','phrase_paths':'a,'}", 'Empty or repeated path'),
        ]:
            try:
                session.execute(
                    f"CREATE CUSTOM INDEX bad_phrase ON guide.phrase_extra (doc) USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {opts}"
                )
            except (InvalidRequest, ConfigurationException) as error:
                assert expected_error in str(error), (opts, error)
            else:
                raise AssertionError(f'accepted invalid phrase_paths options: {opts}')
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
        session.execute(
            "CREATE CUSTOM INDEX IF NOT EXISTS by_phrase_def ON guide.phrase_extra (doc) "
            "USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {"
            "'text_paths':'title,body,attr.*,all','sources.all':'title,body',"
            "'index_analyzer':'english'}"
        )
        wait_schema('phrase_extra', 'by_phrase_def')
        filler150 = ' '.join(['pad'] * 150)
        filler160 = ' '.join(['pad'] * 160)
        for row_id, doc in [
            (1, '{"title":"safe the route","body":"packed snow","tags":["red shoes","blue hat"],"attr":{"shell":"waterproof nylon"}}'),
            (2, '{"title":"route safe","body":"snow packed","tags":["red","shoes"],"attr":{"shell":"nylon waterproof"}}'),
            (3, f'{{"title":"start {filler150} end","body":"other"}}'),
            (4, f'{{"title":"start {filler160} end","body":"other"}}'),
            (5, f'{{"title":["start {filler150}","end"],"body":"other"}}'),
            (6, '{"other":"no text"}'),
        ]:
            session.execute('INSERT INTO guide.phrase_extra (id, doc) VALUES (%s, %s)', (row_id, doc))
        phrase_checks = [
            ('{"filter":{"title":{"$phrase":"safe a route"}}}', [1]),
            ('{"filter":{"title":{"$phrase":"safe route"}}}', []),
            ('{"filter":{"title":{"$phrase":{"query":"safe route","slop":1}}}}', [1]),
            ('{"filter":{"title":{"$phrase":{"query":"safe route","slop":2}}}}', [1, 2]),
            ('{"filter":{"$not":{"title":{"$phrase":"safe a route"}}}}', [2, 3, 4, 5, 6]),
            ('{"filter":{"$nor":[{"title":{"$phrase":"safe a route"}},{"body":{"$phrase":"packed snow"}}]}}', [2, 3, 4, 5, 6]),
            ('{"filter":{"tags":{"$phrase":"red shoes"}}}', [1]),
            ('{"filter":{"tags":{"$phrase":{"query":"red shoes","slop":10}}}}', [1]),
            ('{"filter":{"attr.shell":{"$phrase":"waterproof nylon"}}}', [1]),
            ('{"filter":{"$not":{"attr.shell":{"$phrase":"waterproof nylon"}}}}', [2, 3, 4, 5, 6]),
            ('{"filter":{"all":{"$phrase":"packed snow"}}}', [1]),
            ('{"filter":{"all":{"$phrase":{"query":"route packed","slop":5}}}}', []),
            (f'{{"filter":{{"title":{{"$phrase":{{"query":"start {filler150} end","slop":100}}}}}}}}', [3, 4]),
            (f'{{"filter":{{"title":{{"$phrase":{{"query":"start {filler160} end","slop":100}}}}}}}}', [4]),
        ]
        for expr_json, expected_ids in phrase_checks:
            for idx in ('by_phrase_pos', 'by_phrase_nopos'):
                got = sorted(r.id for r in session.execute(f"SELECT id FROM guide.phrase_extra WHERE expr({idx}, %s)", (expr_json,)))
                assert got == expected_ids, (idx, expr_json, got, expected_ids)
                one = session.execute(SimpleStatement(f"SELECT count(*) FROM guide.phrase_extra WHERE expr({idx}, %s)", consistency_level=ConsistencyLevel.LOCAL_ONE), (expr_json,)).one().count
                quorum = session.execute(SimpleStatement(f"SELECT count(*) FROM guide.phrase_extra WHERE expr({idx}, %s)", consistency_level=ConsistencyLevel.LOCAL_QUORUM), (expr_json,)).one().count
                assert one == quorum == len(expected_ids), (idx, expr_json, one, quorum)
        # Verify index counting vs row reading via query trace on LOCAL_ONE counts
        def trace_text(cql, params=()):
            stmt = SimpleStatement(cql, consistency_level=ConsistencyLevel.LOCAL_ONE)
            res = session.execute(stmt, params, trace=True)
            trace = res.get_query_trace(max_wait_sec=5.0)
            return res.one().count, '\n'.join(e.description or '' for e in trace.events)
        # Paths with positions count from index (including $not, wildcard, named collecting path)
        for cql, params, expected_cnt in [
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_pos, '{\"filter\":{\"title\":{\"$phrase\":\"safe a route\"}}}')", (), 1),
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_pos, '{\"filter\":{\"$not\":{\"title\":{\"$phrase\":\"safe a route\"}}}}')", (), 5),
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_pos, '{\"filter\":{\"attr.shell\":{\"$phrase\":\"waterproof nylon\"}}}')", (), 1),
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_pos, '{\"filter\":{\"all\":{\"$phrase\":\"packed snow\"}}}')", (), 1),
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_def, '{\"filter\":{\"attr.shell\":{\"$phrase\":\"waterproof nylon\"}}}')", (), 1),
            # A sort by a path doesn't change where the count comes from
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_pos, '{\"filter\":{\"title\":{\"$phrase\":\"safe a route\"}},\"sort\":{\"title\":1}}')", (), 1),
        ]:
            c, t = trace_text(cql, params)
            assert c == expected_cnt and 'JSON documents from lists' in t, (cql, c, t)
        # Paths without positions (empty phrase_paths, omitted body, default collecting path, wide >= 256 phrase) read rows
        wide_expr = f'{{"filter":{{"title":{{"$phrase":{{"query":"start {filler160} end","slop":100}}}}}}}}'
        for cql, params, expected_cnt in [
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_nopos, '{\"filter\":{\"title\":{\"$phrase\":\"safe a route\"}}}')", (), 1),
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_pos, '{\"filter\":{\"body\":{\"$phrase\":\"packed snow\"}}}')", (), 1),
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_def, '{\"filter\":{\"all\":{\"$phrase\":\"packed snow\"}}}')", (), 1),
            ("SELECT count(*) FROM guide.phrase_extra WHERE expr(by_phrase_pos, %s)", (wide_expr,), 1),
        ]:
            c, t = trace_text(cql, params)
            assert c == expected_cnt and 'the lists cannot decide the filter' in t, (cql, c, t)
        # Clustered table with a static column: select static column, static-only partition has no document, filter on static refused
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
        assert sorted((r.tenant, r.label, r.id) for r in session.execute(
            "SELECT tenant, label, id FROM guide.static_shelf WHERE expr(by_static_shelf, '{}')")) == [
            ('north', 'North Shelf', 1), ('north', 'North Shelf', 2)]
        assert [(r.tenant, r.label, r.id) for r in session.execute(
            "SELECT tenant, label, id FROM guide.static_shelf WHERE expr(by_static_shelf, '{\"sort\":{\"price\":-1}}')")] == [
            ('north', 'North Shelf', 2), ('north', 'North Shelf', 1)]
        assert list(session.execute(
            "SELECT tenant, label, id FROM guide.static_shelf WHERE tenant = 'empty' AND expr(by_static_shelf, '{}')")) == []
        assert session.execute("SELECT count(*) FROM guide.static_shelf WHERE expr(by_static_shelf, '{}')").one().count == 2
        try:
            session.execute("SELECT id FROM guide.static_shelf WHERE label = 'North Shelf' AND expr(by_static_shelf, '{}')")
        except InvalidRequest:
            pass
        else:
            raise AssertionError('accepted a filter on a static column beside expr()')
    finally:
        for tbl in ('attr_extra', 'attr_len', 'type_order', 'uuid_ids', 'collect_extra', 'desc_msgs', 'regexp_extra', 'phrase_extra', 'static_shelf'):
            # A drop flushes the other tables, too, which takes a while on a slow disk
            session.execute(f'DROP TABLE IF EXISTS guide.{tbl}', timeout=60)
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
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"regex\":\"tra(il|ck)\"}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"regex\":\".*\"}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$not\":{\"title\":{\"$match\":{\"regex\":\"tra(il|ck)\"}}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"query\":\"rivver\",\"fuzzy\":{}}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$match\":{\"query\":\"mp\",\"fuzzy\":{\"exactEdits\":true}}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title,summary\":{\"$match\":{\"query\":\"river trails walk camp\",\"minimumShouldMatch\":\"50%\"}}}}')",
        "SELECT count(*) FROM guide.notes WHERE expr(by_note, '{\"filter\":{\"all\":{\"$match\":\"river tarp\"}}}')",
        "SELECT count(*) FROM guide.notes WHERE expr(by_note, '{\"filter\":{\"$not\":{\"all\":{\"$match\":\"river\"}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$or\":[{\"price\":12},{\"price\":24}]}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$not\":{\"tags\":\"walk\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$phrase\":\"river trails\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$not\":{\"title\":{\"$phrase\":\"river trails\"}}}}')",
        "SELECT count(*) FROM guide.posts WHERE expr(by_post, '{\"filter\":{\"title\":{\"$phrase\":\"winter trail\"}}}')",
        "SELECT count(*) FROM guide.items WHERE expr(by_item, '{\"filter\":{\"sizes\":{\"$elemMatch\":{\"$gte\":38,\"$lt\":41}}}}')",
        # Still reads rows
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$like\":\"River %\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$regexp\":\"River .*\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$not\":{\"title\":{\"$regexp\":\"River .*\"}}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"title\":{\"$fuzzy\":\"River Birdsx\"}}}')",
        "SELECT count(*) FROM guide.books WHERE expr(by_book, '{\"filter\":{\"$not\":{\"title\":{\"$fuzzy\":\"River Birdsx\"}}}}')",
        "SELECT count(*) FROM guide.posts WHERE expr(by_post, '{\"filter\":{\"body\":{\"$phrase\":\"packed snow\"}}}')",
        "SELECT count(*) FROM guide.notes WHERE expr(by_note, '{\"filter\":{\"all\":{\"$phrase\":\"dry shelter\"}}}')",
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
