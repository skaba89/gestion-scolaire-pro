#!/usr/bin/env python3
"""Assembler deux exports anonymisés C01-A (sans SQL, réseau ni restauration).

N'atteste PAS qu'un pg_dump / pg_restore a été exécuté. Les métadonnées de
restauration restent déclaratives et nécessitent une vérification indépendante.
Les fichiers source et restauré doivent avoir des chemins/inodes distincts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from verify_business_restore import evaluate

SHA40 = re.compile(r"[0-9a-f]{40}\Z")
REVISION = re.compile(r"[a-zA-Z0-9_-]{1,80}\Z")


def bounded_number(value: str) -> int:
    try:
        number = int(value)
    except (ValueError, TypeError) as exc:
        raise ValueError("durée entière non négative requise") from exc
    if number < 0 or number > 31536000:
        raise ValueError("durée hors limites")
    return number


def load_export(path: Path) -> tuple[dict, str]:
    if not path.is_file() or path.is_symlink():
        raise ValueError("export absent ou lien symbolique refusé")
    if path.stat().st_size > 2_000_000:
        raise ValueError("export dépassant la taille autorisée")
    contents = path.read_bytes()
    try:
        parsed = json.loads(contents)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("export JSON non valide") from exc
    if not isinstance(parsed, dict) or set(parsed) != {"tenants"}:
        raise ValueError("export doit contenir uniquement tenants")
    return parsed, hashlib.sha256(contents).hexdigest()


def assemble(
    source_path: Path,
    restored_path: Path,
    output_path: Path,
    *,
    commit: str,
    revision: str,
    rto: int,
    rpo: int,
) -> tuple[dict, dict]:
    source_stat, restored_stat = source_path.stat(), restored_path.stat()
    if source_path.resolve() == restored_path.resolve() or (
        source_stat.st_dev, source_stat.st_ino
    ) == (restored_stat.st_dev, restored_stat.st_ino):
        raise ValueError("source et restauration doivent être des fichiers physiques distincts")
    if output_path.resolve() in (source_path.resolve(), restored_path.resolve()):
        raise ValueError("sortie identique à un export : refus")
    if output_path.exists() or output_path.is_symlink():
        raise ValueError("preuve déjà présente : ne jamais écraser")
    if not SHA40.fullmatch(commit):
        raise ValueError("SHA du candidat invalide")
    if not REVISION.fullmatch(revision):
        raise ValueError("révision Alembic invalide")
    if any(type(number) is not int or number < 0 or number > 31536000 for number in (rto, rpo)):
        raise ValueError("durées invalides")

    source, source_hash = load_export(source_path)
    restored, restored_hash = load_export(restored_path)
    payload = {
        "restore": {
            "source_kind": "synthetic",
            "isolated": True,
            "network_disabled": True,
            "candidate_commit": commit,
            "alembic_revision": revision,
            "rto_seconds": rto,
            "rpo_seconds": rpo,
        },
        "source": source,
        "restored": restored,
    }
    # Ce contrôle de cohérence est bloquant mais n'authentifie pas les
    # attestations d'isolation, de RTO, de RPO ni les exports.
    decision = evaluate(payload)
    provenance = {
        "source_sha256": source_hash,
        "restored_sha256": restored_hash,
        "input_paths_distinct": True,
        "decision": decision["decision"],
        "note": "Hash identique possible pour deux exports réellement indépendants; aucune preuve de pg_restore ici.",
    }
    return payload, provenance


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--restored", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--alembic-revision", required=True)
    parser.add_argument("--rto-seconds", required=True)
    parser.add_argument("--rpo-seconds", required=True)
    args = parser.parse_args(argv)
    try:
        payload, info = assemble(
            args.source, args.restored, args.output, commit=args.commit,
            revision=args.alembic_revision,
            rto=bounded_number(args.rto_seconds),
            rpo=bounded_number(args.rpo_seconds),
        )
        # Créer la sortie uniquement si les agrégats sont valides et
        # cohérents. Un écart métier bloque la qualification.
        if info["decision"] != "PASS":
            print(json.dumps(info, ensure_ascii=False), file=sys.stderr)
            return 1
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
        print(json.dumps(info, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as exc:
        # Les données des exports ne sont pas incluses dans l'erreur.
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
