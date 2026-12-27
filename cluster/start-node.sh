#!/usr/bin/env bash
set -euo pipefail

cp -R "$CASSANDRA_HOME/conf" "$CASSANDRA_CONF"
cd "$CASSANDRA_CONF"
sed -e "s/^cluster_name:.*/cluster_name: json-search-examples/" \
    -e "s/^listen_address:.*/listen_address: $NODE_IP/" \
    -e "s/^rpc_address:.*/rpc_address: $NODE_IP/" \
    -e "s/^ *- seeds:.*/      - seeds: \"$SEED_IP:7000\"/" \
    -e "s/^endpoint_snitch:.*/endpoint_snitch: GossipingPropertyFileSnitch/" \
    cassandra_latest.yaml > cassandra.yaml
printf 'dc=dc1\nrack=%s\n' "$RACK" > cassandra-rackdc.properties
cd /var/lib/cassandra
mkdir -p logs
export MAX_HEAP_SIZE="${HEAP_MB}M" MAX_DIRECT_MEMORY_SIZE=768M
# Enable JSON search within tenant partitions on every node.
export JVM_EXTRA_OPTS="-Dcassandra.index.json.named_partitions=true -da:org.apache.lucene... \
    -Dcassandra.ring_delay_ms=5000 -Duser.home=/tmp -XX:ActiveProcessorCount=2 \
    -XX:ParallelGCThreads=2 -XX:ConcGCThreads=2"
# The foreground JVM drains the node in its SIGTERM shutdown hook.
exec "$CASSANDRA_HOME/bin/cassandra" -f
