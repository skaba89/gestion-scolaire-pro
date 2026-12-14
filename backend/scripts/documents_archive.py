#!/usr/bin/env python3
"""Sauvegarde et restauration des fichiers déposés (photos, justificatifs, devoirs) : archive tar vérifiable.

Le dump PostgreSQL ne contient que leurs noms. L'archive se termine par un manifeste (nom, taille, SHA-256) : sans lui,
elle est incomplète et refusée à la restauration.

    python -m scripts.documents_archive export > documents.tar
    python -m scripts.documents_archive verify < documents.tar
    python -m scripts.documents_archive restore < documents.tar

``restore`` n'écrase ni n'efface jamais : il s'arrête si le stockage contient déjà un fichier. ``--resume`` reprend une
restauration interrompue en ignorant les fichiers déjà présents.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MANIFEST = "MANIFESTE.json"
PREFIX = "fichiers/"
CHUNK = 1024 * 1024
SPOOL = 16 * CHUNK


def _add(archive: tarfile.TarFile, name: str, data, size: int) -> None:
    info = tarfile.TarInfo(name)
    info.size = size
    archive.addfile(info, data)


def _copy(source, target) -> tuple[int, str]:
    digest, size = hashlib.sha256(), 0
    while block := source.read(CHUNK):
        target.write(block)
        digest.update(block)
        size += len(block)
    target.seek(0)
    return size, digest.hexdigest()


def export(client, bucket: str, out) -> int:
    files = []
    with tarfile.open(fileobj=out, mode="w|") as archive:
        for item in client.list_objects(bucket_name=bucket, recursive=True):
            response = client.get_object(bucket_name=bucket, object_name=item.object_name)
            try:
                with tempfile.SpooledTemporaryFile(max_size=SPOOL) as spool:
                    size, digest = _copy(response, spool)
                    content_type = response.headers.get("content-type", "application/octet-stream")
                    _add(archive, PREFIX + item.object_name, spool, size)
            finally:
                response.close()
                response.release_conn()
            files.append({"nom": item.object_name, "taille": size, "sha256": digest, "type": content_type})
        manifest = json.dumps({"fichiers": files}, ensure_ascii=False).encode()
        _add(archive, MANIFEST, io.BytesIO(manifest), len(manifest))
    return len(files)


def read_manifest(path) -> dict[str, dict]:
    """Contrôle l'archive en entier AVANT toute écriture ; renvoie les fichiers attendus."""
    seen, manifest = {}, None
    try:
        with tarfile.open(path) as archive:
            for member in archive:
                if member.name == MANIFEST:
                    manifest = json.load(archive.extractfile(member))
                elif not member.isfile() or not member.name.startswith(PREFIX):
                    raise ValueError("archive refusée : contenu inattendu")
                else:
                    with tempfile.SpooledTemporaryFile(max_size=SPOOL) as spool:
                        seen[member.name.removeprefix(PREFIX)] = _copy(archive.extractfile(member), spool)
    except tarfile.TarError as error:
        raise ValueError(f"archive illisible ou tronquée ({type(error).__name__})") from error
    if manifest is None:
        raise ValueError("archive incomplète : manifeste absent")
    files = {f["nom"]: f for f in manifest["fichiers"]}
    if {name: (f["taille"], f["sha256"]) for name, f in files.items()} != seen:
        raise ValueError("archive altérée : le contenu ne correspond pas au manifeste")
    return files


def restore(client, bucket: str, path, *, resume: bool = False) -> tuple[int, int]:
    files = read_manifest(path)
    if not client.bucket_exists(bucket_name=bucket):
        client.make_bucket(bucket_name=bucket)
    present = {item.object_name for item in client.list_objects(bucket_name=bucket, recursive=True)}
    if present and not resume:
        raise ValueError(f"le stockage contient déjà {len(present)} fichier(s) : rien n'a été écrit")
    written = 0
    with tarfile.open(path) as archive:
        for member in archive:
            name = member.name.removeprefix(PREFIX)
            if member.name == MANIFEST or name in present:
                continue
            client.put_object(bucket_name=bucket, object_name=name, data=archive.extractfile(member), length=member.size,
                              content_type=files[name]["type"])
            written += 1
    return written, len(files) - written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sauvegarde des fichiers déposés.")
    parser.add_argument("action", choices=["export", "verify", "restore"])
    parser.add_argument("--resume", action="store_true", help="restauration : ignorer les fichiers déjà présents")
    args = parser.parse_args(argv)

    def connect():
        from app.core.storage import MinioClient

        storage = MinioClient()
        if not storage.enabled:
            raise ValueError("stockage MinIO non configuré")
        return storage.client, storage.bucket_name

    try:
        if args.action == "export":
            out, sys.stdout = sys.stdout.buffer, sys.stderr  # un message de l'application corromprait l'archive
            client, bucket = connect()
            print(f"{export(client, bucket, out)} fichier(s) sauvegardé(s)", file=sys.stderr)
            return 0
        with tempfile.NamedTemporaryFile() as copy:
            _copy(sys.stdin.buffer, copy)
            if args.action == "verify":
                print(f"Archive valide : {len(read_manifest(copy.name))} fichier(s)", file=sys.stderr)
            else:
                client, bucket = connect()
                written, skipped = restore(client, bucket, copy.name, resume=args.resume)
                print(f"{written} fichier(s) restauré(s), {skipped} déjà présent(s)", file=sys.stderr)
        return 0
    except ValueError as error:
        print(f"Refus : {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
