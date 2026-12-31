SELECT id FROM guide.books WHERE doc.tags = (text) ?
ORDER BY embedding ANN OF ? LIMIT ? WITH ann_options = {'rerank_k': ?};

SELECT id FROM guide.books WHERE expr(by_book, :expression)
ORDER BY embedding ANN OF :embedding LIMIT :rows_wanted
WITH ann_options = {'rerank_k': :k};
