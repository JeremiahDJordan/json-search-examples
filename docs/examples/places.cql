CREATE TABLE IF NOT EXISTS guide.places (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_place ON guide.places (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex';

INSERT INTO guide.places (id,doc) VALUES
(1,'{"name":"River Dock","place":{"lat":52.37,"lon":4.9}}');

INSERT INTO guide.places (id,doc) VALUES
(2,'{"name":"Canal Gate","place":{"type":"Point","coordinates":[4.91,52.375]}}');

INSERT INTO guide.places (id,doc) VALUES
(3,'{"name":"Harbor Point","place":{"lat":52.45,"lon":4.85}}');

INSERT INTO guide.places (id,doc) VALUES
(4,'{"name":"Fjord Hut","place":{"type":"Point","coordinates":[10.75,59.91]}}');
