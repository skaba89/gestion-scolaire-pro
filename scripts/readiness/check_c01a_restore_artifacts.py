#!/usr/bin/env python3
"""Compare les SHA256 déclarés à des journaux de restauration locaux.

Ne réalise pas de pg_dump ou pg_restore ; ne lit aucun secret de connexion.
N'affiche jamais le contenu des journaux. Ne prouve pas l'authenticité
de leur provenance ou l'isolement des bases.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

SHA256 = re.compile(r"[0-9a-f]{64}\Z")
REQUIRED = ("dump_log", "restore_log", "source_export", "restored_export")


def evaluate_files(manifest: object, directory: Path) -> dict:
    if not isinstance(manifest, dict) or set(manifest) != set(REQUIRED):
        raise ValueError("quatre journaux/exports obligatoires, aucune clé supplémentaire")
    reasons = []
    observed = {}
    inode_seen = set()
    for name in REQUIRED:
        item = manifest[name]
        if not isinstance(item, dict) or set(item) != {"filename", "sha256"}:
            raise ValueError(f"{name}: filename et sha256 requis")
        filename, expected = item["filename"], item["sha256"]
        if (not isinstance(filename, str) or not filename
                or Path(filename).name != filename or filename in (".", "..")):
            raise ValueError(f"{name}: nom de fichier local invalide")
        if not isinstance(expected, str) or not SHA256.fullmatch(expected):
            raise ValueError(f"{name}: SHA256 invalide")
        path = directory / filename
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{name}: fichier absent ou lien symbolique")
        stat = path.stat()
        if stat.st_size > 5_000_000 or stat.st_size == 0:
            raise ValueError(f"{name}: taille hors limites")
        inode = (stat.st_dev, stat.st_ino)
        if inode in inode_seen:
            raise ValueError("journaux/exports doivent être physiquement distincts")
        inode_seen.add(inode)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        observed[name] = digest
        if digest != expected:
            reasons.append(f"{name}: empreinte différente")
    return {
        "decision": "MATCH_DECLARATIVE" if not reasons else "MISMATCH",
        "checked_files": len(observed),
        "reasons": reasons,
        "scope": "Empreintes locales uniquement; ne certifie pas l'exécution ni la provenance pg_dump/pg_restore",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.manifest.is_symlink() or args.manifest.stat().st_size > 10000:
            raise ValueError("manifeste invalide")
        data = json.loads(args.manifest.read_text(encoding="utf-8"))
        result = evaluate_files(data, args.directory)
    except (OSError, ValueError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "MATCH_DECLARATIVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
