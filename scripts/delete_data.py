"""Delete data from a Firestore database: one module's records, or everything.

    uv run python scripts/delete_data.py --project PROJECT (--domain DOMAIN | --all) [--yes]

Without --yes it only lists what would be deleted. With --yes it first takes an
encrypted backup (scripts/firestore_backup.py) as a safety net, then deletes,
then checks that nothing selected is left.

A domain is finance, body, skin, or growth: its collections ("<domain>_..."),
plus its recommendations and their audit entries in the shared platform
collections. --all deletes every collection, and also works on the CFO's
project. Copies kept elsewhere (backups, Gemini, logs) are listed under
"Deleting data" in docs/ARCHITECTURE.md.
"""

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("GRPC_ENABLE_FORK_SUPPORT", "false")  # the backup runs openssl and security after gRPC has started

from google.cloud import firestore  # noqa: E402
from google.cloud.firestore_v1.base_query import FieldFilter  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import firestore_backup  # noqa: E402

DOMAINS = ("finance", "body", "skin", "growth")
RECOMMENDATIONS = "platform_recommendations"  # documents carry recommendation.agent
AUDIT = "platform_audit"  # documents carry agent


def plan(db, domain: str | None) -> tuple[list, list]:
    """The collections to delete whole, and single documents from shared collections."""
    if domain is None:
        return list(db.collections()), []
    collections = [c for c in db.collections() if c.id.startswith(f"{domain}_")]
    documents = []
    for name, field in ((RECOMMENDATIONS, "recommendation.agent"), (AUDIT, "agent")):
        documents += [s.reference for s in db.collection(name).where(filter=FieldFilter(field, "==", domain)).stream()]
    return collections, documents


def describe(collections: list, documents: list) -> str:
    lines = [f"  {c.id}: {sum(1 for _ in c.list_documents())} documents, with any subcollections" for c in collections]
    shared: dict[str, int] = {}
    for ref in documents:
        shared[ref.parent.id] = shared.get(ref.parent.id, 0) + 1
    lines += [f"  {name}: {count} documents of this domain" for name, count in sorted(shared.items())]
    return "\n".join(lines) or "  nothing"


def delete(project: str, database: str, domain: str | None, yes: bool, out: Path) -> None:
    db = firestore.Client(project=project, database=database)
    collections, documents = plan(db, domain)
    scope = f"the {domain} domain" if domain else "everything"
    print(f"{'Deleting' if yes else 'Would delete'} {scope} in {project} ({database}):\n{describe(collections, documents)}")
    if not yes:
        print("Nothing deleted. Add --yes to delete.")
        return
    if not collections and not documents:
        return
    backup_path = firestore_backup.backup(project, out, database)
    for ref in [*collections, *documents]:
        db.recursive_delete(ref)
    left_collections, left_documents = plan(db, domain)
    left = sum(1 for c in left_collections for _ in c.list_documents()) + len(left_documents)
    if left:
        sys.exit(f"{left} documents are still there: run it again")
    print(f"Deleted. The backup taken first is {backup_path}: delete it, and older backups, to remove the data from this Mac too.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--database", default="(default)")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--domain", choices=DOMAINS)
    which.add_argument("--all", action="store_true")
    parser.add_argument("--yes", action="store_true", help="delete; without it, only list what would be deleted")
    parser.add_argument("--out", type=Path, default=firestore_backup.DEFAULT_OUT, help="where the backup taken first goes")
    args = parser.parse_args()
    delete(args.project, args.database, args.domain, args.yes, args.out)


if __name__ == "__main__":
    main()
