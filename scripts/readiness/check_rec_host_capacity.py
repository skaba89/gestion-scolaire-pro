#!/usr/bin/env python3
"""Read-only LOCAL capacity preflight for an isolated REC Linux host.

No Docker access, no environment variables, no network, no secrets.
Thresholds are conservative planning defaults, not production sizing.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

MIN_DISK_FREE_BYTES = 5 * 1024**3
MIN_MEMORY_AVAILABLE_BYTES = 1024**3


def assess(*, disk_free_bytes: object, memory_available_bytes: object,
           disk_threshold: int = MIN_DISK_FREE_BYTES,
           memory_threshold: int = MIN_MEMORY_AVAILABLE_BYTES) -> dict:
    for label, value in (("disk_free_bytes", disk_free_bytes),
                         ("memory_available_bytes", memory_available_bytes),
                         ("disk_threshold", disk_threshold),
                         ("memory_threshold", memory_threshold)):
        if type(value) is not int or value < 0:
            raise ValueError(f"{label} must be a non-negative integer")
    reasons = []
    if disk_free_bytes < disk_threshold:
        reasons.append("espace disque libre sous le seuil de prévol REC")
    if memory_available_bytes < memory_threshold:
        reasons.append("mémoire disponible sous le seuil de prévol REC")
    return {
        "decision": "CAPACITY_PRECHECK_PASS" if not reasons else "BLOCKED",
        "disk_free_bytes": disk_free_bytes,
        "memory_available_bytes": memory_available_bytes,
        "reasons": reasons,
        "scope": "Capacité locale instantanée uniquement; ne certifie ni RTO, ni déploiement, ni sécurité",
    }


def memory_available() -> int:
    lines = Path("/proc/meminfo").read_text(encoding="ascii").splitlines()
    for line in lines:
        if line.startswith("MemAvailable:"):
            parts = line.split()
            if len(parts) != 3 or parts[2] != "kB":
                break
            return int(parts[1]) * 1024
    raise ValueError("MemAvailable absent ou invalide sur ce système Linux")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mount", type=Path, default=Path("/"),
                        help="Point de montage local existant (défaut /)")
    args = parser.parse_args(argv)
    try:
        # lstat avoids following symbolic links; do not inspect application secrets.
        if args.mount.is_symlink() or not args.mount.is_dir():
            raise ValueError("mount doit être un répertoire local sans symlink")
        vfs = os.statvfs(args.mount)
        disk = vfs.f_bavail * vfs.f_frsize
        result = assess(disk_free_bytes=disk, memory_available_bytes=memory_available())
    except (OSError, ValueError, OverflowError) as exc:
        print(json.dumps({"decision": "INVALID", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["decision"] == "CAPACITY_PRECHECK_PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
