"""Load the catalog and the same books grouped into two tenant shelves."""
import json
import os
import re
from pathlib import Path
from connect import cluster

HERE = Path(__file__).resolve().parent
# Title, summary, price, tags, vector. First three books are in start.cql.
MORE = [
    ("Coast Paths", "Walk a rocky shore", 20, ["walk", "sea"], [1, .1, 0]),
    ("Stars at Sea", "Steer by moonlight", 22, ["night", "sea"], [0, 1, .1]),
    ("Forest Owls", "Listen for owls at dusk", 14, ["night", "birds"], [0, .6, 1]),
    ("Summit Maps", "Read contours on foot", 32, ["walk", "maps"], [1, .2, 0]),
    ("Harbor Lights", "Find the port after dark", 19, ["night", "sea"], [0, 1, .2]),
    ("Alpine Plants", "Identify flowers above the tree line", 17, ["plants"], [.3, 0, .75]),
    ("Dune Tracks", "Follow tracks in sand", 30, ["walk", "sea"], [1, .1, .1]),
    ("High Meadows", "Plan a summer hike", 25, ["walk", "plants"], [1, 0, .4]),
    ("Pond Life", "Look for newts", 21, ["water"], [.1, 0, 1]),
    ("Winter Peaks", "Choose a safe winter route", 40, ["walk", "snow"], [.8, .1, .2]),
    ("Spring Blooms", "Name roadside flowers", 15, ["plants"], [.12, 0, 1]),
    ("Marsh Songs", "Recognize calls at dawn", 21, ["birds", "water"], [0, .2, 1]),
    ("Canyon Light", "Take photos at sunset", 38, ["photo"], [.12, .9, .1]),
    ("Ice Maps", "Read a glacier map", 27, ["maps", "snow"], [.6, .1, .1]),
    ("Camp Kitchen", "Cook with a stove", 16, ["camp"], [.5, .5, .5]),
    ("Quiet Lakes", "Paddle sheltered water", 31, ["water"], [.3, .2, .5]),
    ("Dark Skies", "Spot constellations", 17, ["night"], [0, 1, 0]),
    ("Ridge Routes", "Cross a ridge on foot", 28, ["walk", "maps"], [.9, .4, 0]),
    ("Rain Shelters", "Pitch a tent in wind", 25, ["camp"], [.4, .7, .5]),
    ("Shore Birds", "Identify gulls in flight", 19, ["birds", "sea"], [0, .1, 1]),
    ("Moss Atlas", "Look closely at bark", 34, ["plants"], [.01, .1, 1]),
    ("Moon Photos", "Choose a shutter speed", 39, ["photo", "night"], [.3, 1, .1]),
    ("Woodland Paths", "Walk beneath old trees", 23, ["walk", "plants"], [1, .05, .2]),
    ("Reef Fish", "Observe life underwater", 30, ["sea"], [.14, .1, 1]),
    ("Deep Snow", "Choose snowshoes", 29, ["snow", "walk"], [.9, .42, 0]),
    ("Lake Maps", "Plan a paddle trip", 22, ["water", "maps"], [.3, .3, .4]),
    ("Sandy Camps", "Anchor a tent on sand", 26, ["camp", "sea"], [.6, .7, .2]),
    ("Desert Flowers", "Find cacti in bloom", 35, ["plants"], [.1, .3, 1]),
    ("Field Sketches", "Draw feathers in pencil", 25, ["birds"], [.05, .3, 1]),
    ("Cloud Watching", "Read a storm front", 15, ["camp"], [.5, .7, .2]),
    ("Dawn Photos", "Catch the first light", 33, ["photo"], [.1, 1, .1]),
    ("Island Walks", "Hike between beaches", 28, ["walk", "sea"], [.9, .15, 0]),
    ("City Hawks", "Watch rooftop nests", 22, ["birds"], [.15, .3, 1]),
]


def statements(name):
    return [q.strip() for q in (HERE / name).read_text().split(';') if q.strip()]


def load(session):
    setup = (statements("start.cql")[:-1] + statements("tenant.cql") +
             statements("analyzers.cql") + statements("attrs.cql") +
             statements("collect.cql") + statements("people.cql") +
             statements("articles.cql") + statements("posts.cql") +
             statements("listings.cql") + statements("messages.cql") +
             statements("types.cql") + statements("places.cql"))
    dc = os.getenv("CASSANDRA_LOCAL_DC", "datacenter1")
    rf = int(os.getenv("REPLICATION_FACTOR", "1"))
    if not re.fullmatch(r"[A-Za-z0-9_-]+", dc) or rf < 1:
        raise ValueError("Invalid data center or replication factor")
    setup[0] = setup[0].replace("'datacenter1':1", f"'{dc}':{rf}")
    # On a busy machine it can take a while until all nodes know a new table.
    session.cluster.max_schema_agreement_wait = 60
    for statement in setup:
        session.execute(statement)
    insert = session.prepare('INSERT INTO guide.books (id,doc,embedding) VALUES (?,?,?)')
    for key, (title, summary, price, tags, vector) in enumerate(MORE, 4):
        doc = dict(title=title, summary=summary, price=price, tags=tags)
        if key == 4:
            doc.update({"edition": {"year": 2025, "pages": 96}, "a.b": 7, "a&b": 8,
                        "code": "A_50%", "notes": [None, "ink"], "cost$": 3})
        session.execute(insert, (key, json.dumps(doc), vector))

    put = session.prepare('INSERT INTO guide.shelf (tenant,id,doc) VALUES (?,?,?)')
    for row in session.execute('SELECT id, doc FROM guide.books'):
        if 1 <= row.id <= 36:
            doc = dict(json.loads(row.doc), published=1000 + row.id)
            tenant = 'north' if row.id % 2 else 'south'
            session.execute(put, (tenant, row.id, json.dumps(doc)))


if __name__ == '__main__':
    with cluster() as client:
        load(client.connect())
