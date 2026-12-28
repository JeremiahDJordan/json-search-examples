import base64
import json
import struct
from collections import defaultdict
from connect import cluster
from search import read


def fuse(*lists):
    scores = defaultdict(float)
    for ids in lists:
        for rank, key in enumerate(ids, 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def binary(vector):
    floats = struct.pack(f'>{len(vector)}f', *vector)
    return {'$binary': base64.b64encode(floats).decode('ascii')}


def retrieve(session, statement, question, embedding, filters):
    def query(order):
        expr = dict(filter=filters, sort=order)
        bound = statement.bind((json.dumps(expr, allow_nan=False),))
        return list(read(session, bound))

    words = query({'$search': {'path': ['title', 'summary'], 'query': question}})
    near = query({'$vector': binary(embedding)})
    docs = {row.id: json.loads(row.doc) for row in words + near}
    ids = fuse([row.id for row in words], [row.id for row in near])
    return [(key, docs[key]) for key in ids[:3]]


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        statement = session.prepare(
            'SELECT id,doc FROM guide.books WHERE expr(by_book, ?) LIMIT 5')
        for key, doc in retrieve(session, statement, 'river trails', [1, 0, 0],
                                 {'price': {'$lte': 24}}):
            print(key, doc['title'])
