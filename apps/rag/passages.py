"""Cut page bodies at headings, then at sentence or word boundaries."""
import re
import tarfile
from pathlib import Path

DOCS = "Apache Cassandra"
TAG = "cassandra-5.0.9"
ROOT = "doc/modules/cassandra/pages/"


def chunks(body, limit=950):
    text = " ".join(" ".join(body).split())
    while len(text) > limit:
        stop = text.rfind(". ", limit // 2, limit) + 1
        if not stop:
            stop = text.rfind(" ", 0, limit)
        if stop < 1:
            stop = limit
        yield text[:stop]
        text = text[stop:].lstrip()
    if text:
        yield text


def sections(content, kind):
    path, body = [], []
    fence = None
    for line in content.splitlines():
        if kind == "AsciiDoc":
            if line == "----":
                fence = not fence
                continue
            if line.startswith(("//", "include::", "image::", "[[", "[source", "[#", "|===", "ifdef", "endif")):
                continue
            if re.fullmatch(r":\S+:.*|[=+*.]{4,}|\[.*\]", line):
                continue
            line = re.sub(r"(?:xref:|https?://|link:)\S+?\[([^]]*)\]", r"\1", line)
            line = re.sub(r"(\*{1,2}|`)([^*`]+)\1", r"\2", line)
            heading = not fence and re.match(r"^(={1,6})\s+(.+)", line)
        elif kind == "Markdown":
            marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if marker and not fence:
                fence = marker[1]
                continue
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
                continue
            heading = not fence and re.match(r"^(#{1,6})\s+(.+)", line)
        else:
            heading = None
        if heading:
            for text in chunks(body):
                yield path, text
            depth = len(heading[1])
            path = [(level, label) for level, label in path if level < depth]
            path.append((depth, heading[2].strip()[:180]))
            body = []
        else:
            body.append(line)
    for text in chunks(body):
        yield path, text


def passages(content, collection, section, source, kind, version):
    for number, (path, text) in enumerate(sections(content, kind)):
        title = path[0][1] if path and path[0][0] == 1 else Path(source).stem
        yield dict(collection=collection, section=section, title=title, kind=kind,
                   path=[label for _, label in path], heading=path[-1][1] if path else title,
                   source=source, version=version, number=number, text=text)


def documentation():
    with tarfile.open(f"{TAG}.tar.gz") as archive:
        for entry in archive:
            if entry.name.endswith(".adoc"):
                source = entry.name.removeprefix(ROOT)
                section = source.split("/")[0].replace("-", " ").capitalize()
                content = archive.extractfile(entry).read().decode().replace("{cassandra}", "Cassandra")
                content = content.replace("{product}", "Cassandra")
                yield from passages(content, DOCS, section, source, "AsciiDoc", TAG)


def workshop():
    yield from passages("""# Workshop
## Arrival
The workshop starts at 10 am on Saturday. Collect a visitor badge in the lobby.
## Room
The hands-on session takes place in the Copper Room on the second floor.""",
                        "Workshop", "Schedule", "welcome.md", "Markdown", "1")
    yield from passages("Bring a laptop with a terminal installed. The workshop provides power adapters.",
                        "Workshop", "Equipment", "packing.txt", "Text", "1")
