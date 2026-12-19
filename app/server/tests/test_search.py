import importlib.util
import sqlite3
import sys
from pathlib import Path

from fastapi.testclient import TestClient

import config
import main
import search
from tests.test_pack_config import VALID, make_pack

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_scripts_search():
    """Import scripts/search.py as a standalone module (it mirrors
    app/server/search.py and resolves its pack at import time)."""
    sys_path_backup = list(sys.path)
    try:
        spec = importlib.util.spec_from_file_location(
            "scripts_search", REPO_ROOT / "scripts" / "search.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path[:] = sys_path_backup


def test_build_match_phrase_and_or():
    assert search.build_match("ops tempo", "phrase") == '"ops tempo"'
    assert search.build_match("ops tempo", "or") == '"ops" OR "tempo"'
    assert search.build_match('x AND y', "raw") == "x AND y"


def test_build_match_or_mode_quotes_capital_operator_words():
    """AND, OR and NOT are FTS5 operators; in "or" mode every token must be
    quoted so a query word like NOT or AND cannot break the MATCH
    expression (CLAUD-1176)."""
    assert search.build_match("PREPARATION AND IDENTIFICATION", "or") == \
        '"PREPARATION" OR "AND" OR "IDENTIFICATION"'
    assert search.build_match("BRIEFINGS OR CADENCE", "or") == \
        '"BRIEFINGS" OR "OR" OR "CADENCE"'
    assert search.build_match("ASSETS NOT STATUS", "or") == \
        '"ASSETS" OR "NOT" OR "STATUS"'


def test_scripts_search_build_match_mirrors_server_or_mode(tmp_path, monkeypatch):
    make_pack(tmp_path, monkeypatch, VALID)
    scripts_search = _load_scripts_search()
    assert scripts_search.build_match("GRID OR MAPS", "or") == \
        '"GRID" OR "OR" OR "MAPS"'
    assert scripts_search.build_match("ops tempo", "phrase") == '"ops tempo"'
    assert scripts_search.build_match("ops tempo", "or") == '"ops" OR "tempo"'
    assert scripts_search.build_match("x OR y", "raw") == "x OR y"


def test_search_pages_returns_citation_fields(fixture_db):
    hits = search.search_pages("ops tempo", None, "phrase", 10, db_path=fixture_db)
    assert len(hits) == 1
    hit = hits[0]
    assert hit["slug"] == "book2"
    assert hit["printed_page"] == 76
    assert "[[" in hit["snippet"]


def test_search_book_filter(fixture_db):
    hits = search.search_pages("the", "book1", "or", 10, db_path=fixture_db)
    assert all(h["slug"] == "book1" for h in hits)


def test_search_endpoint(fixture_db, monkeypatch):
    monkeypatch.setattr(config, "db_path", lambda: fixture_db)
    client = TestClient(main.app)
    body = client.get("/api/search", params={"q": "DEMO-CYCLE"}).json()
    assert body["results"][0]["label"] == "Book 1"


def test_search_endpoint_or_mode_with_capital_operators(fixture_db, monkeypatch):
    """A query whose words include AND, OR or NOT in capitals must not break
    the FTS5 MATCH expression in "or" mode (CLAUD-1176). Each of the three
    operators gets its own query, and each must still find its page."""
    monkeypatch.setattr(config, "db_path", lambda: fixture_db)
    client = TestClient(main.app)
    expectations = [
        ("preparation AND identification", 70),
        ("briefings OR cadence", 76),
        ("assets NOT status", 90),
    ]
    for query, expected_page in expectations:
        resp = client.get("/api/search",
                          params={"q": query, "mode": "or"})
        assert resp.status_code == 200, query
        pages = [r["printed_page"] for r in resp.json()["results"]]
        assert expected_page in pages, f"{query}: pages {pages}"


def test_search_endpoint_503_without_db(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "none.db")
    client = TestClient(main.app)
    assert client.get("/api/search", params={"q": "x"}).status_code == 503


def test_search_endpoint_clamps_negative_limit(fixture_db, monkeypatch):
    monkeypatch.setattr(config, "db_path", lambda: fixture_db)
    client = TestClient(main.app)
    body = client.get("/api/search", params={"q": "the", "mode": "or", "limit": -1}).json()
    assert 1 <= len(body["results"]) <= 50


def test_list_books_returns_slug_label_and_max_page(fixture_db):
    items = search.list_books(db_path=fixture_db, slug_order=["book1", "book2"])
    assert items == [
        {"slug": "book1", "label": "Book 1", "pages": 90},
        {"slug": "book2", "label": "Book 2", "pages": 76},
    ]


def test_list_books_orders_by_explicit_slug_order_regardless_of_insert_order(tmp_path):
    db = tmp_path / "reordered.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE books (slug TEXT PRIMARY KEY, label TEXT,"
        " source_filename TEXT, pdf_pages INTEGER, offset INTEGER)"
    )
    con.execute(
        "CREATE VIRTUAL TABLE pages USING fts5(slug UNINDEXED, label UNINDEXED,"
        " pdf_page UNINDEXED, printed_page UNINDEXED, text,"
        " tokenize = 'porter unicode61')"
    )
    con.executemany(
        "INSERT INTO books VALUES (?,?,?,?,?)",
        [
            ("workbook", "Workbook", "wb.pdf", 240, 2),
            ("bookB", "Book B", "bB.pdf", 25, 2),
            ("book2", "Book 2", "b2.pdf", 150, 2),
            ("book1", "Book 1", "b1.pdf", 160, 2),
        ],
    )
    con.commit()
    con.close()
    items = search.list_books(db_path=db,
                              slug_order=["book1", "book2", "bookB", "workbook"])
    assert [i["slug"] for i in items] == ["book1", "book2", "bookB", "workbook"]


def test_list_books_defaults_to_zero_pages_when_book_has_no_pages_rows(tmp_path):
    db = tmp_path / "empty_pages.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE books (slug TEXT PRIMARY KEY, label TEXT,"
        " source_filename TEXT, pdf_pages INTEGER, offset INTEGER)"
    )
    con.execute(
        "CREATE VIRTUAL TABLE pages USING fts5(slug UNINDEXED, label UNINDEXED,"
        " pdf_page UNINDEXED, printed_page UNINDEXED, text,"
        " tokenize = 'porter unicode61')"
    )
    con.execute("INSERT INTO books VALUES (?,?,?,?,?)",
                ("bookB", "Book B", "bB.pdf", 25, 2))
    con.commit()
    con.close()
    items = search.list_books(db_path=db, slug_order=["bookB"])
    assert items == [{"slug": "bookB", "label": "Book B", "pages": 0}]


def test_api_books_endpoint_returns_items(fixture_db, monkeypatch, tmp_path):
    make_pack(tmp_path, monkeypatch, VALID)
    monkeypatch.setattr(config, "db_path", lambda: fixture_db)
    client = TestClient(main.app)
    body = client.get("/api/content/books").json()
    assert body["items"] == [
        {"slug": "book1", "label": "Book 1", "pages": 90},
        {"slug": "book2", "label": "Book 2", "pages": 76},
    ]


def test_api_books_endpoint_503_without_db(monkeypatch, tmp_path):
    make_pack(tmp_path, monkeypatch, VALID)
    monkeypatch.setattr(config, "db_path", lambda: tmp_path / "none.db")
    client = TestClient(main.app)
    assert client.get("/api/content/books").status_code == 503
