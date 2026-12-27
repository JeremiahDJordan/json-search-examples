INSERT INTO guide.books (id,doc) VALUES (37,'{"title":"Trial Copy"}');
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Trial Copy"}}');
UPDATE guide.books SET doc = '{"title":"Revised Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Trial Copy"}}');
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Revised Copy"}}');
DELETE doc FROM guide.books WHERE id = 37;
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"_id":37}}');
UPDATE guide.books USING TTL 2 SET doc = '{"title":"Loan Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Loan Copy"}}');
