import json
from collections import Counter
from connect import cluster
from search import read


def counts(session, prepared, ceiling):
    query = prepared.bind((float(ceiling),))
    query.fetch_size = 5
    totals = Counter()
    state = None
    while True:
        page = read(session, query, state)
        for row in page.current_rows:
            totals.update(set(json.loads(row.doc).get('tags', [])))
        state = page.paging_state
        if not state:
            return dict(sorted(totals.items()))


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        prepared = session.prepare(
            'SELECT doc FROM guide.books WHERE doc.price <= (double) ?')
        print(counts(session, prepared, 20))
