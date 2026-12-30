CREATE TABLE IF NOT EXISTS guide.messages (
    channel text, sent timestamp, doc text, PRIMARY KEY (channel, sent)
);

CREATE CUSTOM INDEX IF NOT EXISTS by_message ON guide.messages (doc)
USING 'org.apache.cassandra.index.sai.json.JsonIndex'
WITH OPTIONS = {'text_paths':'text','index_analyzer':'english'};

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-01T09:00:00Z','{"text":"Spring sale starts today"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-01T11:30:00Z','{"text":"Trail map updated"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-02T08:15:00Z','{"text":"Weekend sale on packs"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('news','2025-05-03T14:00:00Z','{"text":"Flash sale ends tonight"}');

INSERT INTO guide.messages (channel,sent,doc) VALUES
('alerts','2025-05-04T07:00:00Z','{"text":"Sale notice for staff"}');
