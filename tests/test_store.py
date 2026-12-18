import sqlite3

from dr.store import Store


def test_project_pages_accepts_status_generator(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        store.upsert_page(
            "project", "https://example.com", "https://example.com",
            "example.com", 2,
        )

        pages = store.project_pages("project", (state for state in ["new"]))

        assert len(pages) == 1
        assert pages[0]["status"] == "new"
    finally:
        store.close()


def test_run_events_are_persisted_and_paged(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        event_id = store.add_event(
            run_id, "phase_finished", "plan complete", phase="p1",
            duration_ms=420, attributes={"model": "local"},
        )

        events = store.events(run_id)

        assert events[0]["id"] == event_id
        assert events[0]["duration_ms"] == 420
        assert events[0]["attributes"] == {"model": "local"}
        assert store.events(run_id, after=event_id) == []
    finally:
        store.close()


def test_run_page_rank_keeps_best_observed_rank(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        page_id, _ = store.upsert_page(
            "project", "https://example.com", "https://example.com", "example.com", 2
        )

        store.link_run_page(run_id, page_id, "candidate", rank=4)
        store.link_run_page(run_id, page_id, "candidate", rank=2)

        assert store.run_pages(run_id)["candidate"][0]["rank"] == 2
    finally:
        store.close()


def test_run_page_state_survives_known_relink_and_records_fetch_pass(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    try:
        run_id = store.new_run("project", "question", {})
        page_id, _ = store.upsert_page(
            "project", "https://example.com/a", "https://example.com/a", "example.com", 2
        )

        store.link_run_page(run_id, page_id, "candidate", rank=4, pass_no=1)
        store.link_run_page(run_id, page_id, "fetched", pass_no=2)
        store.link_run_page(run_id, page_id, "known", rank=1, pass_no=3)

        fetched = store.run_pages(run_id)["fetched"]
        assert len(fetched) == 1
        assert fetched[0]["id"] == page_id
        assert fetched[0]["pass_no"] == 2
        assert fetched[0]["rank"] == 1
        assert store.pages_ingested(run_id) == 1
    finally:
        store.close()


def test_legacy_chunk_claim_progress_is_backfilled(tmp_path):
    db_path = tmp_path / "legacy.sqlite"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE pages (
                id INTEGER PRIMARY KEY, project TEXT, url TEXT, canon_url TEXT,
                domain TEXT, title TEXT, published_date TEXT, lang TEXT, tier INTEGER,
                sha TEXT, status TEXT, reason TEXT, chars INTEGER, simhash TEXT,
                fetched_at TEXT, first_seen_at TEXT
            );
            CREATE TABLE chunks (
                id INTEGER PRIMARY KEY, project TEXT, page_id INTEGER, idx INTEGER,
                text TEXT, sha TEXT, tokens INTEGER, created_at TEXT,
                UNIQUE(page_id, idx)
            );
            CREATE TABLE claims (
                id INTEGER PRIMARY KEY, source_chunk INTEGER
            );
            CREATE TABLE run_events (
                id INTEGER PRIMARY KEY, run_id TEXT, kind TEXT, phase TEXT, message TEXT
            );
            INSERT INTO pages (id, project, url, canon_url, status) VALUES
                (1, 'project', 'https://example.com/claimed', 'https://example.com/claimed', 'fetched'),
                (2, 'project', 'https://example.com/empty', 'https://example.com/empty', 'fetched'),
                (3, 'project', 'https://example.com/pending', 'https://example.com/pending', 'fetched');
            INSERT INTO chunks (id, project, page_id, idx, text) VALUES
                (11, 'project', 1, 0, 'claimed'),
                (12, 'project', 2, 0, 'empty but processed'),
                (13, 'project', 3, 0, 'not processed');
            INSERT INTO claims (source_chunk) VALUES (11);
            INSERT INTO run_events (run_id, kind, phase, message)
                VALUES ('run', 'log', 'p4', '+0 claims <- https://example.com/empty');
            """
        )
        conn.commit()
    finally:
        conn.close()

    store = Store(db_path)
    try:
        states = {
            row["id"]: row["claim_status"]
            for row in store.conn.execute("SELECT id, claim_status FROM chunks")
        }

        assert states == {11: "complete", 12: "complete", 13: "pending"}
    finally:
        store.close()
