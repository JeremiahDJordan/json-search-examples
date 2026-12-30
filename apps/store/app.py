"""Start the shop, create its schema and load one catalog per keyspace."""

import json
import logging
import os
import re
import socket
import sys
import threading
import uuid
from contextlib import asynccontextmanager

from store import FETCH, INSTALL

try:
    import numpy as np
    import uvicorn
    from cassandra import (
        ConsistencyLevel,
        DriverException,
        InvalidRequest,
    )
    from cassandra.cluster import (
        EXEC_PROFILE_DEFAULT,
        Cluster,
        ExecutionProfile,
        NoHostAvailable,
    )
    from cassandra.concurrent import execute_concurrent_with_args
    from cassandra.policies import DCAwareRoundRobinPolicy
    from cassandra.protocol import ConfigurationException

    from store.data import CATALOG, Encoder
    from store.search import STATEMENTS
    from store.web import make_app
except ImportError as error:
    raise SystemExit(f"{error}. {INSTALL}") from None


SCHEMA = [
    "CREATE TABLE IF NOT EXISTS shop_load (id text PRIMARY KEY, version text, owner uuid)",
    """CREATE TABLE IF NOT EXISTS pages (
        page_id text PRIMARY KEY, request text, state blob, remaining text, position int, fuzzy boolean)""",
    "CREATE TABLE IF NOT EXISTS gear (id text PRIMARY KEY, doc text, embedding vector<float, 384>)",
    """CREATE CUSTOM INDEX IF NOT EXISTS gear_search ON gear (doc)
       USING 'org.apache.cassandra.index.sai.json.JsonIndex' WITH OPTIONS = {
           'text_paths': 'name, brand, all',
           'sources.all': 'name, brand, tags, subcategory, description',
           'typing_paths': 'name, brand', 'phrase_paths': '', 'index_analyzer': 'english',
           'pattern_paths': 'sku'}""",
    """CREATE CUSTOM INDEX IF NOT EXISTS gear_vectors ON gear (embedding)
       USING 'StorageAttachedIndex' WITH OPTIONS = {'similarity_function': 'cosine'}""",
]
OFFLINE = ("Waiting for Cassandra. Set CASSANDRA_CONTACT_POINTS to a running preview node, "
           "for example export CASSANDRA_CONTACT_POINTS=127.0.0.1:31421")
NO_INDEX = ("This server lacks the preview JSON index. Point CASSANDRA_CONTACT_POINTS at a preview node "
            "or run ./examples build && ./examples up from the repository root for the complete demo.")


def make_cluster():
    dc = os.getenv("CASSANDRA_LOCAL_DC", "datacenter1")
    hosts = os.getenv("CASSANDRA_CONTACT_POINTS", "127.0.0.1:31421").split(",")
    points = [(host, int(port)) for host, port in (entry.strip().rsplit(":", 1) for entry in hosts)]
    profile = ExecutionProfile(load_balancing_policy=DCAwareRoundRobinPolicy(local_dc=dc),
                               consistency_level=ConsistencyLevel.LOCAL_QUORUM,
                               serial_consistency_level=ConsistencyLevel.LOCAL_SERIAL, request_timeout=8)
    # Vector requests span several driver writes. Send each piece without waiting for an ACK.
    return Cluster(points, protocol_version=5, sockopts=[(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)],
                   execution_profiles={EXEC_PROFILE_DEFAULT: profile})


def connect(keyspace):
    dc = os.getenv("CASSANDRA_LOCAL_DC", "datacenter1")
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", keyspace) or not re.fullmatch(r"[\w.-]+", dc):
        raise ValueError("Check CASSANDRA_KEYSPACE and CASSANDRA_LOCAL_DC, then run python app.py")
    cluster = make_cluster()
    try:
        session = cluster.connect()
        rf = int(os.getenv("REPLICATION_FACTOR", "1"))
        session.execute(f"CREATE KEYSPACE IF NOT EXISTS {keyspace} WITH replication = "
                        f"{{'class':'NetworkTopologyStrategy', '{dc}': {rf}}}")
        session.set_keyspace(keyspace)
        for statement in SCHEMA:
            session.execute(statement)
        return session
    except Exception:
        cluster.shutdown()
        raise


def seed(session, version, stop):
    # The loader's claim expires after a crash. The completed version has no TTL.
    claim = session.prepare("INSERT INTO shop_load (id, owner) VALUES ('catalog', ?) IF NOT EXISTS USING TTL 300")
    publish = session.prepare("UPDATE shop_load SET version = ?, owner = null WHERE id = 'catalog' IF owner = ?")
    owner = uuid.uuid4()
    while not stop.is_set():
        row = session.execute(claim, (owner,)).one()
        if row.applied:
            break
        if row.version == version:
            return
        if row.version:
            raise ValueError("Different catalog in this keyspace. Run CASSANDRA_KEYSPACE=shop_new python app.py")
        stop.wait(1)
    if stop.is_set():
        return
    published = False
    try:
        load_catalog(session, stop)
        if not stop.is_set():
            published = session.execute(publish, (version, owner)).was_applied
            if not published:
                raise RuntimeError("Catalog claim expired")
    finally:
        if not published:
            release = session.prepare("DELETE FROM shop_load WHERE id = 'catalog' IF owner = ?")
            session.execute(release, (owner,))


def load_catalog(session, stop):
    insert = session.prepare("INSERT INTO gear (id, doc, embedding) VALUES (?, ?, ?)")
    with np.load(CATALOG) as archive:
        rows, vectors = archive["documents"], archive["vectors"]
        for start in range(0, len(rows), 128):
            if stop.is_set():
                return
            batch = [(json.loads(doc)["sku"], str(doc), vec.tolist())
                     for doc, vec in zip(rows[start:start+128], vectors[start:start+128])]
            execute_concurrent_with_args(session, insert, batch, concurrency=16)
    print(f"Loaded {len(rows)} products.")


def initialize(shop, keyspace, stop):
    while not stop.is_set():
        session = None
        try:
            session = connect(keyspace)
            seed(session, shop.version, stop)
            if stop.is_set():
                return
            shop.statements = {key: session.prepare(cql) for key, cql in STATEMENTS.items()}
            shop.statements["nearest"].consistency_level = ConsistencyLevel.LOCAL_ONE
            shop.statements["count"].consistency_level = ConsistencyLevel.LOCAL_ONE
            shop.session = session
            print(f"Shop ready in {keyspace}.", flush=True)
            return
        except (InvalidRequest, ConfigurationException) as error:
            reason = (NO_INDEX if "JsonIndex" in str(error) else
                      f"Schema error ({error}). Check the keyspace and run python app.py")
        except ValueError as error:
            reason = str(error)
        except (DriverException, NoHostAvailable, OSError):
            reason = OFFLINE
        except Exception as error:
            reason = f"Could not start the shop ({error}). Check the server and run python app.py"
        finally:
            if session is not None and shop.session is None:
                session.cluster.shutdown()
        if shop.reason != reason:
            print(reason, flush=True)
            shop.reason = reason
        stop.wait(3)


def create_app(keyspace):
    try:
        with np.load(CATALOG) as archive:
            version = str(archive["version"])
        encoder = Encoder()
    except Exception:
        raise SystemExit(FETCH) from None

    @asynccontextmanager
    async def lifespan(app):
        shop = app.state
        shop.session, shop.reason = None, "Connecting to Cassandra"
        shop.encoder, shop.version = encoder, version
        stop = threading.Event()
        worker = threading.Thread(target=initialize, args=(shop, keyspace, stop), daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join(timeout=2)
            if shop.session:
                shop.session.cluster.shutdown()

    return make_app(lifespan)


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR, stream=sys.stdout)
    logging.getLogger("cassandra").setLevel(logging.CRITICAL)
    uvicorn.config.LOGGING_CONFIG["handlers"]["default"]["stream"] = "ext://sys.stdout"
    uvicorn.run(create_app(os.getenv("CASSANDRA_KEYSPACE", "store_demo")),
                host=os.getenv("LISTEN_ADDRESS", "127.0.0.1"), port=int(os.getenv("PORT", "31432")),
                timeout_graceful_shutdown=5)
