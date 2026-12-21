"""Garde-fou V2-018 (QA FINAL99 V2) : toute requête paginée par OFFSET doit
départager les égalités par un identifiant unique.

Sans cela, PostgreSQL ne garantit aucun ordre entre lignes égales d'une page à
l'autre : des lignes sont servies deux fois et d'autres jamais (constaté sur
les factures de démonstration, V2-017 : 100 factures sur 680 invisibles).
Test statique sur le code des endpoints, sans base.
"""
import pathlib
import re

ENDPOINTS = pathlib.Path(__file__).resolve().parents[1] / "app" / "api" / "v1" / "endpoints"
# ORDER BY d'une requête SQL brute suivie (≤ 3 lignes) d'un OFFSET.
SQL = re.compile(r"ORDER BY ([^\n\"]+?)\s*(?:\"\s*\n\s*\"\s*)?(?:\n[^\n]*){0,3}?\bOFFSET\b", re.I)
# Chaîne ORM .order_by(...) ... .offset(
ORM = re.compile(r"\.order_by\((.*)\)\s*\.offset\(")
TIEBREAK = re.compile(r"(?:^|[\s,(.])(?:id|[A-Za-z_]+\.id)(?:\s+(?:asc|desc))?(?:\(\))?\s*(?:,|$)", re.I)


def _order_clauses():
    for path in sorted(ENDPOINTS.rglob("*.py")):
        src = path.read_text(encoding="utf-8")
        for rx in (SQL, ORM):
            for m in rx.finditer(src):
                clause = m.group(1).split(" LIMIT")[0].strip()
                yield f"{path.relative_to(ENDPOINTS)}:{src.count(chr(10), 0, m.start()) + 1}", clause


def test_the_guard_actually_finds_paginated_queries():
    assert len(list(_order_clauses())) >= 20


def test_every_paginated_order_by_ends_with_an_id_tiebreaker():
    missing = [f"{where}  ORDER BY {clause}" for where, clause in _order_clauses()
               if not TIEBREAK.search(clause.replace(".desc()", " desc").replace(".asc()", " asc"))]
    assert not missing, "Départage par id manquant :\n" + "\n".join(missing)
