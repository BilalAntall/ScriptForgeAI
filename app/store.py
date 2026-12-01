import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from platformdirs import user_data_path
from sqlalchemy import (
    JSON, Boolean, Column, ForeignKey, Integer, MetaData, String, Table,
    Text, UniqueConstraint, create_engine, delete, event, insert, select, update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import URL

from app.manuscript import paragraph_ids


def timestamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


@contextmanager
def atomic_output(destination):
    path = Path(destination)
    temporary = path.with_name(f".{path.stem}-{uuid4().hex}{path.suffix}")
    try:
        yield temporary
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


schema = MetaData()


def table(name, *columns):
    return Table(name, schema, Column("id", String, primary_key=True),
                 Column("created", String, nullable=False, default=timestamp), *columns)


def link(name, target, *, optional=False):
    return Column(name, String, ForeignKey(f"{target}.id", ondelete="CASCADE"),
                  nullable=optional, index=True)


def payload():
    return Column("data", JSON, nullable=False, default=dict)


settings = table("application_settings", payload())
profiles = table("user_profiles", payload())
degrees = table("academic_records", link("profile", "user_profiles"), payload())
courses = table("courses", link("degree", "academic_records"), Column("title", Text, nullable=False))
experiences = table("professional_experiences", link("profile", "user_profiles"), payload())
research_projects = table("research_projects", link("profile", "user_profiles"), payload())
achievements = table("achievements", link("profile", "user_profiles"), payload())
skills = table("skills", link("profile", "user_profiles"), payload())
uploads = table("uploaded_documents", Column("name", Text, nullable=False),
                Column("file", Text, nullable=False), Column("kind", String, nullable=False),
                Column("text", Text, nullable=False))
facts = table("extracted_facts", link("upload", "uploaded_documents"), payload(),
              Column("verified", Boolean, nullable=False, default=False))
samples = table("writing_samples", Column("text", Text, nullable=False),
                link("upload", "uploaded_documents", optional=True))
styles = table("writing_style_profiles", payload())
providers = table("provider_configurations", payload())
conversations = table("conversations", Column("title", Text, nullable=False),
                      Column("pinned", Boolean, nullable=False, default=False),
                      Column("archived", Boolean, nullable=False, default=False))
projects = table("writing_projects", link("conversation", "conversations"),
                 Column("kind", String, nullable=False))
requirements = table("project_requirements", link("project", "writing_projects"),
                     payload(), UniqueConstraint("project"))
messages = table("messages", link("conversation", "conversations"),
                 Column("role", String, nullable=False), Column("text", Text, nullable=False))
versions = table("document_versions", link("project", "writing_projects"),
                 Column("number", Integer, nullable=False), Column("parent", String),
                 Column("text", Text, nullable=False), Column("origin", String, nullable=False),
                 UniqueConstraint("project", "number"))
sessions = table("agent_sessions", link("project", "writing_projects"),
                 Column("status", String, nullable=False), payload())
events = table("agent_messages", link("session", "agent_sessions"),
               link("project", "writing_projects"), payload())
evaluations = table("evaluation_scores", link("version", "document_versions"),
                    link("project", "writing_projects"), payload())
sources = table("research_sources", link("project", "writing_projects"), payload())
search_cache = table("search_cache", payload())
search_usage = table("search_usage", link("project", "writing_projects", optional=True),
                     Column("charged", Boolean, nullable=False), payload())
manuscripts = table("manuscripts", link("version", "document_versions"), payload(), UniqueConstraint("version"))
editor_state = table("editor_state", link("project", "writing_projects"), payload(), UniqueConstraint("project"))
verifications = table("verification_answers", link("project", "writing_projects"),
                      link("session", "agent_sessions"), payload())
knowledge = table("knowledge_cards", link("upload", "uploaded_documents", optional=True),
                  Column("text", Text, nullable=False), payload())
provider_usage = table("provider_usage", Column("scope", String, nullable=False, index=True), payload())
experiments = table("writing_experiments", payload())
PHASE_2_TABLES = (manuscripts, editor_state, verifications, knowledge, provider_usage, experiments)
SCHEMA_VERSION = 3


class Store:
    def __init__(self, root=None):
        self.root = Path(root) if root else user_data_path("ScriptForgeAI", appauthor=False)
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "scriptforge.sqlite3"
        self.engine = create_engine(URL.create("sqlite", database=str(self.database)),
                                    connect_args={"timeout": 10})

        @event.listens_for(self.engine, "connect")
        def configure(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")

        self.migrate()

    def migrate(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            version = connection.exec_driver_sql("PRAGMA user_version").scalar()
            if version > SCHEMA_VERSION:
                raise RuntimeError("This workspace requires a newer version of ScriptForge AI.")
            if version < SCHEMA_VERSION:
                schema.create_all(connection)
                from app.knowledge import install_index
                install_index(connection)
                connection.exec_driver_sql(f"PRAGMA user_version={SCHEMA_VERSION}")

    def rows(self, model, **filters):
        query = select(model).filter_by(**filters).order_by(
            model.c.number if model is versions else model.c.created, model.c.id
        )
        if model in (messages, events, evaluations, sources, sessions, conversations):
            from sqlalchemy import literal_column
            query = query.order_by(None).order_by(literal_column("rowid"))
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(query).mappings()]

    def get(self, model, ident):
        with self.engine.connect() as connection:
            row = connection.execute(select(model).filter_by(id=ident)).mappings().first()
            return dict(row) if row else None

    @staticmethod
    def add_in(connection, model, **values):
        ident = values.pop("id", uuid4().hex)
        connection.execute(insert(model).values(id=ident, **values))
        return ident

    def add(self, model, **values):
        with self.engine.begin() as connection:
            return self.add_in(connection, model, **values)

    def update(self, model, ident, **values):
        with self.engine.begin() as connection:
            connection.execute(update(model).where(model.c.id == ident).values(**values))

    def remove(self, model, ident):
        with self.engine.begin() as connection:
            connection.execute(delete(model).where(model.c.id == ident))

    def data(self, model, ident, default=None):
        row = self.get(model, ident)
        return row["data"] if row else ({} if default is None else default)

    def save(self, model, ident, data):
        with self.engine.begin() as connection:
            connection.execute(sqlite_insert(model).values(id=ident, data=data)
                               .on_conflict_do_update(index_elements=["id"], set_={"data": data}))

    def save_editor(self, project, changes):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            current = connection.execute(select(editor_state.c.data).filter_by(id=project)).scalar() or {}
            data = {**current, **changes}
            connection.execute(sqlite_insert(editor_state).values(id=project, project=project, data=data)
                               .on_conflict_do_update(index_elements=["id"], set_={"data": data}))
            return data

    def create_project(self, kind, title, details):
        with self.engine.begin() as connection:
            conversation = self.add_in(connection, conversations, title=title)
            project = self.add_in(connection, projects, conversation=conversation, kind=kind)
            self.add_in(connection, requirements, project=project, data=details)
        return project

    def clone(self, project, base=None):
        original = self.get(projects, project)
        conversation = self.get(conversations, original["conversation"])
        details = self.rows(requirements, project=project)[0]["data"]
        clone = self.create_project(original["kind"], conversation["title"] + " (copy)", details)
        original_versions = self.rows(versions, project=project)
        if base:
            original_versions = [version for version in original_versions if version["id"] == base]
        else:
            new_conversation = self.get(projects, clone)["conversation"]
            for message in self.rows(messages, conversation=conversation["id"]):
                self.add(messages, conversation=new_conversation, role=message["role"], text=message["text"])
        parents = {}
        for version in original_versions:
            copied = self.add_version(clone, version["text"], version["origin"], parents.get(version["parent"]))
            parents[version["id"]] = copied
        self.sync_project(clone)
        return clone

    @staticmethod
    def version_in(connection, project, text, origin, parent=None, ids=None):
        latest = connection.execute(select(versions.c.id, versions.c.number)
                                    .filter_by(project=project).order_by(versions.c.number.desc())).first()
        number = latest.number + 1 if latest else 1
        parent = parent or (latest.id if latest else None)
        if ids is None:
            previous = connection.execute(select(versions.c.text).filter_by(id=parent)).scalar() if parent else None
            metadata = connection.execute(select(manuscripts.c.data).filter_by(id=parent)).scalar() if parent else None
            prior = metadata["ids"] if metadata else paragraph_ids(previous or "")
            if parent and not metadata:
                Store.add_in(connection, manuscripts, id=parent, version=parent, data={"ids": prior})
            ids = paragraph_ids(text, previous or "", prior)
        version = Store.add_in(connection, versions, project=project, number=number,
                               text=text, origin=origin, parent=parent)
        Store.add_in(connection, manuscripts, id=version, version=version, data={"ids": ids})
        return version

    def add_version(self, project, text, origin, parent=None, ids=None, *, draft_evidence=None, draft_omissions=()):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            version = self.version_in(connection, project, text, origin, parent, ids)
            if draft_evidence is not None:
                self.add_in(connection, evaluations, project=project, version=version,
                            data={"type": "draft_evidence", "claims": list(draft_evidence), "omitted": list(draft_omissions)})
            return version

    def manuscript(self, version):
        cached = self.data(manuscripts, version)
        if cached:
            return cached["ids"]
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            row = connection.execute(select(manuscripts.c.data).filter_by(id=version)).scalar()
            if row:
                return row["ids"]
            previous = connection.execute(select(versions.c.text).filter_by(id=version)).scalar_one()
            ids = paragraph_ids(previous)
            self.add_in(connection, manuscripts, id=version, version=version, data={"ids": ids})
            return ids

    def latest_session(self, project):
        from sqlalchemy import literal_column

        with self.engine.connect() as connection:
            row = connection.execute(select(sessions).filter_by(project=project).order_by(
                literal_column("rowid").desc()).limit(1)).mappings().first()
            return dict(row) if row else None

    def sync_project(self, project):
        """Materialize portable copies of committed records. SQLite is authoritative."""
        info = self.get(projects, project)
        folder = self.root / "projects" / project
        version_dir = folder / "versions"
        version_dir.mkdir(parents=True, exist_ok=True)
        history = self.rows(versions, project=project)
        for version in history:
            path = version_dir / f"{version['number']:04}.md"
            if not path.exists():
                self.write_atomic(path, version["text"])
        conversation = self.get(conversations, info["conversation"])
        details = self.rows(requirements, project=project)[0]["data"]
        self.write_atomic(folder / "project_metadata.json",
                          json.dumps({**info, "conversation": conversation, "requirements": details},
                                     ensure_ascii=False, indent=2))
        for filename, model in (("agents.jsonl", events), ("evaluations.jsonl", evaluations)):
            self.append_records(folder / filename, self.rows(model, project=project))
        self.write_atomic(folder / "research_sources.json",
                          json.dumps(self.rows(sources, project=project), ensure_ascii=False, indent=2))
        runs = self.rows(sessions, project=project)
        final = runs[-1]["data"].get("final_version") if runs else None
        selected = next((version for version in history if version["id"] == final), None)
        if history:
            if history[-1]["origin"] not in {"agent", "proposal"}:
                selected = history[-1]
            self.write_atomic(folder / "final_document.md", (selected or history[-1])["text"])
        return folder

    @staticmethod
    def write_atomic(path, value):
        with atomic_output(path) as temp:
            temp.write_text(value, encoding="utf-8")

    @staticmethod
    def append_records(path, records):
        previous = []
        if path.exists():
            try:
                previous = [json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines()]
            except (ValueError, KeyError):
                previous = None
        serialized = lambda rows: "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        if previous == [row["id"] for row in records[:len(previous or [])]]:
            with path.open("a", encoding="utf-8") as stream:
                stream.write(serialized(records[len(previous):]))
        else:
            Store.write_atomic(path, serialized(records))

    def backup_database(self, destination):
        with closing(sqlite3.connect(self.database)) as source, closing(sqlite3.connect(destination)) as target:
            source.backup(target)
