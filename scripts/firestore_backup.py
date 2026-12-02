"""Back up a Firestore database to an encrypted file on this Mac, and restore one.

    uv run python scripts/firestore_backup.py backup --project PROJECT [--out DIR]
    uv run python scripts/firestore_backup.py restore --project PROJECT --database DATABASE --file FILE

Runs with your own Google credentials (gcloud auth application-default login).
A backup holds every document of every collection, subcollections included, as
JSON (timestamps and bytes tagged), gzipped and encrypted with openssl
(AES-256-CBC, PBKDF2) using a random key kept in the macOS Keychain as
"selfmax-backup". Keep a copy of that key in a password manager: a backup
cannot be read without it, and a lost Mac would take both.

The default folder is ~/selfmax-backups, outside the Desktop and Documents,
which iCloud may sync. A restore writes into a database that must be empty,
then reads everything back and compares it with the backup.
"""

import argparse
import base64
import gzip
import json
import os
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from google.cloud import firestore

FORMAT = 1
KEYCHAIN_SERVICE = "selfmax-backup"
KEYCHAIN_ACCOUNT = "selfmax"
DEFAULT_OUT = Path.home() / "selfmax-backups"
TYPE = "__type"


def encode(value):
    """A Firestore value as JSON; fails on any type it cannot restore exactly."""
    if isinstance(value, datetime):
        return {TYPE: "timestamp", "value": value.isoformat()}
    if isinstance(value, bytes):
        return {TYPE: "bytes", "value": base64.b64encode(value).decode()}
    if isinstance(value, dict):
        if TYPE in value:
            raise TypeError(f"a map has a {TYPE!r} key")
        return {key: encode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [encode(item) for item in value]
    if value is None or isinstance(value, str | bool | int | float):
        return value
    raise TypeError(f"cannot back up a {type(value).__name__}")


def decode(value):
    if isinstance(value, dict):
        if value.get(TYPE) == "timestamp":
            return datetime.fromisoformat(value["value"])
        if value.get(TYPE) == "bytes":
            return base64.b64decode(value["value"])
        return {key: decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [decode(item) for item in value]
    return value


def dump(db: firestore.Client) -> dict[str, dict]:
    """Every existing document, by path, encoded."""
    documents: dict[str, dict] = {}

    def walk(collections):
        for collection in collections:
            for ref in collection.list_documents():  # includes documents that only hold subcollections
                snapshot = ref.get()
                if snapshot.exists:
                    documents[ref.path] = encode(snapshot.to_dict())
                walk(ref.collections())

    walk(db.collections())
    return documents


def _key() -> str:
    found = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT, "-w"], capture_output=True, text=True
    )
    if found.returncode == 0:
        return found.stdout.strip()
    key = secrets.token_hex(32)
    subprocess.run(["security", "add-generic-password", "-s", KEYCHAIN_SERVICE, "-a", KEYCHAIN_ACCOUNT, "-w", key], check=True)
    print(f'Created a backup key in the Keychain ("{KEYCHAIN_SERVICE}"). Save a copy in your password manager.')
    return key


def _openssl(args: list[str], data: bytes) -> bytes:
    command = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "600000", "-md", "sha256", *args, "-pass", "env:SELFMAX_BACKUP_KEY"]
    result = subprocess.run(command, input=data, capture_output=True, env={**os.environ, "SELFMAX_BACKUP_KEY": _key()})
    if result.returncode != 0:
        sys.exit("openssl failed: wrong key or damaged file")
    return result.stdout


def _counts(documents: dict[str, dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for path in documents:
        counts[path.split("/")[0]] = counts.get(path.split("/")[0], 0) + 1
    return dict(sorted(counts.items()))


def backup(project: str, out: Path, database: str = "(default)") -> Path:
    documents = dump(firestore.Client(project=project, database=database))
    taken_at = datetime.now(UTC)
    payload = {"format": FORMAT, "project": project, "taken_at": taken_at.isoformat(), "documents": documents}
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = project if database == "(default)" else f"{project}-{database}"
    path = out / f"{name}-{taken_at:%Y%m%dT%H%M%SZ}.json.gz.enc"
    path.write_bytes(_openssl(["-salt"], gzip.compress(json.dumps(payload, sort_keys=True).encode())))
    path.chmod(0o600)
    print(f"{len(documents)} documents {_counts(documents)} -> {path}")
    return path


def read(path: Path) -> dict:
    payload = json.loads(gzip.decompress(_openssl(["-d"], path.read_bytes())))
    if payload.get("format") != FORMAT:
        sys.exit(f"unknown backup format {payload.get('format')}")
    return payload


def restore(project: str, database: str, path: Path) -> None:
    documents = read(path)["documents"]
    db = firestore.Client(project=project, database=database)
    if next(iter(db.collections()), None) is not None:
        sys.exit(f"database {database} in {project} is not empty: restore only into an empty database")
    batch, pending = db.batch(), 0
    for doc_path, fields in documents.items():
        batch.set(db.document(doc_path), decode(fields))
        pending += 1
        if pending == 400:
            batch.commit()
            batch, pending = db.batch(), 0
    if pending:
        batch.commit()
    restored = dump(db)
    if restored != documents:
        differing = sorted(set(restored) ^ set(documents) | {p for p in documents if restored.get(p) != documents[p]})
        sys.exit(f"restore does not match the backup: {len(differing)} documents differ")
    print(f"restored and verified {len(documents)} documents {_counts(documents)} into {database}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    backup_parser = commands.add_parser("backup")
    backup_parser.add_argument("--project", required=True)
    backup_parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    restore_parser = commands.add_parser("restore")
    restore_parser.add_argument("--project", required=True)
    restore_parser.add_argument("--database", required=True)
    restore_parser.add_argument("--file", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "backup":
        backup(args.project, args.out)
    else:
        restore(args.project, args.database, args.file)


if __name__ == "__main__":
    main()
