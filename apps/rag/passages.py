"""Cut page bodies at headings, then at sentence or word boundaries."""
import posixpath
import re
import tarfile
from collections import Counter
from pathlib import Path

DOCS = "Apache Cassandra"
TAG = "cassandra-5.0.9"
ROOT = "doc/modules/cassandra/pages/"
SITE = "https://cassandra.apache.org/doc/5.0/cassandra/"
REPOSITORY = f"https://github.com/apache/cassandra/blob/{TAG}/{ROOT}"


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


def slug(heading):
    """The id that the documentation site gives a section."""
    return re.sub(r"[ .-]+", "-", re.sub(r"[^\w .-]", "", heading.lower())).strip("-")


def sections(content, kind, part=False):
    path, body = [], []
    anchor = explicit = fence = None
    slugs, first = Counter(), True
    for line in content.splitlines():
        if kind == "AsciiDoc":
            if line == "----":
                fence = not fence
                continue
            named = re.match(r"\[(?:\[|#)([\w-]+)", line)
            if named:
                explicit = named[1]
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
                yield path, anchor, text
            depth = len(heading[1])
            path = [(level, label) for level, label in path if level < depth]
            path.append((depth, heading[2].strip()[:180]))
            anchor = explicit or slug(heading[2])
            if depth == 1 and first and not part:
                anchor = None
            elif not explicit:
                slugs[anchor] += 1
                if slugs[anchor] > 1:
                    anchor += f"-{slugs[anchor]}"
            body, explicit, first = [], None, False
        else:
            body.append(line)
            if line.strip():
                explicit = None
    for text in chunks(body):
        yield path, anchor, text


def passages(content, collection, section, source, kind, version, page=None):
    part = Path(source).name.startswith(("_", "."))
    for number, (path, anchor, text) in enumerate(sections(content, kind, part)):
        title = path[0][1] if path and path[0][0] == 1 else Path(source).stem
        doc = dict(collection=collection, section=section, title=title, kind=kind,
                   path=[label for _, label in path], heading=path[-1][1] if path else title,
                   source=source, version=version, number=number, text=text)
        if page:
            doc["url"] = page + "#" + anchor if anchor else page
        yield doc


def links(files):
    """The web page of each file. A part of a page, such as _create.adoc, has none of its own."""
    urls = {source: SITE + source.removesuffix(".adoc") + ".html" for source in files}
    for source in files:
        if Path(source).name.startswith(("_", ".")):
            urls[source] = REPOSITORY + source
    for source, content in files.items():
        for name in re.findall(r"^include::([\w./-]+\.adoc)\[", content, re.M):
            urls[posixpath.normpath(posixpath.join(posixpath.dirname(source), name))] = urls[source]
    return urls


def documentation():
    with tarfile.open(f"{TAG}.tar.gz") as archive:
        files = {entry.name.removeprefix(ROOT): archive.extractfile(entry).read().decode()
                 for entry in archive if entry.name.endswith(".adoc")}
    urls = links(files)
    for source, content in files.items():
        section = source.split("/")[0].replace("-", " ").capitalize()
        content = content.replace("{cassandra}", "Cassandra").replace("{product}", "Cassandra")
        yield from passages(content, DOCS, section, source, "AsciiDoc", TAG, urls[source])


def workshop():
    yield from passages("""# Workshop
## Arrival
The workshop starts at 10 am on Saturday. Collect a visitor badge in the lobby.
## Room
The hands-on session takes place in the Copper Room on the second floor.""",
                        "Workshop", "Schedule", "welcome.md", "Markdown", "1")
    yield from passages("Bring a laptop with a terminal installed. The workshop provides power adapters.",
                        "Workshop", "Equipment", "packing.txt", "Text", "1")
