CREATE TABLE IF NOT EXISTS guide.notes (
    id int PRIMARY KEY, doc text
);

CREATE CUSTOM INDEX IF NOT EXISTS by_note ON guide.notes (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,all',
    'sources.all':'title,body,tags,attributes.*',
    'index_analyzer':'english'
};

INSERT INTO guide.notes (id,doc) VALUES
(1,'{"title":"River Camp","body":"Dry shelter near the ford","tags":["walk","camp"],"attributes":{"gear":"tarp"}}');

INSERT INTO guide.notes (id,doc) VALUES
(2,'{"title":"Ridge Camp","body":"Windy ledge above timberline","tags":["camp"],"attributes":{"gear":"bivy"}}');

INSERT INTO guide.notes (id,doc) VALUES
(3,'{"title":"Trail Guide","body":"Check water crossings","tags":["walk"],"attributes":{"season":"spring"}}');
