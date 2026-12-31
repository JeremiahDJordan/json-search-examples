# Tarn & Timber

Cassandra JSON search is a preview. Names and options may change before release.

Follow the [container quick start](../../README.md#quick-start) and open [the shop on port 31452](http://127.0.0.1:31452/).

This fictional outdoor shop has 6,000 products. Try `wterproof prka`, `Kestrel parkas`, `1004` or `32L`. Open **How made** to see the last action’s prepared CQL, bound values, rows returned and sum of statement times. The drawer omits cursor values.

**Local demo only.** Anyone who can reach the app can change prices and stock. There is no login. Keep it on loopback and use disposable data. Edits require a JSON POST with an Origin whose host matches the shop’s. These browser checks do not authenticate callers. The pack saves prices in browser storage, reserves no stock and places no orders.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/catalog-dark.webp">
  <img src="images/catalog-light.webp" alt="The shop's start page with search box, categories, filters with counts and product cards.">
</picture>

## Run the shop directly with Python

Use Linux on arm64 or x86-64, Python 3.12 (3.11 also works) and a reachable Cassandra build with the preview JSON index. Stock Cassandra lacks this index.

From [apps/store](./), with a single preview node in `datacenter1` listening on port 31421, run

```sh
python3.12 -m venv venv
. venv/bin/activate
python -m pip install -r requirements.txt
python fetch_models.py
python app.py
```

Open [the shop](http://127.0.0.1:31432/) or [Inventory Admin](http://127.0.0.1:31432/admin). The first start creates the schema and loads the catalog. Check readiness with `curl -i http://127.0.0.1:31432/health`. It returns 503 while starting or if the catalog marker cannot be read, then 200 when ready. The app keeps trying if Cassandra is offline.

To run the tests, use a second terminal in this directory with the same environment settings. Run `venv/bin/python tests/test_store.py`. The tests create a random `shop_test_…` keyspace, start two app instances and drop their own keyspace on teardown. The database account needs permission to create and drop test keyspaces. A test run does not use the running shop or its keyspace.

| Environment variable | Default | Use |
| --- | --- | --- |
| CASSANDRA_CONTACT_POINTS | 127.0.0.1:31421 | Comma-separated host:port pairs reachable from the app |
| CASSANDRA_LOCAL_DC | datacenter1 | Local data center name |
| CASSANDRA_KEYSPACE | store_demo | A dedicated keyspace for the shop |
| REPLICATION_FACTOR | 1 | Use 3 with three local replicas |
| LISTEN_ADDRESS | 127.0.0.1 | HTTP bind address |
| PORT | 31432 | HTTP port |
| MODEL_DIR | ./models | Set before both model preparation and startup |
| EMBEDDING_THREADS | 3 | CPU threads for ONNX inference |

`fetch_models.py` downloads the pinned model and tokenizer from Hugging Face, checks both SHA-256 digests and builds `catalog.npz` with the documents and their embeddings. Runtime reads these files without downloading or writing models. No persistent app files need `DATA_DIR`. The container uses a read-only root, a temporary /tmp and Python bytecode writes disabled. The app logs to stdout.

## Follow a search

The links below use the container port `31452`. For a standalone shop, change the port to `31432`.

Start with [store/search.py](store/search.py). The browser calls `GET /api/products`. [store/web.py](store/web.py) converts selected options to typed values and calls `browse`. Open **How made** after each example below to see the actual statement and parameters.

Both vector searches use one prepared statement at LOCAL_ONE. The shop binds a JSON filter or `{}` for the full catalog, a list of 384 floats, the result limit and the number of candidates to rerank. Search by meaning requests 60 results from 300 candidates. The product page requests 6 similar items from 60 candidates.

```cql
SELECT doc FROM gear WHERE expr(gear_search, ?)
ORDER BY embedding ANN OF ? LIMIT ? WITH ann_options = {'rerank_k': ?}
```

1. **Keywords.** [Kestrel parkas](http://127.0.0.1:31452/?q=Kestrel+parkas) calls `expression`. A `match` clause in `bool.must` ranks matches against the collecting path `all`, which combines `name`, `brand`, `tags`, `subcategory` and `description` into one analyzed field. With `"operator": "and"`, all words must match, even across those sources. The English analyzer stems plurals. The shop has no phrase search, so an empty `phrase_paths` leaves the positions of the words out of the index. `"fuzziness": "AUTO"` with `"prefix_length": 1` allows up to two edits after the first character, with lower limits on short words.

```json
{
  "query": {
    "bool": {
      "must": [{
        "match": {
          "all": {
            "query": "Kestrel parkas",
            "operator": "and",
            "fuzziness": "AUTO",
            "prefix_length": 1
          }
        }
      }]
    }
  }
}
```

Try [two typos sorted by price](http://127.0.0.1:31452/?q=wterproof+prka&sort=price_asc). The `match` clause stays in `bool.must` and a `sort` array orders matches by price, breaking ties by rating. Top-rated views order by rating and then review count.

```json
{
  "query": {
    "bool": {
      "must": [{
        "match": {
          "all": {
            "query": "wterproof prka",
            "operator": "and",
            "fuzziness": "AUTO",
            "prefix_length": 1
          }
        }
      }]
    }
  },
  "sort": [{"price": "asc"}, {"rating": "desc"}]
}
```

2. **Suggestions and numbers.** Suggestions use fixed CQL statements. Type `stormr` to run `ORDER BY (doc.name^3, doc.brand^2) BM25 OF ? LIMIT 6 WITH bm25_options = {'prefix': 'true'}` against the unstemmed typing paths. Product-number suggestions run `WHERE doc.sku LIKE ? ORDER BY doc.rating DESC, doc.review_count DESC LIMIT 6`. In the catalog, product-number fragments use `wildcard` on `sku`. At five characters or more, `SELECT id FROM gear WHERE doc.sku LIKE ? LIMIT 1` checks whether the number exists before applying filters. Only a missing number switches to `fuzzy` on `sku`. Try [a mistyped number](http://127.0.0.1:31452/?q=TT-OWR-44496). Known capacities such as `32L` match the `sizes` array with a `term` filter.
3. **Filters.** In [Outerwear](http://127.0.0.1:31452/?category=outerwear) open Insulation and pick Merino. `filters` appends OpenSearch `term` and `range` clauses to `bool.filter`, including nested paths such as `specs.insulation`. Because `brand` is an analyzed text path, whole-value brand filters use `brand.keyword`. Choosing a different category clears size and category-specific options. Other groups replace their own selection while retaining all others. Price bands use `gte` for the lower bound and `lt` for the upper bound.
4. **Meaning.** Try [a rainy hike](http://127.0.0.1:31452/?q=something+warm+for+a+rainy+hike&mode=hybrid). Only text queries sorted by relevance can combine rankings. `hybrid` asks for 60 text hits with `"operator": "or"` and 60 vector neighbors with 300 candidates under the same filters. Each list contributes `1 / (60 + rank)` per product, starting at rank 1. The combined list has at most 120 items. Field sorting switches back to all-word keyword search. Hybrid hides counts because a lexical count would miss vector-only hits.
5. **Similar items.** [A product](http://127.0.0.1:31452/product/TT-OWR-10000) takes one primary-key read and one vector search. `similar` uses the saved vector, excludes the current ID with `bool.must_not` and `ids`, and filters by availability, price range and optionally category before choosing six neighbors from 60 candidates.
6. **Edits.** [Edit that product](http://127.0.0.1:31452/admin?sku=TT-OWR-10000). The app reads the document, changes the price, stock and availability together, then verifies the index with a CQL path query (`WHERE doc.sku = (text) ? AND doc.price = (double) ? AND doc.stock = (int) ? AND doc.in_stock = (boolean) ? LIMIT 1`). Look at the three statements before starting another search. Right after an edit, a vector search such as search by meaning or similar items can still miss the change, because it asks only one replica, which may not have it yet. A read by key at LOCAL_QUORUM shows it. Already open pages need a refresh. Concurrent editors can overwrite each other.

| A product | How made, for a search by meaning |
| --- | --- |
| <img src="images/product.webp" alt="A jacket with price, stock, sizes and its own fields." width="620"> | <img src="images/statements.webp" alt="The drawer shows the prepared CQL statement, its JSON expression, rows and time." width="260"> |

### Cost of a page

The browser loads the products first and fetches the open filter groups in a second request so the page does not wait for counts. `facets` runs `SELECT count(*)` at LOCAL_ONE for every option in an open group concurrently with a shared 200 ms deadline. An option whose count is not ready by then falls back to a key-only `LIMIT 101` query at LOCAL_QUORUM, showing `100+` only when more than 100 products match. Each option needs its own lookup. Limiting returned keys does not cap the index work needed to find them.

| Action | CQL statements |
| --- | --- |
| Start page | 13 = 6 categories + 1 availability + 4 prices + 1 page + 1 cursor write |
| Outerwear with the default groups | 13 when there is a next page |
| Open Brand | 12 for the brands alone |
| Change a filter with Brand still open | 25 when there is a next page |
| First hybrid page | 2 searches and up to 1 cursor write |
| Show more | 1 cursor read, 1 page read and up to 1 cursor write |

The final page needs no cursor write. A long product number adds the existence check. Suggestions cost one query per completed typing pause. Counts are recomputed on each search. A single static SVG file supplies the artwork. The browser chooses the shape and color from each result. A large shop could precompute counts for popular categories, count fewer options or omit numbers on arbitrary searches.

### Limits and storage

- `Queries.run` serializes dictionaries with `json.dumps` and binds values to prepared statements. Schema creation uses plain CQL. See [app.py](app.py) for the exact index options. This SAI implementation supports sorting without a list of sort paths. Only SKU needs a pattern index.
- Ranked text and vector queries require a CQL limit of at most 1,000. The driver fetches 24 products per catalog page by default. For more keyword matches use a field sort or narrow the search. There is no jump to an arbitrary sorted page.
- `pages` stores the driver’s paging state behind a random token for 15 minutes, bound to the search and page size. A second copy can continue after a restart. Unknown, expired and mismatched cursors return HTTP 410. Hybrid pages keep the remaining ranked IDs and read current documents with the filters reapplied. Paging gives no snapshot across concurrent edits.
- `gear` has one partition per product. A JSON document in `doc` holds the fields. The 384 floats in `embedding` have a cosine SAI index. [store/data.py](store/data.py) generates the products and encodes vectors. A conditional write in `shop_load` elects one loader. Its claim expires after five minutes if it crashes. The completed marker persists. A catalog or model change requires another run of `python fetch_models.py` and a fresh keyspace. Changing the replication variable does not alter an existing keyspace.
- The app uses NetworkTopologyStrategy and LOCAL_QUORUM for reads and writes, except vector searches and filter counts (`SELECT count(*)`), which use LOCAL_ONE and read one replica, and LOCAL_SERIAL for the conditional load. At replication factor 3, two local replicas form a quorum, and a vector search or filter count asks another replica if one fails. Right after a write, a vector search or a filter count can still miss the change, because it asks only one replica, which may not have it yet. A read by key at LOCAL_QUORUM shows it. At factor 1 the sole replica must answer.

## Model notice

The [Qdrant ONNX conversion](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-q/tree/aa8f8b060edb00e03bfdd08813a2949946c8ba55) of [BAAI BGE small English v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) is marked MIT. The upstream FlagEmbedding project carries this notice.

MIT License

Copyright (c) 2022 staoxiao

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
