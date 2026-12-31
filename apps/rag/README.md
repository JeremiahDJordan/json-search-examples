# Folio — ask a question about a collection

**Preview.** Cassandra JSON search names and options may change before release.

Follow the [container quick start](../../README.md#quick-start) and open [Folio on port 31451](http://127.0.0.1:31451/).
Click **How do I list snapshots?** to ask about the Apache Cassandra 5.0 documentation. Open a citation to read the passage
and follow its link to the section on the Apache Cassandra site. Then expand **What happened** to inspect the CQL and the bound values. Switch to **Workshop** to try
the same queries on three passages. **Add document** accepts a Markdown or text file or pasted text.
Use a new collection name or add to one you made.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/answer-dark.webp">
  <img src="images/answer-light.webp" alt="Folio answers a question about snapshots, cites a passage with the matching words marked and lists the searches it ran.">
</picture>

## Run Folio directly with Python

Use Python 3.12 on Linux or an Apple silicon Mac. Run Cassandra with the JSON index. The public 5.0 release
supplies the documents. The server needs the preview feature. From [apps/rag](./) run

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements.txt
python fetch_models.py
python app.py
```

Open [Folio on port 31431](http://127.0.0.1:31431/). Press Enter to ask
a question and Shift+Enter for a new line. The first run downloads about 1.2 GB of model files
during the fetch step. Startup embeds and writes the passages. Allow extra time on a slow connection or CPU.
The server runs offline by default. Stop it with Ctrl+C.

### Standalone settings

Set these before starting the server. Run the fetch step with the same `MODEL_DIR` as the server.

| Variable | Default | Use |
| --- | --- | --- |
| `CASSANDRA_CONTACT_POINTS` | `127.0.0.1:31421` | Comma-separated host and port pairs |
| `CASSANDRA_LOCAL_DC` | `datacenter1` | Local data centre for routing and replication |
| `CASSANDRA_KEYSPACE` | `rag_demo` | Dedicated keyspace for this example |
| `REPLICATION_FACTOR` | `1` | Use `3` on a three-node cluster |
| `LISTEN_ADDRESS`, `PORT` | `127.0.0.1`, `31431` | HTTP listener |
| `MODEL_DIR` | `./models` | Model files, read-only at runtime |
| `DATA_DIR` | `./data` | Reserved for local data. All uploads go directly into Cassandra, so no volume is needed. |
| `OPENAI_BASE_URL` | unset | Chat Completions base URL including the API version, usually ending in `/v1` |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name understood by that endpoint |
| `OPENAI_API_KEY` | unset | Optional bearer token for that endpoint |
| `PROMPT_BYTES` | `3300` for the remote `system` model, `12000` otherwise | UTF-8 byte budget for instructions, question and passages |
| `QUOTES_ONLY` | unset | Set to `1` to skip answer generation |

`GET /health` returns 503 while waiting for Cassandra or preparing the index, and 200 when ready.
In an image, fetch the models at build time and set `PYTHONDONTWRITEBYTECODE=1` at runtime.
No browser build or writable home directory is needed.

## How the data is laid out

[database.py](database.py) creates the keyspace, tables and indexes from the [schema.cql](schema.cql) template.
It substitutes the configured keyspace, data centre and replication factor. Existing schema stays
as it is. The app has no phrase search, so an empty `phrase_paths` leaves the positions of the words
out of the index. Use NetworkTopologyStrategy with three replicas per data centre in production. This example
uses one data centre and LOCAL_QUORUM for reads and writes, except vector searches, which use
LOCAL_ONE and read one replica. Right after an upload, a vector search can still miss the change,
because it asks only one replica, which may not have it yet. A read by key at LOCAL_QUORUM shows it.

* Each passage has its own partition in `passages`. Its key combines a document group, source page
  and ordinal. Cassandra hashes the whole key, so a large collection can span the cluster. A partition
  per collection would put every passage of a large collection on the same replicas. The trade-off is
  that a search may contact many replicas, even for a small collection.
* The JSON document lives in `doc text`. It contains the collection, section, title, heading path,
  final heading, source page, version, kind, ordinal and text. Passages of the Cassandra documentation
  also have the web address of their section. The JSON index analyzes the title,
  final heading and text with the English analyzer. It stems words and removes common English words.
  Equality filters use the other JSON fields.
  A separate storage-attached index on `embedding vector<float, 384>` uses cosine similarity.
* The filter menus come from `facets`, which records one row per collection and source file. The
  `imports` table records a completed load. Restarting after completion skips the import. Concurrent
  starts or a restart after a crash can repeat work. The same source and ordinal produce the same
  key, so repeated writes replace the same passages.
* The two small bookkeeping tables have no JSON index.

[passages.py](passages.py) reads the page bodies from the bundled archive, skips include directives,
and starts a new passage at each heading. It splits long bodies near a sentence or word boundary
at up to 950 characters. AsciiDoc processing is deliberately partial. Some markup remains and
examples referenced by include directives are missing. Markdown supports hash headings. Plain text
splits by length. The **Section** menu uses the top-level documentation folder or the section you enter.
**Kind** distinguishes AsciiDoc, Markdown and plain text.

It also works out the web address of each section on [cassandra.apache.org](https://cassandra.apache.org/doc/5.0/).
A file that is only included in other pages gets the address of a page that includes it, or of its source on GitHub.

The unmodified archive contains Apache Cassandra documentation under the Apache License 2.0,
including LICENSE.txt and NOTICE.txt. To reproduce it from a local Apache Cassandra repository,
set `CASSANDRA_REPO` to that checkout and run

```sh
git -C "$CASSANDRA_REPO" archive --format=tar.gz cassandra-5.0.9 LICENSE.txt NOTICE.txt \
  'doc/modules/cassandra/pages/*.adoc' > cassandra-5.0.9.tar.gz
```

## Follow one question

1. [web/app.js](web/app.js) sends **How do I list snapshots?** and the current filters to
   `POST /ask`. [app.py](app.py) keeps collection and any selected section and kind.
2. [search.py](search.py) binds the filter in OpenSearch's query language to `expr(passages_json, ?)` and
   binds the full question to `BM25 OF ?`. The English analyzer stems words and drops common ones.
   The weights give a match in a heading more influence than a match in the body. With `operator: OR`,
   passages matching any word qualify, and with `tie_breaker: 0.3`, a word in both the heading and the
   body adds 30% of its body score too.

```cql
SELECT id, doc FROM passages WHERE expr(passages_json, ?)
ORDER BY (doc.title^2, doc.heading^3, doc.text) BM25 OF ?
LIMIT 20 WITH bm25_options = {'operator': 'OR', 'tie_breaker': 0.3}
```

```json
{"query": {"bool": {"filter": [{"term": {"collection": "Apache Cassandra"}}]}}}
```

3. The encoder turns the question into 384 numbers. Folio binds the same filter JSON as the first
   value and the list of floats as the second, and runs this statement at `LOCAL_ONE`. The **Meaning** row shows both. The times include
   reading the rows and exclude embedding and answer generation.

```cql
SELECT id, doc FROM passages WHERE expr(passages_json, ?)
ORDER BY embedding ANN OF ? LIMIT 20
```

4. Reciprocal rank fusion adds `1 / (60 + rank)` for each list containing a passage. Rank starts at
   one. The app keeps five hits, then reads the previous and next passage of the top hit by key
   if they are missing. It puts the neighbours
   immediately after the first hit so they get priority when the prompt is full.
5. [answer.py](answer.py) sends numbered passages and the question to the model. The prompt treats
   passages as untrusted data. A zero citation means the answer is missing. The browser reads
   newline-delimited JSON as it arrives and builds the text, highlights and links with DOM text nodes.
   For each sentence the app looks for the longest match of at least five consecutive words in a
   heading or passage. Otherwise it keeps the model's leading citation for that sentence. It links
   each distinct source once at the end. Check the passages before relying on the answer.

Try **Workshop** next. Choose **Schedule** under **Section** and ask **Where is the workshop?**
Both the words search and the vector search bind the same filter below, keeping the packing list
out of both rankings so the Copper Room rises to the top.

```json
{
  "query": {
    "bool": {
      "filter": [
        {"term": {"collection": "Workshop"}},
        {"term": {"section": "Schedule"}}
      ]
    }
  }
}
```

## Change the model

[fetch_models.py](fetch_models.py) pins Hugging Face revisions and checks SHA-256 digests
from [checksums.txt](checksums.txt). FastEmbed runs [BGE Small English v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5)
(MIT) on CPU. The local answer model is [Qwen2.5 1.5B Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct)
(Apache 2.0), quantized to four bits for ONNX Runtime GenAI. The downloads come from
[Qdrant’s BGE port](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q) and
[litetune’s Qwen port](https://huggingface.co/litetune/qwen2.5-1.5b-instruct-onnx-genai).
The former includes the model card declaring the MIT licence. The latter includes the Apache licence file.

To change answer models, set
`OPENAI_BASE_URL` and `OPENAI_MODEL`. The app appends `/chat/completions` and expects a streaming
response. **This sends the question and retrieved passages to that endpoint.** No endpoint is contacted
when the URL is unset. The app quotes passages if the model is missing, busy locally, fails or gives
an unusable initial citation. The app requests up to 130 answer tokens and keeps a truncated reply if
the endpoint signals a length limit. A refusal or broken stream replaces partial text with quotes.

To replace the encoder, update its files, checksums and name, change the vector dimension in
[schema.cql](schema.cql) if needed and start with a fresh keyspace. All stored passages and questions
must use the same encoder.

### On a Mac

On macOS 27, turn on Apple Intelligence. An administrator must review and accept the licence
with `sudo /usr/bin/fm license` before first use. Run `/usr/bin/fm serve` in Terminal and leave it
running. **Keep the default loopback address. This server has no login.**

For a direct run, follow the Python setup above. To skip Qwen, use `ANSWER_MODEL=none python fetch_models.py`
for the download step. This still fetches the encoder. Then run

```sh
unset OPENAI_API_KEY
export OPENAI_BASE_URL=http://127.0.0.1:1976/v1
export OPENAI_MODEL=system
python app.py
```

For a container, use `ANSWER_MODEL=none ./examples build` from the repository root to omit Qwen.
Export the two variables above before `./examples up`, changing the base URL for your engine. Use `http://host.docker.internal:1976/v1` on Docker Desktop
or `http://host.containers.internal:1976/v1` on Podman. Folio sends `Host: localhost:1976` for these
aliases because `fm` rejects the alias in that header. If the container cannot reach the Mac's
loopback listener, run Folio directly on the Mac.

For Ollama, start `ollama serve` if needed and use `http://127.0.0.1:11434/v1` with an installed model
from `ollama list`. For LM Studio, load a model, start the local server in Developer and use
`http://127.0.0.1:1234/v1` with the model identifier it shows. Set `OPENAI_MODEL` to the chosen name.
For containers, substitute the same host aliases and keep the respective ports.

For `fm`, Folio drops trailing passages until the message text fits in 3,300 UTF-8 bytes, including instructions,
question and JSON escaping. This conservative estimate leaves space in a 4,096-token context for
chat formatting and a 130-token answer. **What happened** shows how many passages went into the
prompt. If even one passage exceeds the budget, Folio quotes text instead. The `system` model honors `max_completion_tokens` and ignores `max_tokens`, which Folio
uses for other models. Even a truncated `fm` answer can report a normal stop.

We tested streaming, the output limit, an unsupported model, missing evidence and the Host headers
through a tunnel to `fm serve` on macOS 27.2.1. A [stand-in server](test_endpoint.py) tested a safety
refusal and interrupted streams. We haven't tested the app inside a container on a Mac, Ollama or
LM Studio. See [Apple's WWDC26 session](https://developer.apple.com/videos/play/wwdc2026/334/)
and the [fm serve guide](https://github.com/llostinthesauce/fm-guide/blob/main/docs/serve-api.md).

## Checks and limits

With the app ready, use the same environment and run

```sh
python test_rag.py
python evaluate.py
```

The tests cover passage splitting, fusion, citations, uploads, HTTP streaming and both searches on the node. [evaluate.py](evaluate.py)
pairs 15 questions with exact source pages and ordinals. It reports the target's rank in the first five
before adding neighbours and fails if a combined search misses. In the sample run, words found 13 of 15,
meaning found 15 and fusion found 15. These questions helped choose the analyzer and fusion constant. They check
retrieval on this corpus and say nothing about the accuracy of generated answers. Approximate vector
search results can vary.

* Anyone who can reach the app can read all collections and add documents. Filters provide no access
  control. Use disposable, public material only. An upload with the same collection and file name
  replaces the old text. The writes and removal of old trailing passages are separate operations.
  An interrupted or concurrent replacement can leave mixed results. There is no deletion UI.
  Uploads accept UTF-8 text up to 60,000 characters and 150 passages. The JSON request body must
  fit in 300,000 bytes. Questions allow 300 characters. The English encoder truncates long inputs at 512 tokens.
* A vector search can find close passages even for an unrelated question. The model can still invent a
  fact, follow instructions inside a document, give the wrong citation or miss evidence. Quote mode shows
  candidates without claiming an answer.
* The demo loads a small corpus, reads all menu entries, and runs two ranked queries per question.
  Both searches and the initial embedding pass cost CPU. Only one local answer runs at a time.
