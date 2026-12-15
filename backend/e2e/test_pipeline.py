import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from e2e.conftest import COMPOSE, Api, compose, redis, sql, wait_until
from tests.pdfs import CORRUPTED_PDF, scanned_pdf, text_pdf


def unique_pdf(pages: int) -> bytes:
    """Different in every run, so an earlier upload is never found as a duplicate."""
    run = uuid4()
    return text_pdf(*(f"Sayfa {number} {run}" for number in range(1, pages + 1)))


@contextmanager
def results_cannot_be_saved() -> Iterator[None]:
    """Holds a lock that lets workers do everything except writing pages."""
    psql = subprocess.Popen(  # noqa: S603 - fixed command
        [*COMPOSE, "exec", "-T", "postgres", "psql", "-U", "docgauge", "-qAt"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert psql.stdin and psql.stdout
    try:
        psql.stdin.write("BEGIN; LOCK TABLE document_pages IN SHARE MODE; SELECT 'locked';\n")
        psql.stdin.flush()
        assert psql.stdout.readline().strip() == "locked"
        yield
    finally:
        psql.stdin.close()  # ends the session, which releases the lock
        psql.wait(timeout=30)


def test_upload_to_page_texts(api: Api) -> None:
    content = unique_pdf(3)

    document = api.upload(content)
    ready = api.wait_for_status(document["id"], "ready", seconds=60)

    assert ready["page_count"] == 3
    assert api.get(f"/jobs/{ready['latest_job']['id']}")["status"] == "succeeded"
    pages = api.pages(document["id"])
    assert [page["extracted_text"].split()[:2] for page in pages] == [
        ["Sayfa", "1"],
        ["Sayfa", "2"],
        ["Sayfa", "3"],
    ]
    assert api.request("GET", f"/documents/{document['id']}/file").content == content
    chunks = sql(
        "SELECT chunk_index, page_start, page_end, vector_dims(embedding)"  # noqa: S608 - own id
        " FROM document_chunks c JOIN chunk_embeddings_1024 e ON e.chunk_id = c.id"
        " JOIN document_indexes i ON i.id = c.document_index_id"
        f" WHERE i.document_id = '{document['id']}'"
    )
    assert chunks == "0|1|3|1024"


def test_scanned_turkish_page_is_read_with_ocr(api: Api) -> None:
    text = (
        "Şirketin yıllık geliri ğ, ü, ş, ı, ö, ç harfleriyle\nİstanbul şubesinde yüzde 12 büyüdü."
    )

    document = api.upload(scanned_pdf(text, stamp=uuid4().hex[:8]))
    api.wait_for_status(document["id"], "ready", seconds=60)

    (page,) = api.pages(document["id"])
    assert page["extraction_method"] == "ocr"
    words = page["extracted_text"].split()
    for word in ("Şirketin", "yıllık", "geliri", "İstanbul", "şubesinde", "büyüdü."):
        assert word in words, page["extracted_text"]


def test_corrupted_pdf_fails_and_can_be_started_again(api: Api) -> None:
    document = api.upload(CORRUPTED_PDF + uuid4().bytes)
    failed = api.wait_for_status(document["id"], "failed", seconds=60)
    assert failed["latest_job"]["error_code"] == "pdf_corrupted"

    again = api.request("POST", f"/documents/{document['id']}/process")

    assert again.status_code == 202
    assert again.json()["id"] != failed["latest_job"]["id"]
    api.wait_for_status(document["id"], "failed", seconds=60)


def test_killed_worker_loses_nothing(api: Api) -> None:
    with results_cannot_be_saved():
        document = api.upload(unique_pdf(100))
        wait_until(
            lambda: sql("SELECT 1 FROM pg_locks WHERE NOT granted") == "1",
            seconds=60,
            what="the worker to reach the point where it saves the pages",
        )
        compose("kill", "worker")  # SIGKILL: no chance to clean up
    assert api.get(f"/documents/{document['id']}")["status"] == "processing"
    assert api.pages(document["id"]) == []

    compose("start", "worker")
    # 10 s lease, then the next sweep (every 30 s).
    ready = api.wait_for_status(document["id"], "ready", seconds=120)

    assert ready["latest_job"]["attempts"] == 2
    assert [page["page_number"] for page in api.pages(document["id"])] == list(range(1, 101))


def test_upload_while_redis_is_down(api: Api) -> None:
    compose("stop", "redis")
    document = api.upload(unique_pdf(1))
    assert document["status"] == "uploaded"

    compose("start", "redis")

    api.wait_for_status(document["id"], "ready", seconds=120)


def test_repeated_messages_are_harmless(api: Api) -> None:
    compose("stop", "worker")
    document = api.upload(unique_pdf(2))
    send_again = (
        "from app.workers.dispatch import dispatch_job\n"
        f"for _ in range(5): dispatch_job('{document['latest_job']['id']}')"
    )
    compose("exec", "-T", "api", "python", "-c", send_again)
    assert int(redis("LLEN", "documents")) >= 6

    compose("start", "worker")

    ready = api.wait_for_status(document["id"], "ready", seconds=60)
    wait_until(
        # "unacked" also holds messages of workers that other tests killed, so look for ours.
        lambda: (
            redis("LLEN", "documents") == "0"
            and document["latest_job"]["id"] not in redis("HVALS", "unacked")
        ),
        seconds=60,
        what="every message to be handled",
    )
    after = api.get(f"/documents/{document['id']}")
    assert after == ready
    assert after["latest_job"]["attempts"] == 1
    assert [page["page_number"] for page in api.pages(document["id"])] == [1, 2]


def test_uploaded_document_can_be_searched(api: Api) -> None:
    """The stack runs a fake model that compares words, so this is about the way through it."""
    word = f"kelime{uuid4().hex[:12]}"
    document = api.upload(text_pdf("Bir konu", f"Aranan {word.upper()} burada"))
    api.wait_for_status(document["id"], "ready", seconds=60)

    for mode in ("dense", "sparse", "hybrid"):
        best = api.search(f"{word} nerede?", mode=mode)["hits"][0]["chunk"]
        assert best["document_id"] == document["id"], mode
        assert word.upper() in best["content"]
    reranked = api.search(f"{word} nerede?", rerank=True)["hits"][0]
    assert reranked["chunk"]["document_id"] == document["id"]
    assert reranked["rerank"] == {"rank": 1, "score": 0.5}  # one of the two words
