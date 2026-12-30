CREATE TABLE IF NOT EXISTS guide.articles (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_article ON guide.articles (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,exact',
    'sources.exact':'title',
    'index_analyzer.title':'english',
    'index_analyzer.exact':'standard'
};

INSERT INTO guide.articles (id,doc) VALUES (1,'{"title":"Run"}');
INSERT INTO guide.articles (id,doc) VALUES (2,'{"title":"Running on the steep rocky mountain trail"}');
INSERT INTO guide.articles (id,doc) VALUES (3,'{"title":"Lake map"}');
INSERT INTO guide.articles (id,doc) VALUES (4,'{"title":"Pack gear"}');
