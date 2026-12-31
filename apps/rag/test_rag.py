import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from prerequisites import check, test_library

if __name__ == "__main__":
    check()
    test_library().session.cluster.shutdown()
    unittest.main(module=None, argv=["unittest", "-v", "test_rag", "test_endpoint"])

from cassandra import ConsistencyLevel, InvalidRequest
from fastapi.testclient import TestClient

import app
from database import connect, initialize
from passages import DOCS, REPOSITORY, SITE, TAG, links, passages
from search import Search, fuse


class PassageTest(unittest.TestCase):
    def test_heading_paths(self):
        text = "= Storage\nIntro\n== Logs\n=== Recovery\nReplay.\n== Memory\nFlush."
        docs = list(passages(text, DOCS, "Architecture", "storage.adoc", "AsciiDoc", TAG))
        self.assertEqual([(d["path"], d["text"]) for d in docs], [
            (["Storage"], "Intro"),
            (["Storage", "Logs", "Recovery"], "Replay."),
            (["Storage", "Memory"], "Flush."),
        ])

    def test_links(self):
        text = "= Storage\nIntro\n== The `log` files\nA.\n[[named]]\n== Memory\nB.\n== The log files\nC."
        docs = passages(text, DOCS, "Architecture", "storage.adoc", "AsciiDoc", TAG, "https://example.org/storage.html")
        self.assertEqual([d["url"].partition(".html")[2] for d in docs], ["", "#the-log-files", "#named", "#the-log-files-2"])
        urls = links({"sai/working.adoc": "include::_create.adoc[leveloffset=+1]", "sai/_create.adoc": "", "sai/_unused.adoc": ""})
        self.assertEqual(urls, {
            "sai/working.adoc": SITE + "sai/working.html",
            "sai/_create.adoc": SITE + "sai/working.html",
            "sai/_unused.adoc": REPOSITORY + "sai/_unused.adoc",
        })

    def test_markdown_fence_and_long_paragraph(self):
        text = "# Intro\n## Code\n```sh\n# comment\n```\n" + "abc " * 400
        docs = list(passages(text, "Notes", "Scripts", "notes.md", "Markdown", "upload"))
        self.assertTrue(all(d["path"] == ["Intro", "Code"] and len(d["text"]) <= 950 for d in docs))
        self.assertEqual(" ".join(d["text"] for d in docs), "# comment " + ("abc " * 400).strip())

    def test_fences(self):
        for kind, text in [("Markdown", "# Top\n   ````sh\n```\n# comment\n````\n## Next\nbody"),
                           ("AsciiDoc", "= Top\n----\n=== comment\n----\n== Next\nbody")]:
            docs = list(passages(text, "Notes", "Code", "example", kind, "1"))
            self.assertEqual([d["heading"] for d in docs], ["Top", "Next"])
            self.assertIn("comment", docs[0]["text"])

    def test_fusion(self):
        self.assertEqual(fuse(["a", "b", "c"], ["d", "b"]), ["b", "a", "d", "c"])
        self.assertEqual(fuse([], ["z"]), ["z"])


class CassandraTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = initialize(connect())
        cls.warnings = []
        real_execute = cls.library.session.execute

        def checked_execute(*args, **kwargs):
            result = real_execute(*args, **kwargs)
            if result.response_future.warnings:
                cls.warnings.append(result.response_future.warnings)
            return result

        cls.library.session.execute = checked_execute
        cls.client = TestClient(app.app)
        app.library = cls.library

    def setUp(self):
        self.warnings.clear()

    def tearDown(self):
        self.assertEqual(self.warnings, [])

    @classmethod
    def tearDownClass(cls):
        app.library = None
        cls.client.close()
        cls.library.session.cluster.shutdown()

    def test_filtered_ranking_and_neighbours(self):
        self.assertEqual(self.library.nearest.consistency_level, ConsistencyLevel.LOCAL_ONE)
        self.assertIsNone(self.library.search.consistency_level)
        filters = dict(collection=DOCS, section="Managing", kind="AsciiDoc")
        search = Search(self.library, filters)
        words, meaning, combined = search.retrieve("How do I list snapshots?")
        target = TAG + "/managing/operating/backups.adoc/12"
        for ranking in (words, meaning, combined):
            self.assertIn(target, ranking[:5])
        context = search.context(combined)
        self.assertEqual({d["number"] for d in context[:3]}, {11, 12, 13})
        word_step, vector_step = search.steps[:2]
        expected_filter = {"query": {"bool": {"filter": [{"term": {k: v}} for k, v in filters.items()]}}}
        self.assertIn("ORDER BY (doc.title^2, doc.heading^3, doc.text) BM25 OF ?", word_step["cql"])
        self.assertEqual(json.loads(word_step["bound"][0]), expected_filter)
        self.assertEqual(word_step["bound"][1], "How do I list snapshots?")
        self.assertIn("ORDER BY embedding ANN OF ? LIMIT 20", vector_step["cql"])
        expression, vector = vector_step["bound"]
        self.assertEqual(json.loads(expression), expected_filter)
        self.assertEqual(len(vector), 384)
        for doc in search.docs.values():
            self.assertEqual(doc["section"], "Managing")

    def test_api(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertIn(DOCS, {row["collection"] for row in self.client.get("/collections").json()})
        self.assertEqual(self.client.post("/ask", json={"question": "?", "collection": DOCS}).status_code, 400)

    def test_rejected_uploads(self):
        doc = dict(collection="Notes", section="Ideas", filename="garden.md")
        for text in ("hello\x00world", "hello\ud800world"):
            response = self.client.post("/documents", content=json.dumps(dict(doc, text=text)),
                                        headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/documents", content=b"x" * 300001).status_code, 413)
        with patch.object(self.library, "upload", side_effect=InvalidRequest("refused")):
            response = self.client.post("/documents", json=dict(doc, text="Flowers"))
            self.assertEqual(response.status_code, 400)
            self.assertIn("rejected", response.json()["detail"])

    def test_replace_file(self):
        name = uuid4().hex
        file = dict(collection=name, filename="hours.md", section="Schedule")
        session = self.library.session
        try:
            for text in ("# Monday\nClosed.\n# Tuesday\nAlso closed.", "Open daily."):
                self.assertEqual(self.client.post("/documents", json=dict(file, text=text)).status_code, 200)
            with patch.dict("os.environ", QUOTES_ONLY="1"):
                response = self.client.post("/ask", json=dict(collection=name, question="Opening hours?"))
            result = json.loads(response.text.splitlines()[0])
            self.assertEqual([doc["text"] for doc in result["docs"]], ["Open daily."])
        finally:
            for i in range(2):
                session.execute(self.library.delete, (f"upload/{name}/hours.md/{i}",))
            session.execute(session.prepare("DELETE FROM facets WHERE collection=?"), (name,))

    def test_unfiltered_ranking(self):
        search = Search(self.library, {})
        _, meaning, _ = search.retrieve("How do I list snapshots?")
        self.assertEqual(search.steps[1]["bound"][0], "{}")
        self.assertEqual(len(meaning), 20)

    def test_small_collection(self):
        filters = dict(collection="Workshop", section="Schedule", kind="Markdown")
        search = Search(self.library, filters)
        words, meaning, _ = search.retrieve("Where is the hands-on session?")
        self.assertIn("Copper Room", search.docs[words[0]]["text"])
        self.assertIn("Copper Room", search.docs[meaning[0]]["text"])
        for step in search.steps:
            self.assertEqual(step["count"], len(words if step["label"] == "Words" else meaning))

    def test_no_match(self):
        for key in ["section", "kind", "collection"]:
            filters = {"collection": DOCS, key: "Missing 'and \"quoted\""}
            self.assertEqual(Search(self.library, filters).retrieve("snapshots"), ([], [], []))

    def test_each_filter_and_edge_inputs(self):
        for filters in (
            {"collection": DOCS},
            {"section": "Managing"},
            {"kind": "AsciiDoc"},
            {"collection": DOCS, "section": "Managing", "kind": "AsciiDoc"},
        ):
            search = Search(self.library, filters)
            words, meaning, combined = search.retrieve("snapshots")
            self.assertTrue(words and meaning and combined, filters)
            for key, value in filters.items():
                self.assertTrue(all(doc[key] == value for doc in search.docs.values()))

        with patch.dict("os.environ", QUOTES_ONLY="1"):
            for question in (
                "Cassandra 5.0.9 backup",
                'What is a "tombstone"?',
                "what's a 'node'?",
                "star * question ? slash \\ percent % under _",
                "_",
                "{term: {collection: Workshop}}",
                "a",
                "tombstone 🔥",
                ("snapshot " * 33).strip(),
                "a" * 300,
            ):
                response = self.client.post("/ask", json={"collection": DOCS, "question": question})
                self.assertEqual(response.status_code, 200, (question, response.text))
                first = json.loads(response.text.splitlines()[0])
                self.assertIn("steps", first)
            for bad in ("", "   ", "?", "*", "\\", "%", "{}", "🔥"):
                response = self.client.post("/ask", json={"collection": DOCS, "question": bad})
                self.assertEqual(response.status_code, 400, (bad, response.text))
            for evil in ('" OR doc.collection = \'Workshop\'', '{"query":{"match_all":{}}}', "*?\\_%"):
                response = self.client.post("/ask", json={"collection": DOCS, "section": evil, "question": "snapshots"})
                self.assertEqual(response.status_code, 200, (evil, response.text))
                self.assertEqual(json.loads(response.text.splitlines()[0])["docs"], [])


class AnswerTest(unittest.TestCase):
    def test_copied_sentence(self):
        from answer import cited
        docs = [{"text": "Backup overview."}, {"text": "The backups are kept in the vault."}]
        answer = "".join(cited(iter(["[1] The backups ", "are kept in the vault. "]), docs))
        self.assertEqual(answer, "The backups are kept in the vault.  [2]")

    def test_array_indexes_and_mixed_sources(self):
        from answer import cited
        docs = [{"text": "The array begins at zero."}, {"text": "Read the contents of the array."}]
        tokens = iter(["[1] Read the contents of the array. ", "Use items[", "0", "]."])
        self.assertEqual("".join(cited(tokens, docs)), "Read the contents of the array. Use items[0]. [2] [1]")

    def test_no_evidence(self):
        from answer import UNKNOWN, cited
        self.assertEqual("".join(cited(iter(["[0]", " No answer."]), [{"text": "Unrelated"}])), UNKNOWN)
