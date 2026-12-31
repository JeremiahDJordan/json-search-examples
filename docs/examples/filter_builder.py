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
