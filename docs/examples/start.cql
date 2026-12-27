CREATE KEYSPACE IF NOT EXISTS guide
WITH replication = {'class':'NetworkTopologyStrategy','datacenter1':1};

CREATE TABLE IF NOT EXISTS guide.books (
    id int PRIMARY KEY, doc text, embedding vector<float, 3>
);

CREATE CUSTOM INDEX IF NOT EXISTS by_book ON guide.books (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {
    'text_paths':'title,summary',
    'typing_paths':'title',
    'index_analyzer':'english',
    'query_analyzer':'english',
    'pattern_paths':'title',
    'vector_column':'embedding'
};

CREATE CUSTOM INDEX IF NOT EXISTS by_embedding ON guide.books (embedding)
USING 'StorageAttachedIndex'
WITH OPTIONS = {'similarity_function':'cosine'};

INSERT INTO guide.books (id,doc,embedding) VALUES
(1,'{"title":"River Trails","summary":"Walk beside water","price":12,"tags":["walk","river"],"sale":null}',[1,0,0]);

INSERT INTO guide.books (id,doc,embedding) VALUES
(2,'{"title":"Night Trails","summary":"Walk under stars","price":18,"tags":["walk","night"],"sale":15}',[0.8,0.5,0]);

INSERT INTO guide.books (id,doc,embedding) VALUES
(3,'{"title":"River Birds","summary":"Watch nesting birds","price":24,"tags":["birds","river"]}',[0.3,0,1]);

SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"river","price":{"$lt":20}}}');
