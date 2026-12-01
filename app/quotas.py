from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit

from sqlalchemy import select

from app import store as db
from app.providers import ProviderError


class QuotaPause(ProviderError):
    def __init__(self, message, seconds=None):
        super().__init__(message, sent=False, transient=seconds is not None)
        self.seconds = seconds


def scope_for(config, base):
    origin = urlsplit(base)
    label = config.organization.strip().casefold()
    configured = f"{origin.scheme}://{origin.netloc}|{label}"
    return sha256(configured.encode()).hexdigest()[:24]


def reserve(store, config, base, estimate, project, limits):
    scope = scope_for(config, base)
    now = datetime.now(UTC)
    since = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    minute = (now - timedelta(seconds=60)).isoformat(timespec="seconds")
    with store.engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        entries = connection.execute(select(db.provider_usage.c.created, db.provider_usage.c.data)
                                     .where(db.provider_usage.c.scope == scope,
                                            db.provider_usage.c.created >= min(since, minute))
                                     .order_by(db.provider_usage.c.created)).all()
        recent = [(created, data) for created, data in entries if created >= minute]
        requests, minute_tokens, daily_tokens = limits
        def until_expiry(created):
            return max(.05, (datetime.fromisoformat(created) + timedelta(seconds=61) - now).total_seconds())

        if requests and len(recent) >= requests:
            raise QuotaPause("The configured requests-per-minute limit has been reached.",
                             until_expiry(recent[len(recent) - requests][0]))
        if minute_tokens:
            excess = sum(item["tokens"] for _, item in recent) + estimate - minute_tokens
            if estimate > minute_tokens:
                raise QuotaPause("One request exceeds the configured token-per-minute limit. Review the selected context.")
            if excess > 0:
                for created, item in recent:
                    excess -= item["tokens"]
                    if excess <= 0:
                        raise QuotaPause("The configured token-per-minute limit has been reached.", until_expiry(created))
        if daily_tokens and sum(item["tokens"] for created, item in entries if created >= since) + estimate > daily_tokens:
            raise QuotaPause("This request would exceed the provider’s daily token limit (UTC).")
        return db.Store.add_in(connection, db.provider_usage, scope=scope, data={
            "provider": config.provider, "slot": config.slot, "project": project,
            "tokens": estimate, "estimated": True, "outcome": "reserved",
        })


def settle(store, reservation, usage, estimated):
    data = store.data(db.provider_usage, reservation)
    data.update(tokens=usage.total, input=usage.input, output=usage.output, estimated=estimated, outcome="complete")
    store.update(db.provider_usage, reservation, data=data)
