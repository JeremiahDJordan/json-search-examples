# JSON search guide

Start with the [quickstart](01-start.md). The site includes nine chapters, diagrams, [runnable examples](examples/README.md) and instructions for the example apps. The build reads the [setup](../README.md), [Folio](../apps/rag/README.md) and [shop](../apps/store/README.md) READMEs and their screenshots directly from the checkout. Edit those files to update the app pages. After a change to an app's pages, run `python3 capture.py` with both apps running to retake the screenshots of Folio and the quick start. It changes the stock of one product and puts it back.

From this directory, run `python3 build.py` and open `site/index.html` directly. Only Markdown is needed to build. The guide, screenshots and example download work offline. Links to source files open GitHub. Links to the apps require them to be running locally.

## Set up

Use Python 3.11 or later. On Debian 12, install Python and venv with `sudo apt-get install -y python3 python3-venv`. Check all prerequisites together with `python3 examples/prereqs.py`. It lists missing tools and installation commands. The individual programs check just what they need.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
npm ci --prefix examples --ignore-scripts
python3 examples/prereqs.py
python3 build.py
python3 check_site.py
```

The browser check uses an installed Chromium or Playwright browser. Set `CHROMIUM` to a specific executable if needed. The database tests include Node.js 18+ and JDK 17+. Maven resolves the [Java dependencies](examples/pom.xml). To use existing jars instead, set `DRIVER_CLASSPATH` to a complete classpath with the driver, Jackson and their dependencies.

## Use the example cluster

Start the three nodes from the repository root with `./examples up cluster` after building the cluster images. Check `./examples status`. Reserve the **guide** keyspace. The tests reload 36 books, use ID 37 for changes and submit an invalid write at ID 99. They leave both apps alone.

The drivers need the addresses Cassandra advertises inside the container network. With the default subnet, run these commands from `docs/`. Adjust the prefix if the cluster uses a different `NETWORK_PREFIX`.

```sh
export CASSANDRA_CONTACT_POINTS=10.203.41.11:9042,10.203.41.12:9042,10.203.41.13:9042
export CASSANDRA_LOCAL_DC=dc1 REPLICATION_FACTOR=3
export MAVEN_OPTS="${MAVEN_OPTS:-} -Duser.home=$HOME"
podman unshare --rootless-netns .venv/bin/python test.py
```

The last command runs the entire suite in rootless Podman's network namespace. The Maven setting keeps its cache in your home directory even when Java sees the user as root. From a development environment already on the `json-search-examples` network, run `python3 test.py` directly. To run only the loader without installing dependencies on the host, use the same exports with the tools image. Replace `podman` with `docker` for Docker.

```sh
podman run --rm --network json-search-examples --read-only \
  --entrypoint python3.12 -v "$PWD/examples:/examples:ro" \
  -e CASSANDRA_CONTACT_POINTS -e CASSANDRA_LOCAL_DC -e REPLICATION_FACTOR \
  localhost/json-search-examples/tools /examples/load.py
```

If Podman needs the alternate iptables configuration, set `export CONTAINERS_CONF_OVERRIDE="$PWD/../cluster/iptables.conf"` first. Run `./examples cql` from the repository root for interactive CQL.

## Use a standalone node

Defaults are `127.0.0.1:9042`, `datacenter1` and one replica. Run `python3 test.py` for the full suite or `python3 examples/load.py` for just the data. The loader leaves existing replication settings alone. The programs use LOCAL_QUORUM for overlapping local reads and writes, and LOCAL_ONE for vector searches.

A stock server lacks the JSON index. The quickstart uses a simple key. For tenant shelves, an operator must set `-Dcassandra.index.json.named_partitions=true` on every node. The example cluster enables it. The default is off and gives “A JSON index needs a table without clustering columns”.

## Check or edit the guide

The suite passed on one development node and the three-node Podman cluster in `dc1` with replication factor 3. It checks CQL and filter results, errors, driver bindings, paging, consistency, changes, TTL, ranking, fusion and facets. Python overload tests simulate failures. It does not measure load or large-graph recall. Chromium checks 390 and 1280 pixels in both themes, keyboard navigation, local links, copying and overflow. Screenshots go under `shots/`.

Edit the numbered Markdown files and [examples](examples/README.md). Review changes to [expected output](examples/expected.json) against a real result. Run `python3 examples/render.py` to refresh the marked examples, then rebuild and test. Both commands reject stale blocks. The [CQL examples](examples/queries.cql) include intentional refusals. Run them individually.
