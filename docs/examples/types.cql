CREATE TABLE IF NOT EXISTS guide.refs (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_ref ON guide.refs (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex';

INSERT INTO guide.refs (id,doc) VALUES
(1,'{"ref":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"},"published":{"$date":1746057600000},"oid":{"$objectId":"507f1f77bcf86cd799439011"}}');

INSERT INTO guide.refs (id,doc) VALUES
(2,'{"ref":"550e8400-e29b-41d4-a716-446655440000","published":{"$date":1735689600000}}');
