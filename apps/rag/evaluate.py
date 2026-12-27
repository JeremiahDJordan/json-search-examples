"""Report hit@5 for each retrieval method, before adding neighbours."""
from prerequisites import check, test_library

if __name__ == "__main__":
    check()

from passages import DOCS, TAG
from search import Search

CASES = [
    ("What is read repair?", "managing/operating/read_repair.adoc/0"),
    ("How do I list snapshots?", "managing/operating/backups.adoc/12"),
    ("Why does Cassandra use tombstones?", "managing/operating/compaction/tombstones.adoc/1"),
    ("How do I enable incremental backups?", "managing/operating/backups.adoc/16"),
    ("What is hinted handoff?", "managing/operating/hints.adoc/2"),
    ("What is the difference between full and incremental repairs?", "managing/operating/repair.adoc/1"),
    ("Where are Bloom filters stored?", "managing/operating/bloom_filters.adoc/1"),
    ("Which compaction strategy suits time series data?", "managing/operating/compaction/twcs.adoc/0"),
    ("How do I enable CDC on a table?", "managing/operating/cdc.adoc/2"),
    ("What triggers a memtable flush?", "architecture/storage-engine.adoc/7"),
    ("How does Cassandra use gossip?", "architecture/dynamo.adoc/27"),
    ("What is an SSTable?", "architecture/storage-engine.adoc/9"),
    ("What does LOCAL_QUORUM mean?", "architecture/dynamo.adoc/22"),
    ("How do I export a table to CSV in cqlsh?", "managing/tools/cqlsh.adoc/28"),
    ("What is the commit log for?", "architecture/storage-engine.adoc/2"),
]


if __name__ == "__main__":
    library = test_library()
    totals = [0, 0, 0]
    print("Words Meaning Both   Rank of expected passage (– if outside top five)")
    for question, target in CASES:
        query = Search(library, {"collection": DOCS})
        ranks = []
        for i, results in enumerate(query.retrieve(question)):
            key = f"{TAG}/{target}"
            hit = key in results[:5]
            ranks.append(str(results.index(key) + 1) if hit else "–")
            totals[i] += hit
        print("%5s %7s %4s  " % tuple(ranks), question)
    print("%5d %7d %4d  " % tuple(totals), "hits out of", len(CASES))
    if totals[2] != len(CASES):
        raise SystemExit("Some expected passages were outside the fused top five.")
