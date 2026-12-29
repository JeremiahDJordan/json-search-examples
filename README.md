# JSON search examples

This is a preview of JSON search in a Cassandra 5.0 development build. Names and options may change before release.

* The [guide](https://jeremiahdjordan.github.io/json-search-examples/) ([source](docs/)) covers indexing a JSON document in a text column and searching it with CQL.
* [Folio, the document chat app](apps/rag/) answers questions from the Cassandra documentation and cites the passages it used. You can add your own Markdown or text files.
* [Tarn & Timber, the sample shop](apps/store/) searches 6,000 outdoor products. Try a misspelled name, compare filter counts or edit stock and search for the change.
* The [cluster](cluster/) runs three nodes on one machine. The apps use separate keyspaces in one data centre, `dc1`, with one replica per rack.

| [Folio](apps/rag/) | [Tarn & Timber](apps/store/) |
| --- | --- |
| <picture><source media="(prefers-color-scheme: dark)" srcset="apps/rag/images/answer-dark.webp"><img src="apps/rag/images/answer-light.webp" alt="Folio answers a question about snapshots, cites a passage with the matching words marked and lists the searches it ran." width="420"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="apps/store/images/catalog-dark.webp"><img src="apps/store/images/catalog-light.webp" alt="The shop's start page with search box, categories, filters with counts and product cards." width="420"></picture> |

## What you need

* Bash 4.4 or later, Git 2.18 or later and either rootless Podman 5 or Docker 23 or later with BuildKit and Buildx. The smoke test also needs curl.
* About 8 GiB for the cluster. Allow 12 GiB of memory for the full example, including local inference. Leave at least 8 GiB of free container storage for the build and 1 GiB free in this checkout.
* Network access to GitHub, Red Hat's registry and UBI repositories, the Apache archive, Maven Central, PyPI and Hugging Face during the build. The builder supplies the JDK and Ant. No subscription or model API key is needed.

## Quick start

Get the [repository](https://github.com/JeremiahDJordan/json-search-examples) if you haven't already.

```sh
git clone https://github.com/JeremiahDJordan/json-search-examples.git
cd json-search-examples
```

From the repository root, run

```sh
./examples doctor
./examples build
./examples up
```

The first command checks for missing tools and shows install commands for your platform. It never installs anything. On macOS, put Homebrew's Bash first on `PATH`. For Podman on macOS, run `podman machine init --memory 12288 --disk-size 60` once, then `podman machine start`. For Docker Desktop, start the app and check the limits under **Settings → Resources**. On a new Mac installation, the script can check free space inside Docker Desktop only after the first Cassandra image is built.

The first build downloads the models and prepares the shop embeddings. On startup the script waits for each node to accept CQL before it starts the next. The apps create their tables and indexes and load the examples on first use. Wait for the script to print the addresses, then open [document chat](http://127.0.0.1:31451/) or [the shop](http://127.0.0.1:31452/).

### Try Folio

1. In [Folio](http://127.0.0.1:31451/), type **How does compaction work?** and click **Ask**. The wording of the answer can differ from the picture.
2. Click the number after a sentence. It is a citation.
3. Read the passage it opens. Words that match your question are marked.
4. Follow the link below it to the same section on the Apache Cassandra site.
5. Under **What happened**, open a search such as **Words**.
6. The first box is the CQL statement.
7. The second box is the JSON bound to its `?`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="apps/rag/images/quickstart-dark.webp">
  <img src="apps/rag/images/quickstart-light.webp" alt="Folio with seven numbered arrows. They point at the question, a citation in the answer, the cited passage, its link to the original page, the search named Words, its CQL and its bound JSON.">
</picture>

### Try the shop

1. In the shop, search for [Kestrel parkas](http://127.0.0.1:31452/?q=Kestrel+parkas).
2. Open **How made** to see the queries behind the page.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="apps/store/images/quickstart-search-dark.webp">
  <img src="apps/store/images/quickstart-search-light.webp" alt="The shop shows parkas. Numbered arrows point at the search box and the How made button.">
</picture>

The panel lists every statement in the order it ran.

1. Scroll to **top**, the search that found the products. The **count** entries fill the filters on the left.
2. Read its CQL, followed by the values bound to it. The first one is the JSON.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="apps/store/images/quickstart-queries-dark.webp">
  <img src="apps/store/images/quickstart-queries-light.webp" alt="The How made panel. Numbered arrows point at the entry named top and at its CQL and JSON.">
</picture>

[Inventory Admin](http://127.0.0.1:31452/admin?sku=TT-OWR-10000) lets anyone who can reach the shop save a new price or stock count.

1. Change the price or the stock count.
2. Click **Save to Cassandra**.
3. The shop searches for the new values and says whether it found them.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="apps/store/images/quickstart-admin-dark.webp">
  <img src="apps/store/images/quickstart-admin-light.webp" alt="Inventory Admin after a change. Numbered arrows point at the price and stock fields, the save button and the message that the search matched.">
</picture>

### Stop or resume

Run `./examples down` to stop the apps and cluster. Run `./examples up` to resume with your data. See [Commands](#commands) to remove the data as well.

### Run only the cluster

To use just Cassandra and the CQL shell, run `./examples build cluster` and `./examples up cluster`. Check the three racks and query the first node with

```sh
./examples nodetool node1 status
./examples cql -e 'SELECT cluster_name, data_center, rack FROM system.local;'
```

The examples use `NetworkTopologyStrategy` with replication factor 3 and `LOCAL_QUORUM`, except vector searches, which use `LOCAL_ONE`. Two live replicas can answer every search. This is a local demo with no login or TLS. Only CQL and the app ports are published, all on IPv4 loopback. Run it on a trusted machine.

## Build the server

By default, `./examples build` fetches the tip of the [poc/cep57-sai-json development branch](https://github.com/JeremiahDJordan/cassandra/tree/poc/cep57-sai-json). This is a development build. Stock Cassandra lacks the JSON index.

The script prints the commit and fetches a shallow copy into a temporary directory under `dist/`. The [builder](cluster/Containerfile.source) runs `ant jar` on JDK 11 and saves the server files in `dist/server/`. It uses public repositories and keeps a Maven download cache between builds. Git ignores `dist/`. The script keeps all images local.

The next build checks the branch tip and skips compilation if the commit matches. Set `SERVER_REPO` to another Git repository or `SERVER_BRANCH` to a branch name or full commit ID. Use `REBUILD_SERVER=1 ./examples build` to force a fresh build. The `up` command never fetches source.

If you already have a suitable server build, pass the checkout containing `bin/`, `conf/`, `lib/` and `build/*.jar` to the import script.

```sh
./cluster/import-server.sh /path/to/built-server
./examples build
```

Import replaces the local copy in `dist/server/`. Subsequent builds use that copy until you import another build or set `REBUILD_SERVER=1`.

## Commands

| Command | What it does |
| --- | --- |
| `./examples doctor` | Check the tools, container engine, memory and disk space. |
| `./examples build [cluster]` | Build local images. Add `cluster` to skip the apps. |
| `./examples up [cluster]` | Start missing services and wait for health checks. Add `cluster` to skip starting the apps. |
| `./examples status` | Show health or absence for each service. |
| `./examples logs NAME` | Print logs for `node1`, `node2`, `node3`, `rag` or `store`. |
| `./examples cql` | Open cqlsh on node1. Add `-e '...'` to run a statement. |
| `./examples nodetool NODE ...` | Run nodetool inside the named node. JMX stays inside the node. |
| `./examples down` | Stop the apps, drain and stop Cassandra in reverse order and remove the containers and network. Keep all five data volumes. |
| `./examples clean` | Ask before stopping the services and removing the project's data volumes. This also deletes uploaded documents and catalogue edits. |
| `./examples test` | Build, restart with the existing volumes, search both apps, repeat with node3 down, bring it back and search again. |

After changing the build, use `./examples down`, rebuild and run `./examples up`. Running containers keep the image they started with.

## Settings

Set environment variables before running the script. Use the same settings for subsequent commands. Run `./examples down` before changing them.

| Variable | Default | Meaning |
| --- | --- | --- |
| `ENGINE` | `podman` if installed, otherwise `docker` | Container engine |
| `CQL1_PORT`, `CQL2_PORT`, `CQL3_PORT` | `31441`, `31442`, `31443` | Host ports for the three nodes |
| `RAG_PORT`, `STORE_PORT` | `31451`, `31452` | Host ports for the two websites |
| `HEAP_MB` | `1280` | Heap per node in MiB, from 1024 to 2048. Each node has another 1280 MiB for off-heap use and the JVM. |
| `NETWORK_PREFIX` | `10.203.41` | First three octets of a /24 network for the cluster. Pick a free subnet before first use and keep it with the data. |

By default, the chat image includes a local answer model. Run `ANSWER_MODEL=none ./examples build` to skip that download and save about 1 GiB. The embedding model is still needed for search. With no answer model, the app quotes the passages it finds. You can also set `QUOTES_ONLY=1` when starting the full image.

To use a Chat Completions endpoint, export `OPENAI_BASE_URL` and `OPENAI_MODEL` before running `./examples up`. Choose an address the container can reach. Inside the container, `127.0.0.1` points back to the container itself. Set `OPENAI_API_KEY` in your environment if needed. The script passes these variables, `QUOTES_ONLY` and `PROMPT_BYTES` to the chat container by name. Anyone with access to the container engine can inspect its environment. A remote model receives the question and the retrieved passages. See the [chat settings](apps/rag/README.md#change-the-model) for details.

The apps connect to the nodes on the cluster network at addresses ending in .11, .12 and .13 on port 9042. Fixed addresses keep Cassandra's view of its peers stable across restarts. Use the included shell for CQL. Drivers outside this network can discover internal addresses they cannot reach.

To search within a tenant partition on a table with clustering columns, an operator must set `-Dcassandra.index.json.named_partitions=true` on **every node**. This is off by default. Without it, creating the index fails with `A JSON index needs a table without clustering columns`. The startup script enables it and turns off Lucene assertions for this build.

## Images

The script labels the resources it creates with `project=json-search-examples`. The containers share a dedicated bridge network. On Podman hosts with iptables and no nft executable, the script selects the iptables driver for its own commands. It leaves the system configuration alone.

The runtime Containerfiles pin the multi-architecture digests of the Red Hat UBI 9.8 builder and UBI Micro 9.8 runtime images. The builder installs into an empty root with DNF, disables weak dependencies, skips documentation and removes the package cache. UBI Micro has no package manager. Each service runs as UID 1001 with a read-only root, a temporary filesystem at `/tmp` and its own named data volume.

* [Cassandra](cluster/Containerfile.cassandra) includes headless OpenJDK 21, the server, nodetool and utilities used by the launch scripts. The foreground JVM drains on SIGTERM.
* [Python](cluster/Containerfile.python) builds a separate cqlsh image and one image per app. The builder installs wheels for Python 3.12 and runs each app's `fetch_models.py` to verify model files before copying them into the image. Runtime writes go to `/data` or `/tmp`. Models stay read-only.

## Tested here

The containers were tested on Linux arm64 with rootless Podman 5.4.2. The first server build took about four minutes with the JDK builder image cached and an empty Maven cache. Ant itself took just under two minutes. Model downloads and preparing the catalogue take additional time. Once the images were built, starting the nodes and both apps took about four minutes with empty volumes and just over two minutes with data. The host checks were tested with missing tools and Bash 3.2. The same Containerfiles target x86_64. Docker, x86_64 and macOS have not been tested.

## Troubleshooting

* **Missing server**  Run `./examples build` or import a complete build first. `cluster/check-dist.sh` checks the ignore rule and fails if anything under `dist/` is staged or tracked.
* **Port in use**  Set the affected variable to a free port, for example `export STORE_PORT=31552`.
* **Low memory**  Stop other workloads, reduce `HEAP_MB` or run just the cluster. Check the memory limit of the container engine's VM if it has one.
* **Slow startup**  Run `./examples status` and check the logs for the first unhealthy service. The initial document and product imports take longer than a restart.

## License

The code and documentation in this repository are available under the [Apache License 2.0](LICENSE). The bundled Apache Cassandra documentation has its own license and notice files inside the [archive](apps/rag/cassandra-5.0.9.tar.gz). The models that a build downloads keep the licenses of their authors.
