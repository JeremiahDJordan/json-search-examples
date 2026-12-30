CREATE TABLE IF NOT EXISTS guide.listings (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_listing ON guide.listings (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex';

INSERT INTO guide.listings (id,doc) VALUES (1,'{"name":"Wool Hat","inStock":true,"price":25}');
INSERT INTO guide.listings (id,doc) VALUES (2,'{"name":"Camp Mug","inStock":true,"price":25}');
INSERT INTO guide.listings (id,doc) VALUES (3,'{"name":"Custom Tent","inStock":true}');
INSERT INTO guide.listings (id,doc) VALUES (4,'{"name":"Bespoke Pack","inStock":true,"price":null}');
INSERT INTO guide.listings (id,doc) VALUES (5,'{"name":"Trail Rope","inStock":false,"price":18}');
INSERT INTO guide.listings (id,doc) VALUES (6,'{"name":"Guide Sled","inStock":false}');
