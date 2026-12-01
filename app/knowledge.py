import re
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app import store as db


def update_card(store, row, text, status, tags, *, source=None, upload=None):
    previous = row["data"] if row else {}
    data = {**previous, "status": status, "tags": tags, "source": source or previous.get("source", "User entry"),
            "modified": db.timestamp(), "edited_by_user": True}
    if row:
        store.update(db.knowledge, row["id"], text=text, data=data, upload=upload or row.get("upload"))
        field = str(previous.get("imported_from", "")).removeprefix("profile-")
        if status == "user-confirmed" and field in {"discipline", "goals", "background", "role"}:
            store.save(db.profiles, "main", {**store.data(db.profiles, "main"), field: text})
        return row["id"]
    return store.add(db.knowledge, text=text, data=data, upload=upload)


def import_cards(store):
    existing = {row["id"]: row for row in store.rows(db.knowledge)}
    captured = []
    for row in store.rows(db.facts):
        item = row["data"]
        captured.append((row["id"], item.get("text"), "user-confirmed" if row["verified"] else "document-extracted",
                         item.get("category", "Document"), item.get("excerpt", ""), row["upload"]))
    profile = store.data(db.profiles, "main")
    for key in ("discipline", "goals", "background", "role"):
        captured.append((f"profile-{key}", profile.get(key), "user-confirmed", key, "Personal profile", None))
    for table, category in ((db.degrees, "Education"), (db.experiences, "Experience"), (db.skills, "Skills")):
        for row in store.rows(table, profile="main"):
            item = row["data"]
            description = " · ".join(f"{key.replace('_', ' ')}: {value}" for key, value in item.items() if value)
            captured.append((row["id"], description, "user-confirmed", category, "Personal profile", None))
    if not captured:
        return
    from sqlalchemy.dialects.sqlite import insert
    with store.engine.begin() as connection:
        for ident, text, status, category, source, upload in captured:
            key = sha256(ident.encode()).hexdigest()[:32]
            prior = existing.get(key)
            if not isinstance(text, str) or not text.strip() or (prior and prior["data"].get("edited_by_user")):
                continue
            if prior and prior["text"] == text and prior["data"].get("status") == status:
                continue
            data = {"status": status, "source": source or "Imported document", "tags": [category],
                    "modified": db.timestamp(), "imported_from": ident}
            connection.execute(insert(db.knowledge).values(id=key, text=text, upload=upload, data={
                **data,
            }).on_conflict_do_update(index_elements=["id"], set_={"text": text, "upload": upload, "data": data}))

def supersede_profile_copy(store, origin):
    """A newly edited Profile record becomes authoritative over its imported mirror."""
    ident = sha256(origin.encode()).hexdigest()[:32]
    row = store.get(db.knowledge, ident)
    if row and row["data"].get("imported_from") == origin:
        data = {**row["data"], "status": "superseded", "edited_by_user": False}
        store.update(db.knowledge, ident, data=data)


def install_index(connection):
    try:
        connection.exec_driver_sql(
            "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(id UNINDEXED, body)")
    except OperationalError:
        return
    for action, statement in (
        ("INSERT", "INSERT INTO knowledge_fts (id, body) VALUES (new.id, new.text || ' ' || coalesce(new.data, ''));"),
        ("UPDATE", "DELETE FROM knowledge_fts WHERE id=old.id; "
                   "INSERT INTO knowledge_fts (id, body) VALUES (new.id, new.text || ' ' || coalesce(new.data, ''));"),
        ("DELETE", "DELETE FROM knowledge_fts WHERE id=old.id;"),
    ):
        connection.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS knowledge_after_{action.lower()} "
                                   f"AFTER {action} ON knowledge_cards BEGIN {statement} END")
    connection.exec_driver_sql("INSERT INTO knowledge_fts (id, body) "
                               "SELECT id, text || ' ' || coalesce(data, '') FROM knowledge_cards "
                               "WHERE id NOT IN (SELECT id FROM knowledge_fts)")


def search_cards(store, query="", *, limit=50):
    terms = list(dict.fromkeys(re.findall(r"\w{2,}", query.casefold())))[:20]
    if not terms:
        return list(reversed(store.rows(db.knowledge)))[:limit]
    expression = " OR ".join(f'"{term}"' for term in terms)
    with store.engine.connect() as connection:
        try:
            hits = connection.exec_driver_sql(
                "SELECT id FROM knowledge_fts WHERE knowledge_fts MATCH ? ORDER BY bm25(knowledge_fts) LIMIT ?",
                (expression, limit)).scalars().all()
        except OperationalError:
            hits = None
        if hits is not None:
            if not hits:
                return []
            rows = {row["id"]: dict(row) for row in connection.execute(
                select(db.knowledge).where(db.knowledge.c.id.in_(hits))).mappings()}
            return [rows[ident] for ident in hits if ident in rows]
    records = []
    for row in store.rows(db.knowledge):
        haystack = f"{row['text']} {row['data'].get('tags', [])}".casefold()
        score = sum(bool(re.search(r"\b" + re.escape(term) + r"\b", haystack)) for term in terms)
        if score:
            records.append((score, row))
    return [row for _, row in sorted(records, key=lambda match: match[0], reverse=True)[:limit]]


def relevant_facts(store, query, allowed_uploads, *, limit=12, exclude_imports=()):
    records = search_cards(store, query, limit=70)
    return [row["text"] for row in records if row["data"].get("status") == "user-confirmed"
            and row["data"].get("imported_from") not in exclude_imports
            and (not row["upload"] or row["upload"] in allowed_uploads)][:limit]


def possible_conflicts(rows):
    groups = {}
    for row in rows:
        match = re.match(r"^([^:\n]{3,70}):\s*(.+)", row["text"])
        if match:
            subject = " ".join(re.findall(r"\w+", match[1].casefold()))
            groups.setdefault(subject, set()).add(match[2].strip().casefold())
    return [key for key, values in groups.items() if len(values) > 1]
