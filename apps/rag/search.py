import base64
import json
from collections import Counter
from time import perf_counter

from database import encoder


def fuse(*rankings):
    scores = Counter()
    for ranking in rankings:
        for rank, key in enumerate(ranking, 1):
            scores[key] += 1 / (60 + rank)
    return [key for key, _ in scores.most_common()]


class Search:
    def __init__(self, library, filters):
        self.library = library
        self.filters = filters
        self.steps = []
        self.docs = {}

    def read(self, label, statement, value):
        start = perf_counter()
        rows = list(self.library.session.execute(statement, (value,)))
        self.steps.append(dict(label=label, cql=statement.query_string, bound=value,
                               count=len(rows), ms=round((perf_counter() - start) * 1000, 1)))
        self.docs.update((row.id, json.loads(row.doc)) for row in rows)
        return [row.id for row in rows]

    def ranked(self, label, sort):
        expression = json.dumps({"filter": self.filters, "sort": sort}, ensure_ascii=False)
        return self.read(label, self.library.search, expression)

    def retrieve(self, question):
        words = self.ranked("Words", {"$search": {
            "query": question,
            "path": {"title": 2, "heading": 3, "text": 1}
        }})
        vector = next(encoder().query_embed(question))
        floats = base64.b64encode(vector.astype(">f4").tobytes()).decode("ascii")
        meaning = self.ranked("Meaning", {"$vector": {"$binary": floats}})
        return words, meaning, fuse(words, meaning)

    def context(self, ranking):
        keys = ranking[:5]
        if keys:
            page, pos = keys[0].rsplit("/", 1)
            nearby = [f"{page}/{n}" for n in (int(pos) - 1, int(pos) + 1) if n >= 0]
            extra = [key for key in nearby if key not in keys]
            if extra:
                self.read("Neighbours", self.library.adjacent, extra)
            neighbours = [k for k in nearby if k in self.docs]
            keys = [keys[0], *neighbours, *(k for k in keys[1:] if k not in neighbours)]
        return [self.docs[key] for key in keys]
