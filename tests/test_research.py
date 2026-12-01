from threading import Event, Thread

from app import store as db
from app.research import TAVILY, SearchLedger, SearchReply, usage_totals
from app.types import Source


def source(name):
    return Source(title=name, url=f"https://example.edu/{name}", excerpt=f"Evidence for {name}",
                  retrieved_at=db.timestamp())


def test_shared_cache_and_cap_survive_reopen(tmp_path):
    first = db.Store(tmp_path)
    project = first.create_project("Research statement", "Example", {})
    ledger = SearchLedger(first, project, TAVILY, 1)
    calls = []

    def lookup(query):
        calls.append(query)
        return SearchReply(sources=[source("admissions")], credits=1)

    assert ledger.search("Example University admissions", "A", lookup)[1]
    reopened = db.Store(tmp_path)
    ledger = SearchLedger(reopened, project, TAVILY, 1)
    summary, sources = ledger.search("example  UNIVERSITY admissions", "A", None)
    assert "Cache hit" in summary and sources[0].title == "admissions"
    assert "limit reached" in ledger.search("Example University grants", "A", lookup)[0]
    assert calls == ["Example University admissions"]
    totals = usage_totals(reopened, project)
    assert (totals["live"], totals["cached"], totals["credits"]) == (1, 1, 1)


def test_one_outbound_search_for_concurrent_requests(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Research statement", "Example", {})
    ledger = SearchLedger(store, project, TAVILY, 1)
    entered, release = Event(), Event()
    finished = []

    def lookup(_):
        entered.set()
        if not release.wait(5):
            raise RuntimeError("Search was not released.")
        return SearchReply(sources=[source("admissions")], credits=1)

    worker = Thread(target=lambda: finished.append(ledger.search("Same query", "A", lookup)), daemon=True)
    worker.start()
    try:
        assert entered.wait(5)
        assert "in progress" in ledger.search("Same query", "A", lookup)[0]
        assert "limit reached" in ledger.search("Other query", "A", lookup)[0]
    finally:
        release.set()
        worker.join(5)
    assert finished[0][1]
    assert usage_totals(store, project)["live"] == 1

