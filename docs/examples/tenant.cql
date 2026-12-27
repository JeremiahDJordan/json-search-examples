CREATE TABLE IF NOT EXISTS guide.shelf (
    tenant text, id int, doc text, PRIMARY KEY (tenant, id)
);

CREATE CUSTOM INDEX IF NOT EXISTS by_shelf ON guide.shelf (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'compression':'{"class":"LZ4Compressor","chunk_length_in_kb":4}',
    'text_paths':'title'
};
