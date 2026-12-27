import json
import os
import re
import threading
import time
from contextlib import asynccontextmanager

from prerequisites import START, check

if __name__ == "__main__":
    check()

import uvicorn
from cassandra import DriverException, InvalidRequest, RequestValidationException
from cassandra.cluster import NoHostAvailable
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from answer import BASE, LOCAL, answer
from database import connect, encoder, initialize
from passages import DOCS, passages
from search import Search

library = None
status = "Waiting for Cassandra"


def startup():
    global library, status
    reported = None
    while True:
        session = None
        try:
            session = connect()
            status = "Preparing the document index"
            encoder()
            library = initialize(session)
            print("Ready", flush=True)
            return
        except Exception as error:
            if session:
                session.cluster.shutdown()
            if isinstance(error, NoHostAvailable):
                status = START
            elif isinstance(error, RequestValidationException):
                status = "Cassandra rejected setup. Use the JSON index preview build and a fresh keyspace. Run ./examples up cluster."
            else:
                status = f"Could not load the index ({type(error).__name__}). Check ./examples logs node1."
            if status != reported:
                print(status, flush=True)
                reported = status
            time.sleep(4)


@asynccontextmanager
async def lifespan(app):
    threading.Thread(target=startup, daemon=True).start()
    yield
    if library:
        library.session.cluster.shutdown()


app = FastAPI(lifespan=lifespan, openapi_url=None, max_body_size=300_000)


@app.exception_handler(RequestValidationError)
async def invalid_body(request, error):
    return JSONResponse({"detail": "Check the input length, file name and UTF-8 text."}, 400)


@app.exception_handler(DriverException)
@app.exception_handler(NoHostAvailable)
async def unavailable(request, error):
    print("Cassandra request failed", type(error).__name__, flush=True)
    return JSONResponse({"detail": "Cassandra is unreachable. Try again shortly."}, 503)


def ready():
    if library is None:
        raise HTTPException(503, status)
    return library


@app.get("/health")
def health():
    if not ready().imported():
        raise HTTPException(503, "Waiting for the document import")
    return {"status": "ready"}


@app.get("/collections")
def collections():
    return ready().facets()


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("*")
    @classmethod
    def valid_text(cls, value):
        if "\x00" in value:
            raise ValueError("NUL in text")
        return value


class Document(Input):
    collection: str = Field(min_length=1, max_length=60)
    section: str = Field(min_length=1, max_length=60)
    filename: str = Field(pattern=r"^[^/\\\r\n]{1,100}\.(md|txt)$")
    text: str = Field(min_length=1, max_length=60000)


@app.post("/documents")
def upload(doc: Document):
    if doc.collection.casefold() == DOCS.casefold():
        raise HTTPException(400, "Choose a name for your own collection.")
    kind = "Markdown" if doc.filename.endswith(".md") else "Text"
    docs = list(passages(doc.text, doc.collection, doc.section, doc.filename, kind, "upload"))
    if not 1 <= len(docs) <= 150:
        raise HTTPException(400, "Use between 1 and 150 passages with body text.")
    try:
        ready().upload(docs)
    except InvalidRequest:
        raise HTTPException(400, "Cassandra rejected the document.")
    return {"count": len(docs), "collection": doc.collection}


# Not highlighted in the passages. The index drops common words by itself.
COMMON = set("a an and are as at be by can do does for from how i in is it my of on or the to what when where which with".split())


class Question(Input):
    question: str = Field(min_length=1, max_length=300)
    collection: str = Field(min_length=1, max_length=60)
    section: str = Field("", max_length=60)
    kind: str = Field("", max_length=60)


@app.post("/ask")
def ask(request: Question):
    filters = request.model_dump(exclude={"question"}, exclude_defaults=True)
    search = Search(ready(), filters)
    words = re.findall(r"\w+", request.question.lower())
    if not words:
        raise HTTPException(400, "Include a topic in your question.")
    try:
        _, _, ranking = search.retrieve(request.question)
        docs = search.context(ranking)
    except InvalidRequest:
        raise HTTPException(400, "Cassandra refused the search. Try a shorter question.")

    def stream():
        yield json.dumps(dict(steps=search.steps, docs=docs, words=[w for w in words if w not in COMMON])) + "\n"
        if docs:
            for event in answer(request.question, docs):
                yield json.dumps(event) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


app.mount("/", StaticFiles(directory="web", html=True))

if __name__ == "__main__":
    if not BASE and not LOCAL.is_dir() and os.getenv("QUOTES_ONLY") != "1":
        print("Qwen is missing. Using quotes. Run python fetch_models.py to enable local answers.", flush=True)
    uvicorn.config.LOGGING_CONFIG["handlers"]["default"]["stream"] = "ext://sys.stdout"
    uvicorn.run(app, host=os.getenv("LISTEN_ADDRESS", "127.0.0.1"), port=int(os.getenv("PORT", 31431)),
                timeout_graceful_shutdown=4, access_log=False)
