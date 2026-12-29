CREATE TABLE IF NOT EXISTS guide.items (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_item ON guide.items (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,tags',
    'index_analyzer':'english',
    'index_analyzer.tags':'whitespace'
};

INSERT INTO guide.items (id,doc) VALUES
(1,'{"title":"Running Shoes","tags":["trail-10","gore-tex"],"sizes":[39,42]}');

INSERT INTO guide.items (id,doc) VALUES
(2,'{"title":"Trail Socks","tags":["trail-20","merino"],"sizes":[36,44]}');

INSERT INTO guide.items (id,doc) VALUES
(3,'{"title":"Waterproof Jacket","tags":["gore-tex","rain-shell"],"sizes":[42,44]}');

INSERT INTO guide.items (id,doc) VALUES
(4,'{"title":"Camp Mug"}');
