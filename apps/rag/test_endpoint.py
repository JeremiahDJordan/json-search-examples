"""Exercise Chat Completions over loopback without a model or an API key."""
import json
import os
import socket
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch

import answer

DOCS = [{"heading": str(i), "text": "The gates open at nine. " + "é" * 800} for i in range(5)]
TEXT = "[1] The gates open at nine. Visitors can come in through the main entrance."


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.request_body = body
        self.server.request_host = self.headers["Host"]
        prompt = json.loads(body["messages"][1]["content"])
        question = prompt["question"]
        if self.path != "/v1/chat/completions" or self.headers.get("Authorization"):
            self.send_error(400)
            return
        if question == "Refuse":
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":{"type":"server_error","message":"The model safety guardrails were triggered."}}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def chunk(delta, finish=None):
            event = {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())

        chunk({"role": "assistant"}, "")
        chunk({"content": TEXT[:52]})
        if question == "Error":
            self.wfile.write(b'data: {"error":{"message":"generation failed"}}\n\n')
        elif question == "Disconnect":
            return
        elif question == "Filter":
            chunk({"refusal": "Cannot answer"}, "content_filter")
        else:
            chunk({"content": TEXT[52:]})
            chunk({}, "length" if question == "Long" else "stop")
        self.wfile.write(b"data: [DONE]\n\n")


class EndpointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Endpoint)
        Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def ask(self, question, model="system", host="127.0.0.1"):
        base = f"http://{host}:{self.server.server_port}/v1"
        with patch.multiple(answer, BASE=base, MODEL=model), patch.dict(os.environ, OPENAI_API_KEY="", QUOTES_ONLY="0"):
            os.environ.pop("PROMPT_BYTES", None)
            return list(answer.answer(question, DOCS))

    def test_system_model(self):
        events = self.ask("When do the gates open?")
        body = self.server.request_body
        self.assertEqual(body["model"], "system")
        self.assertTrue(body["stream"])
        self.assertEqual(body["max_completion_tokens"], 130)
        self.assertNotIn("max_tokens", body)
        self.assertLessEqual(sum(len(m["content"].encode()) for m in body["messages"]), 3300)
        self.assertEqual(list(json.loads(body["messages"][1]["content"])["passages"]), ["[1]"])
        self.assertEqual(events[0], {"sent": 1})
        self.assertEqual("".join(e["piece"] for e in events[1:]), TEXT[4:] + " [1]")

    def test_other_model(self):
        events = self.ask("Long", model="other")
        self.assertEqual(events[0]["sent"], len(DOCS))
        self.assertTrue(events[-1]["piece"].endswith("[1]"))
        self.assertEqual(self.server.request_body["max_tokens"], 130)

    def test_container_hosts(self):
        port = self.server.server_port
        loopback = socket.getaddrinfo("127.0.0.1", port, type=socket.SOCK_STREAM)
        with patch("socket.getaddrinfo", return_value=loopback), patch.dict(os.environ, NO_PROXY="*"):
            for host in ("host.docker.internal", "host.containers.internal"):
                self.ask("When?", host=host)
                self.assertEqual(self.server.request_host, f"localhost:{port}")

    def test_failed_stream_replaces_partial_answer(self):
        for question in ("Error", "Disconnect", "Filter"):
            with self.subTest(question=question):
                events = self.ask(question)
                self.assertTrue(any("piece" in event for event in events))
                self.assertEqual(events[-1]["replace"], "".join(answer.quotes(DOCS)))

    def test_refusal(self):
        events = self.ask("Refuse")
        self.assertEqual(events[-1]["replace"], "".join(answer.quotes(DOCS)))
