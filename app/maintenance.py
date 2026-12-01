import shutil
import sqlite3
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from app import store as db


def backup_workspace(store, destination):
    with TemporaryDirectory(dir=store.root) as stage:
        snapshot = Path(stage) / "scriptforge.sqlite3"
        store.backup_database(snapshot)
        with db.atomic_output(destination) as temporary, ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
            archive.write(snapshot, snapshot.name)
            for record in store.rows(db.uploads):
                filename = record["file"]
                file = store.root / "documents" / filename
                if file.is_file():
                    archive.write(file, f"documents/{filename}")


def restore_workspace(store, source, clear_credentials=None):
    with TemporaryDirectory(dir=store.root) as stage, ZipFile(source) as archive:
        stage = Path(stage)
        incoming = stage / "scriptforge.sqlite3"
        documents = stage / "incoming"
        documents.mkdir()
        previous = stage / "previous"
        rollback_db = stage / "original.sqlite3"
        target = store.root / "documents"
        names = archive.namelist()
        if (len(names) != len(set(names)) or incoming.name not in names
                or sum(item.file_size for item in archive.infolist()) > 4 * 1024 ** 3):
            raise ValueError("Choose a valid ScriptForge workspace backup smaller than 4 GB.")
        with archive.open(incoming.name) as reader, incoming.open("wb") as writer:
            shutil.copyfileobj(reader, writer)
        with closing(sqlite3.connect(incoming)) as checked:
            version = checked.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in checked.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            expected = set(db.schema.tables)
            if version < 3:
                expected -= {table.name for table in db.PHASE_2_TABLES}
            if version == 1:
                expected -= {db.search_cache.name, db.search_usage.name}
            if (version not in {1, 2, db.SCHEMA_VERSION} or expected - tables
                    or checked.execute("PRAGMA quick_check").fetchone() != ("ok",)):
                raise ValueError("The backup is incomplete or uses an unsupported database schema.")
            if any(not re.fullmatch("[a-f0-9]{32}", ident)
                   for (ident,) in checked.execute("SELECT id FROM writing_projects")):
                raise ValueError("The backup contains an invalid project identifier.")
            for (name,) in checked.execute("SELECT file FROM uploaded_documents"):
                if not re.fullmatch(r"[a-f0-9]{32}\.(?:pdf|docx|txt|md|markdown)", name) or f"documents/{name}" not in names:
                    raise ValueError("The backup contains a missing or invalid original document.")
                with archive.open(f"documents/{name}") as reader, (documents / name).open("wb") as writer:
                    shutil.copyfileobj(reader, writer)
            if clear_credentials:
                clear_credentials()
            store.backup_database(rollback_db)
            store.engine.dispose()
            if target.exists():
                target.rename(previous)
            try:
                documents.rename(target)
                with closing(sqlite3.connect(store.database)) as connection:
                    checked.backup(connection)
                store.migrate()
            except Exception:
                store.engine.dispose()
                with (closing(sqlite3.connect(rollback_db)) as original,
                      closing(sqlite3.connect(store.database)) as connection):
                    original.backup(connection)
                if target.exists():
                    target.rename(documents)
                if previous.exists():
                    previous.rename(target)
                raise
        shutil.rmtree(store.root / "projects", ignore_errors=True)
        for project in store.rows(db.projects):
            store.sync_project(project["id"])


def delete_workspace(store, credentials):
    for slot in ("A", "B", "V", "search", "tavily"):
        credentials.clear(slot)
    with store.engine.begin() as connection:
        for table in reversed(db.schema.sorted_tables):
            connection.execute(table.delete())
    store.engine.dispose()
    with closing(sqlite3.connect(store.database)) as connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.execute("VACUUM")
    for directory in ("documents", "projects"):
        path = store.root / directory
        if path.exists():
            shutil.rmtree(path)
