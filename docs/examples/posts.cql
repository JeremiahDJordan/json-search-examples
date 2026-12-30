CREATE TABLE IF NOT EXISTS guide.posts (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_post ON guide.posts (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,body',
    'phrase_paths':'title',
    'index_analyzer':'english'
};

INSERT INTO guide.posts (id,doc) VALUES
(1,'{"title":"Winter trail report","body":"Packed snow on the ridge"}');

INSERT INTO guide.posts (id,doc) VALUES
(2,'{"title":"Trail conditions in winter","body":"Muddy near the creek"}');

INSERT INTO guide.posts (id,doc) VALUES
(3,'{"title":"Summer camp notes","body":"Dry wood near the ridge"}');
