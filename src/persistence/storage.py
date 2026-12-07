"""SQLite connection setup and the scaffold's storage readiness check."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def data_directory() -> Path:
    path = Path(os.environ.get("TUFA_DATA_DIR", "data"))
    return path if path.is_absolute() else PROJECT_ROOT / path


@contextmanager
def connect_database():
    directory = data_directory()
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / "research.db")
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        yield connection
    finally:
        connection.close()


def initialize_storage() -> dict:
    directory = data_directory()
    for child in ("originals", "reports"):
        (directory / child).mkdir(parents=True, exist_ok=True)
    from src.persistence.benchmark_schema import SCHEMA as benchmark_schema

    with connect_database() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS conversations (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), title TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS papers (id INTEGER PRIMARY KEY, title TEXT NOT NULL, doi TEXT UNIQUE, arxiv_id TEXT UNIQUE, abstract TEXT, year INTEGER, authors TEXT NOT NULL DEFAULT '[]', source TEXT, open_access INTEGER, pdf_url TEXT, original_url TEXT);
        CREATE TABLE IF NOT EXISTS project_papers (project_id INTEGER NOT NULL REFERENCES projects(id), paper_id INTEGER NOT NULL REFERENCES papers(id), PRIMARY KEY(project_id, paper_id));
        CREATE TABLE IF NOT EXISTS paper_versions (id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers(id), filename TEXT NOT NULL, digest TEXT NOT NULL UNIQUE, path TEXT NOT NULL, text TEXT NOT NULL, text_status TEXT NOT NULL);
        CREATE VIRTUAL TABLE IF NOT EXISTS paper_fts USING fts5(title, abstract, full_text);
        CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), conversation_id INTEGER REFERENCES conversations(id), query TEXT NOT NULL, source TEXT NOT NULL, research_mode TEXT NOT NULL DEFAULT 'auto', status TEXT NOT NULL, stage TEXT NOT NULL, result TEXT, error TEXT);
        CREATE TABLE IF NOT EXISTS conversion_batches (id TEXT PRIMARY KEY, state TEXT NOT NULL, created REAL NOT NULL, payload TEXT NOT NULL);
        """)
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS markdown_documents (id TEXT PRIMARY KEY, path TEXT NOT NULL, digest TEXT NOT NULL, title TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS project_markdown (project_id INTEGER NOT NULL REFERENCES projects(id), document_id TEXT NOT NULL REFERENCES markdown_documents(id), paper_id INTEGER, PRIMARY KEY(project_id, document_id));
        CREATE TABLE IF NOT EXISTS markdown_metadata (document_id TEXT PRIMARY KEY REFERENCES markdown_documents(id), description TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS markdown_domains (document_id TEXT NOT NULL REFERENCES markdown_documents(id), domain TEXT NOT NULL, PRIMARY KEY(document_id,domain));
        CREATE TABLE IF NOT EXISTS markdown_tags (document_id TEXT NOT NULL REFERENCES markdown_documents(id), tag TEXT NOT NULL, PRIMARY KEY(document_id,tag));
        CREATE TABLE IF NOT EXISTS markdown_chunks (id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES markdown_documents(id), char_start INTEGER NOT NULL, char_end INTEGER NOT NULL, text TEXT NOT NULL);
        CREATE VIRTUAL TABLE IF NOT EXISTS markdown_fts USING fts5(text);
        """)
        connection.executescript(benchmark_schema)
        connection.execute("BEGIN IMMEDIATE")
        if 'index_format' not in {row[1] for row in connection.execute('PRAGMA table_info(markdown_documents)')}:
            connection.execute('ALTER TABLE markdown_documents ADD COLUMN index_format INTEGER NOT NULL DEFAULT 0')
        connection.execute("CREATE TABLE IF NOT EXISTS document_classifications (path TEXT PRIMARY KEY, digest TEXT NOT NULL, description TEXT NOT NULL CHECK(length(description) <= 20))")
        connection.execute("CREATE INDEX IF NOT EXISTS document_classifications_digest ON document_classifications(digest, path)")
        connection.execute("CREATE TABLE IF NOT EXISTS document_domains (path TEXT NOT NULL REFERENCES document_classifications(path) ON DELETE CASCADE, domain TEXT NOT NULL, PRIMARY KEY(path, domain))")
        connection.execute("CREATE INDEX IF NOT EXISTS document_domains_reverse ON document_domains(domain, path)")
        connection.execute("CREATE TABLE IF NOT EXISTS document_tags (path TEXT NOT NULL REFERENCES document_classifications(path) ON DELETE CASCADE, tag TEXT NOT NULL, PRIMARY KEY(path, tag))")
        connection.execute("CREATE INDEX IF NOT EXISTS document_tags_reverse ON document_tags(tag, path)")
        if 'pinned' not in {row[1] for row in connection.execute('PRAGMA table_info(conversations)')}:
            connection.execute('ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0')
        if 'total_tokens' not in {row[1] for row in connection.execute('PRAGMA table_info(conversations)')}:
            connection.execute('ALTER TABLE conversations ADD COLUMN total_tokens INTEGER')
        if 'pages_indexed' not in {row[1] for row in connection.execute('PRAGMA table_info(paper_versions)')}:
            connection.execute('ALTER TABLE paper_versions ADD COLUMN pages_indexed INTEGER NOT NULL DEFAULT 0')
        connection.execute('CREATE TABLE IF NOT EXISTS paper_pages (version_id INTEGER NOT NULL REFERENCES paper_versions(id), page INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY(version_id, page))')
        if 'kind' not in {row[1] for row in connection.execute('PRAGMA table_info(tasks)')}:
            connection.execute("ALTER TABLE tasks ADD COLUMN kind TEXT NOT NULL DEFAULT 'search'")
        if 'origin_run_id' not in {row[1] for row in connection.execute('PRAGMA table_info(tasks)')}:
            connection.execute('ALTER TABLE tasks ADD COLUMN origin_run_id INTEGER REFERENCES tasks(id)')
        for name, definition in [('report_source_id','INTEGER'), ('report_format',"TEXT NOT NULL DEFAULT 'academic'"), ('network_search','INTEGER NOT NULL DEFAULT 1'), ('local_literature','INTEGER NOT NULL DEFAULT 1'), ('collection_id','INTEGER'), ('paper_ids','TEXT'), ('model_name','TEXT'), ('reasoning_effort','TEXT'), ('research_mode',"TEXT NOT NULL DEFAULT 'auto'"), ('research_depth',"TEXT NOT NULL DEFAULT 'standard'"), ('prefer_primary_evidence','INTEGER NOT NULL DEFAULT 1'), ('relevance_filter',"TEXT NOT NULL DEFAULT 'standard'"), ('subtasks',"TEXT NOT NULL DEFAULT '[]'")]:
            if name not in {row[1] for row in connection.execute('PRAGMA table_info(tasks)')}:
                connection.execute(f'ALTER TABLE tasks ADD COLUMN {name} {definition}')
        connection.execute("CREATE TABLE IF NOT EXISTS collections (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), name TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS collection_papers (collection_id INTEGER NOT NULL REFERENCES collections(id), paper_id INTEGER NOT NULL REFERENCES papers(id), PRIMARY KEY(collection_id,paper_id))")
        connection.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id), role TEXT NOT NULL, content TEXT NOT NULL, run_id INTEGER REFERENCES tasks(id), metadata TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        connection.execute("CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id), conversation_id INTEGER NOT NULL REFERENCES conversations(id), run_id INTEGER NOT NULL REFERENCES tasks(id), content TEXT NOT NULL, evidence TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        connection.execute("CREATE TABLE IF NOT EXISTS reporter_snapshots (report_id INTEGER PRIMARY KEY REFERENCES reports(id) ON DELETE CASCADE, snapshot TEXT NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS report_visualizations (report_id INTEGER PRIMARY KEY REFERENCES reports(id) ON DELETE CASCADE, status TEXT NOT NULL, figures TEXT NOT NULL DEFAULT '[]', attempt INTEGER NOT NULL DEFAULT 0)")
        connection.execute('''CREATE TABLE IF NOT EXISTS research_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            data TEXT NOT NULL
        )''')
        connection.execute('CREATE INDEX IF NOT EXISTS research_events_run ON research_events(run_id, id)')
        connection.execute('''CREATE TABLE IF NOT EXISTS research_details (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            metadata TEXT NOT NULL,
            content TEXT NOT NULL,
            truncated INTEGER NOT NULL
        )''')
        connection.execute('CREATE INDEX IF NOT EXISTS research_details_run ON research_details(run_id, id)')
        connection.commit()
        # Exercise FTS5 indexing/querying without inserting test papers.
        connection.execute("CREATE VIRTUAL TABLE temp.fts_probe USING fts5(content)")
        connection.execute("INSERT INTO fts_probe(content) VALUES ('readiness')")
        fts5 = connection.execute(
            "SELECT count(*) FROM fts_probe WHERE fts_probe MATCH 'readiness'"
        ).fetchone()[0] == 1
        return {
            "path": str(directory / "research.db"),
            "journal_mode": connection.execute("PRAGMA journal_mode").fetchone()[0],
            "foreign_keys": bool(connection.execute("PRAGMA foreign_keys").fetchone()[0]),
            "fts5": fts5,
        }
