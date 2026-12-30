CREATE KEYSPACE IF NOT EXISTS ${keyspace}
WITH replication = {'class': 'NetworkTopologyStrategy', '${dc}': ${rf}};

CREATE TABLE IF NOT EXISTS ${keyspace}.passages (
    id text PRIMARY KEY,
    doc text,
    embedding vector<float, 384>
);

CREATE CUSTOM INDEX IF NOT EXISTS passages_json ON ${keyspace}.passages (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {'text_paths': 'title,heading,text', 'phrase_paths': '', 'index_analyzer': 'english'};

CREATE CUSTOM INDEX IF NOT EXISTS by_embedding ON ${keyspace}.passages (embedding)
USING 'StorageAttachedIndex' WITH OPTIONS = {'similarity_function': 'cosine'};

CREATE TABLE IF NOT EXISTS ${keyspace}.facets (
    collection text,
    section text,
    kind text,
    source text,
    passages int,
    PRIMARY KEY (collection, source)
);

CREATE TABLE IF NOT EXISTS ${keyspace}.imports (
    version text PRIMARY KEY,
    ready boolean
);
