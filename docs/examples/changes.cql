INSERT INTO guide.books (id,doc) VALUES (37,'{"title":"Trial Copy"}');
SELECT id FROM guide.books WHERE doc.title = 'Trial Copy';
UPDATE guide.books SET doc = '{"title":"Revised Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE doc.title = 'Trial Copy';
SELECT id FROM guide.books WHERE doc.title = 'Revised Copy';
DELETE doc FROM guide.books WHERE id = 37;
SELECT id FROM guide.books WHERE id = 37 AND doc.title IS NOT MISSING;
UPDATE guide.books USING TTL 2 SET doc = '{"title":"Loan Copy"}' WHERE id = 37;
SELECT id FROM guide.books WHERE doc.title = 'Loan Copy';
