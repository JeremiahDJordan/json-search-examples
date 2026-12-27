SELECT id FROM guide.books WHERE expr(by_book, '{"filter":{"title":"Loan Copy"}}');
DELETE FROM guide.books WHERE id = 37;
