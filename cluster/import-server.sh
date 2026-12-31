#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=cluster/checks.bash
source "${0%/*}/checks.bash"
check_tools import git mkdir mktemp cp rm mv
if [[ $# != 1 || ! -d $1 ]]; then
    echo "Usage: $0 <built-server-directory>" >&2
    exit 1
fi
src=$(cd "$1" && pwd -P)
cd "${0%/*}/.."
cluster/check-dist.sh
for file in bin/cassandra bin/cassandra.in.sh bin/nodetool bin/cqlsh.py conf/cassandra_latest.yaml lib pylib/cqlshlib; do
    [[ -e $src/$file ]] || { echo "Missing $file in the server build" >&2; exit 1; }
done
jars=("$src"/build/*.jar)
[[ -f ${jars[0]} ]] || { echo 'Missing build/*.jar in the server build' >&2; exit 1; }
mkdir -p dist
stage=$(mktemp -d dist/import.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
mkdir "$stage/build"
cp -R "$src"/{bin,conf,lib} "$stage/"
mkdir "$stage/pylib"
cp -R "$src/pylib/cqlshlib" "$stage/pylib/"
cp "${jars[@]}" "$stage/build/"
cluster/check-dist.sh
rm -rf dist/server
mv "$stage" dist/server
echo 'Imported the server into dist/server'
