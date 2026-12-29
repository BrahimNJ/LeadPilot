"""Admin commands: `python -m app.cli keys`, `webhooks prune`, `memory`, `proposals`."""

import argparse
import sys
from collections.abc import Callable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.actions.scan import MAX_PER_SCAN, scan
from app.actions.service import Proposals
from app.auth import create_key, revoke_key
from app.memory.embeddings import Embedder
from app.memory.index import sync
from app.memory.search import search
from app.models import AgentProposal, ApiKey, utcnow
from app.webhooks.cleanup import prune_deliveries


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    groups = parser.add_subparsers(dest="group", required=True)
    keys = groups.add_parser("keys", help="manage API keys").add_subparsers(
        dest="action", required=True
    )
    create = keys.add_parser("create", help="create a key and print it once")
    create.add_argument("name", help="who or what uses the key, e.g. n8n")
    create.add_argument(
        "--read-only", action="store_true", help="GET requests only, e.g. for a dashboard"
    )
    keys.add_parser("list", help="list the keys, without their secret")
    revoke = keys.add_parser("revoke", help="revoke a key by its id")
    revoke.add_argument("id", type=int)
    webhooks = groups.add_parser("webhooks", help="maintain webhook deliveries").add_subparsers(
        dest="action", required=True
    )
    prune = webhooks.add_parser("prune", help="delete old delivered and failed deliveries")
    prune.add_argument("--days", type=int, default=30, help="keep this many days (default 30)")
    memory = groups.add_parser("memory", help="the CRM's searchable memory").add_subparsers(
        dest="action", required=True
    )
    memory.add_parser("reindex", help="bring the search index up to date")
    find = memory.add_parser("search", help="search notes, emails, calls and deals")
    find.add_argument("query")
    find.add_argument("--limit", type=int, default=5)
    proposals = groups.add_parser("proposals", help="the agent's proposals").add_subparsers(
        dest="action", required=True
    )
    quiet = proposals.add_parser("scan", help="propose next steps for open deals gone quiet")
    quiet.add_argument("--days", type=int, default=10, help="no contact for this long")
    proposals.add_parser("pending", help="list the proposals waiting for a decision")
    return parser


def run(
    argv: Sequence[str],
    open_session: Callable[[], Session],
    embedder: Embedder | None = None,
    proposals: Callable[[], Proposals] | None = None,
) -> int:
    args = _parser().parse_args(argv)
    with open_session() as session:
        if args.group == "memory":
            return _memory(session, args, embedder)
        if args.group == "proposals":
            assert proposals is not None, "the proposals commands need the service"
            return _proposals(session, args, proposals())
        if args.group == "webhooks":
            count = prune_deliveries(session, args.days, utcnow())
            print(f"{count} deliveries deleted.")
        elif args.action == "create":
            new = create_key(session, args.name, "read" if args.read_only else "full")
            kind = "read-only key" if args.read_only else "Key"
            print(f"{kind} {new.record.id} ({new.record.name}) created. Copy it now, it is not")
            print("stored and cannot be shown again:")
            print(new.secret)
        elif args.action == "list":
            keys = list(session.scalars(select(ApiKey).order_by(ApiKey.id)))
            if not keys:
                print("No API keys yet. Create one with: python -m app.cli keys create NAME")
            for key in keys:
                state = "revoked" if key.revoked_at else "active"
                last = key.last_used_at
                used = last.isoformat(timespec="minutes") if last else "never"
                print(
                    f"{key.id:>4}  {key.prefix}...  {key.scope:<4}  {state:<8} "
                    f"last used {used:<17} {key.name}"
                )
        elif not revoke_key(session, args.id):
            print(f"no key with id {args.id}", file=sys.stderr)
            return 1
        else:
            print(f"Key {args.id} revoked.")
    return 0


def _memory(session: Session, args: argparse.Namespace, embedder: Embedder | None) -> int:
    if args.action == "reindex":
        report = sync(session, embedder)
        session.commit()
        print(
            f"{report.added} added, {report.updated} updated, {report.removed} removed,"
            f" {report.embedded} embedded."
        )
        if report.embedding_error:
            print(f"Embeddings skipped: {report.embedding_error}", file=sys.stderr)
        return 0
    results = search(session, args.query, args.limit, embedder=embedder)
    session.commit()
    if not results.hits:
        print("Nothing matches.")
    for hit in results.hits:
        print(f"{hit.source:<14} {hit.title}")
    return 0


def _proposals(session: Session, args: argparse.Namespace, service: Proposals) -> int:
    if args.action == "scan":
        found = scan(session, service, args.days, MAX_PER_SCAN)
        session.commit()
        print(f"{len(found)} proposals created, waiting for review.")
        rows = found
    else:
        service.expire_overdue(session)
        session.commit()
        query = select(AgentProposal).where(AgentProposal.status == "pending")
        rows = list(session.scalars(query.order_by(AgentProposal.id)))
        if not rows:
            print("No proposal is waiting for a decision.")
    for p in rows:
        print(f"{p.id:>4}  contact {p.contact_id:<5} {len(p.actions)} actions  {p.summary[:70]}")
    return 0


def main() -> None:  # pragma: no cover  (wiring only, `run` is tested)
    from app.config import get_settings
    from app.db import SessionLocal, engine
    from app.migrations import migrate

    if get_settings().run_migrations:
        migrate(engine)
    from app.actions import setup
    from app.memory.embeddings import from_settings

    def proposals() -> Proposals:
        return setup.from_settings(get_settings())[0]

    sys.exit(run(sys.argv[1:], SessionLocal, from_settings(get_settings()), proposals))


if __name__ == "__main__":  # pragma: no cover
    main()
