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


def retrieve(session, text, nearest, question, embedding, filters, rerank_k):
    expr = json.dumps({'query': {'bool': {'filter': filters}}} if filters else {}, allow_nan=False)
    words = list(read(session, text.bind((expr, question))))
    near = list(read(session, nearest.bind((expr, embedding, rerank_k))))
    docs = {row.id: json.loads(row.doc) for row in words + near}
    ids = fuse([row.id for row in words], [row.id for row in near])
    return [(key, docs[key]) for key in ids[:3]]


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        text = session.prepare(
            'SELECT id, doc FROM guide.books WHERE expr(by_book, ?) '
            "ORDER BY (doc.title, doc.summary) BM25 OF ? LIMIT 5 WITH bm25_options = {'operator': 'OR'}")
        nearest = session.prepare(
            'SELECT id, doc FROM guide.books WHERE expr(by_book, ?) '
            "ORDER BY embedding ANN OF ? LIMIT 5 WITH ann_options = {'rerank_k': ?}")
        nearest.consistency_level = ConsistencyLevel.LOCAL_ONE
        for key, doc in retrieve(session, text, nearest, 'river trails', [1, 0, 0],
                                 [{'range': {'price': {'lte': 24}}}], rerank_k=20):
            print(key, doc['title'])
