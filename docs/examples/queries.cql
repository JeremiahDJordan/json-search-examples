-- first
SELECT id FROM guide.books
WHERE doc.tags = 'river' AND doc.price < 20;

-- key
SELECT doc FROM guide.books WHERE id = 1;

-- tenant
SELECT id FROM guide.shelf WHERE tenant = 'north'
ORDER BY doc.published DESC LIMIT 3;

-- both
SELECT tenant, id FROM guide.shelf WHERE tenant IN ('north', 'south')
AND doc.tags = 'river' ORDER BY doc.price DESC;

-- sort
SELECT id FROM guide.books
WHERE doc.tags = 'walk' ORDER BY doc.price LIMIT 5;

-- ascending
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) ORDER BY doc.sale;

-- nullsfirst
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) ORDER BY doc.sale NULLS FIRST;

-- ties
SELECT id FROM guide.books
WHERE doc.price = 25 ORDER BY doc.price DESC;

-- count
SELECT count(*) FROM guide.books WHERE doc.tags = 'walk';

-- countwords
SELECT count(*) FROM guide.books
WHERE doc.title : 'river' OR doc.title : 'trails';

-- match
SELECT id FROM guide.books
WHERE (doc.title, doc.summary) : 'river walk';

-- words
SELECT id, score() FROM guide.books
ORDER BY doc.title BM25 OF 'river trails' LIMIT 5
WITH bm25_options = {'operator': 'OR'};

-- stem
SELECT id FROM guide.books
WHERE doc.title : 'TRAIL' ORDER BY doc.price;

-- weighted
SELECT id FROM guide.books
ORDER BY (doc.title^3, doc.summary) BM25 OF 'walk birds' LIMIT 5
WITH bm25_options = {'operator': 'OR'};

-- allwords
SELECT id FROM guide.books
ORDER BY (doc.title, doc.summary) BM25 OF 'walk river' LIMIT 5;

-- prefix
SELECT id FROM guide.books
ORDER BY doc.title BM25 OF 'river tr' LIMIT 5
WITH bm25_options = {'prefix': 'true'};

-- fuzzy
SELECT id FROM guide.books
ORDER BY (doc.title, doc.summary) BM25 OF 'rivver' LIMIT 5
WITH bm25_options = {'fuzziness': 1, 'prefix_length': 1, 'max_expansions': 20};

-- strings
SELECT id FROM guide.books
WHERE doc.title FUZZY 'Rivver Trails' ~1;

-- like
SELECT id FROM guide.books
WHERE doc.title LIKE '%Tra_ls' ORDER BY doc.price;

-- escaped
SELECT id FROM guide.books
WHERE doc.code LIKE 'A!_50!%' ESCAPE '!';

-- nearest
SELECT id FROM guide.books
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3;

-- filtered
SELECT id FROM guide.books WHERE doc.tags = 'river'
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3 WITH ann_options = {'rerank_k': 20};

-- combined
SELECT id FROM guide.books WHERE doc.title : 'river'
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3;

-- suggestions
SELECT id FROM guide.books
ORDER BY doc.title BM25 OF 'ri' LIMIT 3
WITH bm25_options = {'prefix': 'true'};

-- facets
SELECT count(*) FROM guide.books
WHERE doc.price <= 20 AND doc.tags = 'walk';

-- dot
SELECT id FROM guide.books
WHERE doc."a.b" = 7 AND doc."a&b" = 8 AND doc."cost$" = 3 AND doc.edition.year = 2025;

-- all
SELECT count(*) FROM guide.books;

-- example4
SELECT doc FROM guide.books WHERE id = 4;

-- baremarker
SELECT id FROM guide.books WHERE doc.price < ?;

-- invalidpath
SELECT id FROM guide.books WHERE doc.tags : 'river';

-- negative
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) AND NOT (doc.title : 'river');

-- dollar
INSERT INTO guide.books (id,doc) VALUES (99,'{"$price":1}');

-- limit
SELECT id FROM guide.books ORDER BY doc.title BM25 OF 'river';

-- badvector
SELECT id FROM guide.books ORDER BY embedding ANN OF [1, 0] LIMIT 3;

-- exactnull
SELECT id FROM guide.books WHERE doc.notes CONTAINS null;

-- vectorcount
SELECT count(*) FROM guide.books ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3;

-- bothwalk
SELECT tenant, id FROM guide.shelf WHERE tenant IN ('north', 'south')
AND doc.tags = 'walk' ORDER BY doc.price LIMIT 3;

-- phrase
SELECT id FROM guide.books WHERE doc.title : 'trails river';

-- numbers
SELECT id FROM guide.books WHERE doc.price = 12.0 AND doc.tags = 'river';

-- nested
SELECT id FROM guide.books
WHERE doc.edition = {'pages': 96, 'year': 2025};

-- filteronly
SELECT id FROM guide.books WHERE doc.sale IS NOT NULL;

-- nofield
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) AND NOT (doc.sale > 10)
ORDER BY doc.price;

-- viaid
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) AND doc.price < 18;

-- latest
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND doc.tags = 'birds' ORDER BY doc.published DESC LIMIT 3;

-- latesttitle
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND doc.title : 'river' ORDER BY doc.published DESC LIMIT 3;

-- countwalk
SELECT count(*) FROM guide.books
WHERE doc.tags = 'walk' LIMIT 2;

-- prefixone
SELECT id FROM guide.books
ORDER BY doc.title BM25 OF 'r' LIMIT 5
WITH bm25_options = {'prefix': 'true'};

-- textlist
SELECT id FROM guide.books
ORDER BY doc.title BM25 OF 'river' LIMIT 3;

-- notlike
SELECT count(*) FROM guide.books WHERE NOT (doc.sale LIKE 'b%');

-- pathcount
SELECT count(*) FROM guide.books ORDER BY doc.price;

-- arraytypo
SELECT count(*) FROM guide.books WHERE doc.tags FUZZY 'wlak' ~1;

-- digittypo
SELECT id FROM guide.books WHERE doc.code FUZZY 'A_51%' ~1;

-- suffix
SELECT id FROM guide.books
WHERE doc.tags = 'river' AND doc.title LIKE '%ds';

-- pinned
SELECT id FROM guide.books WHERE id = 1 ORDER BY doc.price;

-- annlimit
SELECT id FROM guide.books ORDER BY embedding ANN OF [1, 0, 0];

-- twoorders
SELECT id FROM guide.books WHERE expr(by_book, '{"sort":[{"price":"asc"}]}')
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3;

-- rerank
SELECT id FROM guide.books
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3 WITH ann_options = {'rerank_k': 2};

-- pruning
SELECT id FROM guide.books
ORDER BY embedding ANN OF [1, 0, 0] LIMIT 3 WITH ann_options = {'use_pruning': false};

-- pathanalyzer
SELECT id FROM guide.items WHERE doc.tags : 'trail-10';

-- norwords
SELECT id FROM guide.items
WHERE NOT (doc.title : 'shoe' OR doc.tags : 'gore-tex')
ORDER BY doc.title;

-- mixedanalyzers
SELECT id FROM guide.items
WHERE (doc.title, doc.tags) : 'the run trail-10';

-- exactphrase
SELECT id FROM guide.books WHERE doc.title : '"river trails"';

-- phraseslop
SELECT id FROM guide.books WHERE doc.summary : '"safe route"~1';

-- wordlike
SELECT id FROM guide.books
WHERE doc.summary TOKEN_LIKE '%light%' ORDER BY doc.price;

-- anyword
SELECT id FROM guide.items
WHERE doc.tags TOKEN_LIKE '%' ORDER BY doc.title;

-- arraybound
SELECT id FROM guide.items WHERE doc.sizes CONTAINS < 38;

-- elemmatch
SELECT id FROM guide.items
WHERE expr(by_item, '{"query":{"range":{"sizes":{"gte":38,"lt":41}}}}');

-- allshelves
SELECT tenant, id FROM guide.shelf
ORDER BY doc.published DESC LIMIT 3;

-- attrmatch
SELECT id FROM guide.specs WHERE doc.attributes.shell : 'waterproof';

-- uuidtyped
SELECT id FROM guide.refs
WHERE doc.ref = 550e8400-e29b-41d4-a716-446655440000;

-- uuidstring
SELECT id FROM guide.refs
WHERE doc.ref = '550e8400-e29b-41d4-a716-446655440000';

-- countindex
SELECT count(*) FROM guide.books
WHERE doc.tags = 'walk' AND doc.price <= 25;

-- collectmatch
SELECT id FROM guide.notes WHERE doc.all : 'river tarp';

-- perpath
SELECT id FROM guide.people
ORDER BY (doc.first, doc.last) BM25 OF 'robin smith' LIMIT 2
WITH bm25_options = {'operator': 'OR'};

-- crossfields
SELECT id FROM guide.people
ORDER BY (doc.first, doc.last) BM25 OF 'robin smith' LIMIT 2
WITH bm25_options = {'operator': 'OR', 'type': 'cross_fields'};

-- twosort
SELECT id FROM guide.books
ORDER BY doc.price, doc.title LIMIT 5;

-- shoplist
SELECT id FROM guide.listings
ORDER BY doc.inStock DESC, doc.price, doc.name;

-- channelmsg
SELECT sent FROM guide.messages
WHERE channel = 'news' AND doc.text : 'sale'
ORDER BY sent DESC LIMIT 2;

-- wordregex
SELECT id FROM guide.books
WHERE doc.title TOKEN_REGEX 'tra(il|ck)' ORDER BY doc.price;

-- bestfields
SELECT id FROM guide.books
ORDER BY (doc.title, doc.summary) BM25 OF 'read map' LIMIT 5
WITH bm25_options = {'type': 'best_fields'};

-- mostfields
SELECT id FROM guide.articles
ORDER BY (doc.title, doc.exact) BM25 OF 'running' LIMIT 2
WITH bm25_options = {'type': 'most_fields'};

-- badtype
SELECT id FROM guide.people
ORDER BY (doc.first, doc.last) BM25 OF 'robin' LIMIT 2
WITH bm25_options = {'type': 'other'};

-- minwords
SELECT id FROM guide.items
ORDER BY (doc.title, doc.tags) BM25 OF 'warm merino trail socks' LIMIT 5
WITH bm25_options = {'minimum_should_match': '75%'};

-- wholeregexp
SELECT id FROM guide.books
WHERE doc.code REGEX '[A-Z]_[0-9]{2}%';

-- phrasepath
SELECT id FROM guide.posts
WHERE doc.title : '"winter trail"';

-- mixexpr
SELECT id FROM guide.books
WHERE doc.price <= 20
  AND expr(by_book, '{"query":{"bool":{"filter":[{"term":{"tags":"river"}}]}}}')
ORDER BY doc.price LIMIT 5;

-- osshop
SELECT id FROM guide.books
WHERE expr(by_book, '{"query":{"bool":{"must":[{"multi_match":{"query":"river walk","fields":["title^3","summary"],"type":"best_fields_per_word"}}],"filter":[{"range":{"price":{"lte":24}}}]}},"sort":[{"price":"asc"}]}')
LIMIT 5;

-- osknn
SELECT id FROM guide.books
WHERE expr(by_book, '{"query":{"knn":{"embedding":{"vector":[1,0,0],"k":20,"filter":{"term":{"tags":"river"}}}}}}')
LIMIT 3;

-- dataapi
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk","price":{"$lte":20}},"sort":{"price":1}}')
LIMIT 5;

-- badplace
SELECT id FROM guide.books WHERE doc.tags[00] = 'walk';

-- mixedor
SELECT id FROM guide.books WHERE id = 1 OR doc.price = 12;

-- bothlangs
SELECT id FROM guide.books WHERE expr(by_book, '{"query":{"match_all":{}},"filter":{"price":12}}');

-- ossorttext
SELECT id FROM guide.books WHERE expr(by_book, '{"sort":[{"title":"asc"}]}') LIMIT 3;

-- aggregates
SELECT id FROM guide.books WHERE expr(by_book, '{"aggs":{"tags":true}}');

-- selectpath
SELECT doc.title FROM guide.books;

-- geodist
SELECT id FROM guide.places
WHERE GEO_DISTANCE(doc.place, 'POINT (4.9 52.37)') < 2000
ORDER BY doc.name;

-- geobox
SELECT id FROM guide.places
WHERE GEO_WITHIN_BOX(doc.place, 'POINT (4.7 52.3)', 'POINT (5.0 52.5)')
ORDER BY doc.name;

-- osfirst
SELECT id, doc FROM guide.books
WHERE expr(by_book, '{"query":{"bool":{"filter":[{"term":{"tags":"walk"}},{"range":{"price":{"lte":20}}}]}},"sort":[{"price":"asc"}]}')
LIMIT 2;

-- includedidx
SELECT id FROM guide.books WHERE doc.title : 'river'
ORDER BY doc.price WITH included_indexes = {by_book};

-- daterange
SELECT id FROM guide.refs
WHERE doc.published >= (timestamp) '2025-05-01T00:00:00Z';

-- descnullsfirst
SELECT id FROM guide.books
WHERE id IN (1, 2, 3) ORDER BY doc.sale DESC NULLS FIRST;

-- tokenfuzzy
SELECT id FROM guide.books
WHERE doc.title TOKEN_FUZZY 'rivre' ~1 ORDER BY doc.price;

-- geopoly
SELECT id FROM guide.places
WHERE GEO_WITHIN(doc.place, 'POLYGON ((4.8 52.35, 5.0 52.35, 5.0 52.4, 4.8 52.4, 4.8 52.35))')
ORDER BY doc.name;

-- osphrase
SELECT id FROM guide.posts
WHERE expr(by_post, '{"query":{"match_phrase":{"title":{"query":"winter trail","slop":4}}}}')
LIMIT 5;

-- baddate
INSERT INTO guide.books (id,doc) VALUES (99,'{"published":{"$date":"2025-11-10T10:00:00Z"}}');
