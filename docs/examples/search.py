import json
import random
import time

from connect import cluster
from cassandra import ReadFailure
from cassandra.cluster import NoHostAvailable
from cassandra.protocol import OverloadedErrorMessage


def busy(error):
    if isinstance(error, NoHostAvailable):
        return bool(error.errors) and all(busy(e) for e in error.errors.values())
    if isinstance(error, ReadFailure):
        return set((error.error_code_map or {}).values()) == {506}
    return isinstance(error, OverloadedErrorMessage)


def read(session, statement, state=None):
    for attempt in range(3):
        try:
            return session.execute(statement, paging_state=state)
        except (ReadFailure, NoHostAvailable, OverloadedErrorMessage) as error:
            if attempt == 2 or not busy(error):
                raise
            time.sleep(random.uniform(0.05, 0.1) * 2**attempt)


def books(session, prepared, tag):
    if not isinstance(tag, str):
        raise TypeError('Expected a tag string')
    expr = {'filter': {'tags': tag}, 'sort': {'price': 1}}
    bound = prepared.bind((json.dumps(expr, allow_nan=False),))
    bound.fetch_size = 2
    state = None
    while True:
        page = read(session, bound, state)
        yield [row.id for row in page.current_rows]
        state = page.paging_state
        if not state:
            break


if __name__ == '__main__':
    with cluster() as client:
        session = client.connect()
        prepared = session.prepare(
            'SELECT id FROM guide.books WHERE expr(by_book, ?) LIMIT 5')
        for ids in books(session, prepared, 'walk'):
            print(ids)
