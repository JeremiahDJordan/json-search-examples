import json
from collections import defaultdict
from cassandra import ConsistencyLevel
from connect import cluster
from search import read


def fuse(*lists):
    scores = defaultdict(float)
    for ids in lists:
        for rank, key in enumerate(ids, 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def retrieve(session, text, nearest, question, embedding, filters, candidates):
    expr = {'filter': filters} if filters else {}
    sort = {'$search': {'path': ['title', 'summary'], 'query': question}}
    text_query = text.bind((json.dumps({**expr, 'sort': sort}, allow_nan=False),))
    vector_query = nearest.bind((json.dumps(expr, allow_nan=False), embedding, candidates))
    words = list(read(session, text_query))
    near = list(read(session, vector_query))
    docs = {row.id: json.loads(row.doc) for row in words + near}
    ids = fuse([row.id for row in words], [row.id for row in near])
    return [(key, docs[key]) for key in ids[:3]]


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        text = session.prepare(
            'SELECT id,doc FROM guide.books WHERE expr(by_book, ?) LIMIT 5')
        nearest = session.prepare(
            'SELECT id,doc FROM guide.books WHERE expr(by_book, ?) '
            "ORDER BY embedding ANN OF ? LIMIT 5 WITH ann_options = {'rerank_k': ?}")
        nearest.consistency_level = ConsistencyLevel.LOCAL_ONE
        for key, doc in retrieve(session, text, nearest, 'river trails', [1, 0, 0],
                                 {'price': {'$lte': 24}}, candidates=20):
            print(key, doc['title'])
