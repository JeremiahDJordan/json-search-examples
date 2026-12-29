CREATE TABLE IF NOT EXISTS guide.specs (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_spec ON guide.specs (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'attributes.*',
    'index_analyzer':'english'
};

INSERT INTO guide.specs (id,doc) VALUES
(1,'{"attributes":{"fabric":"waterproof mesh","sole":"rubber"}}');

INSERT INTO guide.specs (id,doc) VALUES
(2,'{"attributes":{"yarn":"merino wool","weight":"light"}}');

INSERT INTO guide.specs (id,doc) VALUES
(3,'{"attributes":{"shell":"waterproof nylon","seams":"taped"}}');
