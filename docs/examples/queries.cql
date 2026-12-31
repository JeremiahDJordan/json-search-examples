-- first
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"river","price":{"$lt":20}}}');

-- key
SELECT doc FROM guide.books WHERE id = 1;

-- tenant
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND expr(by_shelf, '{"sort":{"published":-1}}') LIMIT 3;

-- both
SELECT tenant,id FROM guide.shelf WHERE tenant IN ('north','south')
AND expr(by_shelf, '{"filter":{"tags":"river"},"sort":{"price":-1}}');

-- sort
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk"},"sort":{"price":1}}') LIMIT 5;

-- ascending
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]}},"sort":{"sale":1}}');

-- descending
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]}},"sort":{"sale":-1}}');

-- ties
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"price":25},"sort":{"price":-1}}');

-- count
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk"}}');

-- countwords
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":{"query":"river trails","matchCriteria":"any"}}}}');

-- match
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title,summary":{"$match":"river walk"}}}');

-- words
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"title":"river trails"}}') LIMIT 5;

-- stem
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":"TRAIL"}},"sort":{"price":1}}');

-- weighted
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":{"title":3,"summary":1},"query":"walk birds"}}}') LIMIT 5;

-- allwords
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":["title","summary"],"query":"walk river","matchCriteria":"all"}}}') LIMIT 5;

-- prefix
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":"title","query":"river tr","prefix":true,"matchCriteria":"all"}}}') LIMIT 5;

-- fuzzy
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":["title","summary"],"query":"rivver","fuzzy":{"maxEdits":1,"prefixLength":1},"maxExpansions":20}}}') LIMIT 5;

-- strings
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$fuzzy":{"value":"River Trials","maxEdits":1}}}}');

-- like
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$like":"%Tra_ls"}},"sort":{"price":1}}');

-- escaped
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"code":{"$like":"A!_50!%","$escape":"!"}}}');

-- nearest
SELECT id FROM guide.books WHERE expr(by_book, '{}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3;

-- filtered
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"tags":"river"}}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3 WITH ann_options = {'rerank_k': 20};

-- combined
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":{"$match":"river"}}}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3;

-- jsonvector
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"river"},"sort":{"$vector":[1,0,0]},"candidates":20}') LIMIT 3;

-- binary
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$vector":{"$binary":"P4AAAAAAAAAAAAAA"}}}') LIMIT 3;

-- suggestions
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":"title","query":"ri","prefix":true}}}') LIMIT 3;

-- facets
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"price":{"$lte":20},"tags":"walk"}}');

-- dot
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"a&.b":7,"a&&b":8,"cost$":3,"edition.year":2025}}');

-- nulls
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"notes":{"$in":[null]}}}');

-- example
SELECT id FROM guide.books
WHERE expr(by_book, '{"v":1,"filter":{"_id":{"$in":[1,2,3]},"price":{"$lt":20}},"sort":{"price":1}}');

-- all
SELECT count(*) FROM guide.books WHERE expr(by_book, '{}');

-- example4
SELECT doc FROM guide.books WHERE id = 4;

-- wrongsort
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"title":"river","$vector":[1,0,0]}}') LIMIT 3;

-- aggregates
SELECT id FROM guide.books WHERE expr(by_book, '{"aggs":{"tags":true}}');

-- invalidpath
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"tags":{"$match":"river"}}}');

-- negative
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]},"$not":{"title":{"$match":"river"}}}}');

-- dollar
INSERT INTO guide.books (id,doc) VALUES (99,'{"$price":1}');

-- limit
SELECT id FROM guide.books WHERE expr(by_book, '{"sort":{"title":"river"}}');

-- badvector
SELECT id FROM guide.books WHERE expr(by_book, '{"sort":{"$vector":[1,0]}}') LIMIT 3;

-- candidates
SELECT id FROM guide.books WHERE expr(by_book, '{"sort":{"$vector":[1,0,0]},"candidates":2}') LIMIT 3;

-- duplicate
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"tags":"walk","tags":"night"}}');

-- exactnull
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"notes":null}}');

-- fuzzyfilter
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":{"$match":{"query":"rivver","fuzzy":{}}}},"sort":{"price":1}}');

-- prefixfilter
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":{"$match":{"query":"trai","prefix":true}}},"sort":{"price":1}}');

-- vectorcount
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"sort":{"$vector":[1,0,0]}}') LIMIT 3;

-- bothwalk
SELECT tenant,id FROM guide.shelf WHERE tenant IN ('north','south')
AND expr(by_shelf, '{"filter":{"tags":"walk"},"sort":{"price":1}}') LIMIT 3;

-- empty
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"filter":{"$or":[]}}');

-- phrase
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":"trails river"}}}');

-- numbers
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"price":12.0,"tags":"river"}}');

-- nested
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"edition":{"pages":96,"year":2025}}}');

-- filteronly
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"sale":{"$exists":true,"$ne":null}}}');

-- nofield
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]},"$not":{"sale":{"$gt":10}}},"sort":{"price":1}}');

-- invalidgroup
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":{"$not":{"$eq":"River Trails"}}}}');

-- viaid
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"_id":{"$in":[1,2,3]},"price":{"$lt":18}}}');

-- introfilter
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"river","price":{"$lt":20}}}');

-- latest
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND expr(by_shelf, '{"filter":{"tags":"birds"},"sort":{"published":-1}}') LIMIT 3;

-- latesttitle
SELECT id FROM guide.shelf WHERE tenant = 'north'
AND expr(by_shelf, '{"filter":{"title":{"$match":"river"}},"sort":{"published":-1}}') LIMIT 3;

-- countwalk
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk"}}') LIMIT 2;

-- prefixone
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":"title","query":"r","prefix":true}}}') LIMIT 5;

-- invalidversion
SELECT id FROM guide.books WHERE expr(by_book, '{"v":2}');

-- tooexpansive
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":{"$like":"%"}}}');

-- textlist
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":"title","query":"river","matchCriteria":"all"}}}') LIMIT 3;

-- leadingzero
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"filter":{"tags.00":{"$exists":false}}}');

-- nenull
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"filter":{"notes":{"$ne":null}}}');

-- ninnull
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"filter":{"notes":{"$nin":[null]}}}');

-- notlike
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"filter":{"$not":{"sale":{"$like":"b%"}}}}');

-- pathcount
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"sort":{"price":1}}');

-- oneletter
SELECT id FROM guide.books WHERE expr(by_book, '{"sort":{"$search":{"path":"title","query":"river r","matchCriteria":"all","prefix":true}}}') LIMIT 3;

-- arraytypo
SELECT count(*) FROM guide.books WHERE expr(by_book, '{"filter":{"tags":{"$fuzzy":"wlak"}}}');

-- digittypo
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"code":{"$fuzzy":"A_51%"}}}');

-- suffix
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"tags":"river","title":{"$like":"%ds"}}}');

-- free
SELECT id FROM guide.books WHERE id = 1 AND expr(by_book, '{}');

-- pinned
SELECT id FROM guide.books WHERE id = 1 AND expr(by_book, '{"sort":{"price":1}}');

-- annlimit
SELECT id FROM guide.books WHERE expr(by_book, '{}') ORDER BY embedding ANN OF [1,0,0];

-- twoorders
SELECT id FROM guide.books WHERE expr(by_book, '{"sort":{"price":1}}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3;

-- rerank
SELECT id FROM guide.books WHERE expr(by_book, '{}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3 WITH ann_options = {'rerank_k': 2};

-- pruning
SELECT id FROM guide.books WHERE expr(by_book, '{}')
ORDER BY embedding ANN OF [1,0,0] LIMIT 3 WITH ann_options = {'use_pruning': false};

-- pathanalyzer
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"tags":{"$match":"trail-10"}}}');

-- norwords
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"$nor":[{"title":{"$match":"shoe"}},{"tags":{"$match":"gore-tex"}}]},"sort":{"title":1}}');

-- mixedanalyzers
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"title,tags":{"$match":"the run trail-10"}}}');

-- exactphrase
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$phrase":"river trails"}}}');

-- phraseslop
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"summary":{"$phrase":{"query":"safe route","slop":1}}}}');

-- wordlike
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"summary":{"$match":{"like":"%light%"}}},"sort":{"price":1}}');

-- anyword
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"tags":{"$match":{"like":"%"}}},"sort":{"title":1}}');

-- elemmatch
SELECT id FROM guide.items
WHERE expr(by_item, '{"filter":{"sizes":{"$elemMatch":{"$gte":38,"$lt":41}}}}');

-- allshelves
SELECT tenant,id FROM guide.shelf
WHERE expr(by_shelf, '{"sort":{"published":-1}}') LIMIT 3;

-- attrmatch
SELECT id FROM guide.specs
WHERE expr(by_spec, '{"filter":{"attributes.shell":{"$match":"waterproof"}}}');

-- uuidtyped
SELECT id FROM guide.refs
WHERE expr(by_ref, '{"filter":{"ref":{"$uuid":"550e8400-e29b-41d4-a716-446655440000"}}}');

-- uuidstring
SELECT id FROM guide.refs
WHERE expr(by_ref, '{"filter":{"ref":"550e8400-e29b-41d4-a716-446655440000"}}');

-- countindex
SELECT count(*) FROM guide.books
WHERE expr(by_book, '{"filter":{"tags":"walk","price":{"$lte":25}}}');

-- collectmatch
SELECT id FROM guide.notes
WHERE expr(by_note, '{"filter":{"all":{"$match":"river tarp"}}}');

-- exactedits
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":{"query":"mp","fuzzy":{"exactEdits":true}}}},"sort":{"price":1}}');

-- perpath
SELECT id FROM guide.people
WHERE expr(by_person, '{"sort":{"$search":{"path":["first","last"],"query":"robin smith"}}}') LIMIT 2;

-- crossfields
SELECT id FROM guide.people
WHERE expr(by_person, '{"sort":{"$search":{"path":["first","last"],"query":"robin smith","type":"cross_fields"}}}') LIMIT 2;

-- twosort
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"price":1,"title":1}}') LIMIT 5;

-- shoplist
SELECT id FROM guide.listings
WHERE expr(by_listing, '{"sort":{"inStock":-1,"price":{"order":"asc","missing":"_last"},"name":1}}');

-- channelmsg
SELECT sent FROM guide.messages WHERE channel = 'news'
AND expr(by_message, '{"filter":{"text":{"$match":"sale"}},"sort":{"$key.sent":-1}}') LIMIT 2;

-- wordregex
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$match":{"regex":"tra(il|ck)"}}},"sort":{"price":1}}');

-- bestfields
SELECT id FROM guide.books
WHERE expr(by_book, '{"sort":{"$search":{"path":["title","summary"],"query":"read map","matchCriteria":"all","type":"best_fields"}}}') LIMIT 5;

-- mostfields
SELECT id FROM guide.articles
WHERE expr(by_article, '{"sort":{"$search":{"path":["title","exact"],"query":"running","type":"most_fields"}}}') LIMIT 2;

-- badtype
SELECT id FROM guide.people
WHERE expr(by_person, '{"sort":{"$search":{"path":["first","last"],"query":"robin","type":"other"}}}') LIMIT 2;

-- minwords
SELECT id FROM guide.items
WHERE expr(by_item, '{"sort":{"$search":{"path":["title","tags"],"query":"warm merino trail socks","minimumShouldMatch":"75%"}}}') LIMIT 5;

-- wholeregexp
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"code":{"$regexp":"[A-Z]_[0-9]{2}%"}}}');

-- badregex
SELECT id FROM guide.books
WHERE expr(by_book, '{"filter":{"title":{"$regex":"River"}}}');

-- phrasepath
SELECT id FROM guide.posts
WHERE expr(by_post, '{"filter":{"title":{"$phrase":"winter trail"}}}');
