CREATE TABLE IF NOT EXISTS guide.people (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_person ON guide.people (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {'text_paths':'first,last'};

INSERT INTO guide.people (id,doc) VALUES (1,'{"first":"Robin","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (2,'{"first":"Smith","last":"Clark"}');
INSERT INTO guide.people (id,doc) VALUES (3,'{"first":"Robin","last":"Baker"}');
INSERT INTO guide.people (id,doc) VALUES (4,'{"first":"Anna","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (5,'{"first":"Paul","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (6,'{"first":"Nora","last":"Smith"}');
INSERT INTO guide.people (id,doc) VALUES (7,'{"first":"Owen","last":"Smith"}');
