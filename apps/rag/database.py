"""One row per passage. All data goes through bound values."""
import json
import os
import re
import socket
from collections import Counter
from functools import lru_cache
from pathlib import Path
from string import Template

from cassandra import ConsistencyLevel
from cassandra.cluster import Cluster, ExecutionProfile, EXEC_PROFILE_DEFAULT
from cassandra.policies import DCAwareRoundRobinPolicy
from fastembed import TextEmbedding

from passages import TAG, documentation, workshop

MODEL_DIR = Path(os.getenv("MODEL_DIR", "models"))
DC = os.getenv("CASSANDRA_LOCAL_DC", "datacenter1")
KEYSPACE = os.getenv("CASSANDRA_KEYSPACE", "rag_demo")
RF = os.getenv("REPLICATION_FACTOR", "1")
if not RF.isdecimal() or int(RF) < 1:
    raise SystemExit("Set REPLICATION_FACTOR to a positive integer, for example export REPLICATION_FACTOR=1")
if not re.fullmatch("[a-z][a-z0-9_]*", KEYSPACE) or not re.fullmatch("[A-Za-z0-9_-]+", DC):
    raise SystemExit("Check CASSANDRA_KEYSPACE and CASSANDRA_LOCAL_DC. Use simple names such as rag_demo and datacenter1.")


@lru_cache
def encoder():
    return TextEmbedding("BAAI/bge-small-en-v1.5", threads=3, local_files_only=True,
                         cache_dir=str(MODEL_DIR), specific_model_path=str(MODEL_DIR / "bge"))


def connect():
    points = []
    for address in os.getenv("CASSANDRA_CONTACT_POINTS", "127.0.0.1:31421").split(","):
        host, port = address.strip().rsplit(":", 1)
        points.append((host, int(port)))
    profile = ExecutionProfile(load_balancing_policy=DCAwareRoundRobinPolicy(DC),
                               consistency_level=ConsistencyLevel.LOCAL_QUORUM)
    # The driver sends long requests in pieces. Without this option each can wait 40 ms for the one before.
    cluster = Cluster(points, protocol_version=5, execution_profiles={EXEC_PROFILE_DEFAULT: profile},
                      sockopts=[(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)])
    return cluster.connect()


class Library:
    def __init__(self, session):
        self.session = session
        session.set_keyspace(KEYSPACE)
        self.write = session.prepare("INSERT INTO passages (id,doc,embedding) VALUES (?,?,?)")
        self.facet = session.prepare(
            "INSERT INTO facets (collection,section,kind,source,passages) VALUES (?,?,?,?,?)")
        self.menu = session.prepare("SELECT collection, section, kind FROM facets")
        self.loaded = session.prepare("SELECT ready FROM imports WHERE version=?")
        self.previous = session.prepare("SELECT passages FROM facets WHERE collection=? AND source=?")
        self.delete = session.prepare("DELETE FROM passages WHERE id=?")
        self.search = session.prepare(
            "SELECT id, doc FROM passages WHERE expr(passages_json, ?) "
            "ORDER BY (doc.title^2, doc.heading^3, doc.text) BM25 OF ? "
            "LIMIT 20 WITH bm25_options = {'operator': 'OR', 'tie_breaker': 0.3}")
        self.nearest = session.prepare(
            "SELECT id, doc FROM passages WHERE expr(passages_json, ?) ORDER BY embedding ANN OF ? LIMIT 20")
        self.nearest.consistency_level = ConsistencyLevel.LOCAL_ONE
        self.adjacent = session.prepare("SELECT id, doc FROM passages WHERE id IN ?")

    def add(self, docs, prefix):
        fields = [f"{d['title']} {d['heading']}\n{d['text']}" for d in docs]
        for doc, vector in zip(docs, encoder().embed(fields, batch_size=16), strict=True):
            key = f"{prefix}/{doc['source']}/{doc['number']}"
            self.session.execute(self.write, (key, json.dumps(doc, ensure_ascii=False), vector.tolist()))
        files = Counter((d["collection"], d["section"], d["kind"], d["source"]) for d in docs)
        for file, count in files.items():
            self.session.execute(self.facet, (*file, count))

    def upload(self, docs):
        name, source = docs[0]["collection"], docs[0]["source"]
        prefix = f"upload/{name}"
        old = self.session.execute(self.previous, (name, source)).one()
        self.add(docs, prefix)
        if old:
            for number in range(len(docs), old.passages):
                self.session.execute(self.delete, (f"{prefix}/{source}/{number}",))

    def facets(self):
        return [row._asdict() for row in set(self.session.execute(self.menu))]

    def imported(self):
        row = self.session.execute(self.loaded, (TAG,), timeout=2).one()
        return row and row.ready


def initialize(session):
    ddl = Template(Path("schema.cql").read_text()).substitute(keyspace=KEYSPACE, dc=DC, rf=RF)
    for statement in ddl.split(";"):
        if statement.strip():
            session.execute(statement)
    library = Library(session)
    if not library.imported():
        docs = list(documentation())
        print(f"Indexing {len(docs)} passages from {TAG}", flush=True)
        library.add(docs, TAG)
        library.add(list(workshop()), "upload/Workshop")
        session.execute(session.prepare("INSERT INTO imports (version,ready) VALUES (?,true)"), (TAG,))
    return library
