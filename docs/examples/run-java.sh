#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null; then
  echo 'Install Python on Debian 12 with sudo apt-get install -y python3 python3-venv' >&2
  exit 1
fi
python3 prereqs.py java
mkdir -p target
if [ -z "${DRIVER_CLASSPATH:-}" ]; then
  mvn -q org.apache.maven.plugins:maven-dependency-plugin:3.7.0:build-classpath \
    -Dmdep.outputFile=target/classpath.txt >&2
  DRIVER_CLASSPATH=$(cat target/classpath.txt)
fi
javac -cp "$DRIVER_CLASSPATH" -d target Books.java ReadRetry.java
java -cp "target:$DRIVER_CLASSPATH" Books "$@"
