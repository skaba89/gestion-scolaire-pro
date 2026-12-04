#!/usr/bin/env python3
"""Exporte des agrégats ANONYMES depuis UNE base PostgreSQL de test locale.

Aucun SQL de modification. Une exécution source et une exécution restaurée
sont nécessaires, indépendamment. N'effectue ni dump, ni restauration.
Conforme au contrat scripts/readiness/verify_business_restore.py.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlparse

SAFE_DATABASE = re.compile(r"(test|demo|e2e|restore|jetable)", re.I)
SAFE_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_ROWS = 10000


def check_target(url: str, enabled: str | None) -> None:
    if enabled != "1":
        raise ValueError("C01A_ALLOW_READONLY_EXPORT=1 requis")
    if not isinstance(url, str) or not url:
        raise ValueError("C01A_TEST_DATABASE_URL requis")
    parsed = urlparse(url)
    if parsed.scheme not in ("postgresql", "postgresql+psycopg"):
        raise ValueError("URL PostgreSQL attendue")
    if parsed.hostname not in SAFE_HOSTS:
        raise ValueError("hôte distant interdit, seule une boucle locale est autorisée")
    if not SAFE_DATABASE.search(parsed.path.strip("/")):
        raise ValueError("nom de base sans mention test/demo/e2e/restore : refus")
    if parsed.query:
        raise ValueError("options URL désactivées ; pas de service/dsn supplémentaire")
    if not parsed.path.strip("/"):
        raise ValueError("base de données requise")


def as_integer_money(value: object) -> int:
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
        raise ValueError("montant fictif doit être un nombre entier GNF positif ou nul")
    if amount > 10**15:
        raise ValueError("montant excessif")
    return int(amount)


def extract(conn, slugs: list[str]) -> dict:
    if len(slugs) < 2 or len(set(slugs)) != len(slugs):
        raise ValueError("au moins deux slugs distincts sont exigés")
    report = []
    with conn.cursor() as cur:
        cur.execute("BEGIN READ ONLY")
        try:
            cur.execute("""
                SELECT current_user, r.rolsuper, r.rolbypassrls
                FROM pg_roles r WHERE r.rolname = current_user
            """)
            role, superuser, bypass = cur.fetchone()
            if role != "schoolflow_app" or superuser or bypass:
                raise ValueError("rôle schoolflow_app NOBYPASSRLS requis")
            cur.execute("SELECT id, slug FROM tenants WHERE slug = ANY(%s) ORDER BY slug", (slugs,))
            tenants = {slug: str(tenant_id) for tenant_id, slug in cur.fetchall()}
            if set(tenants) != set(slugs):
                raise ValueError("deux établissements synthétiques demandés non trouvés")
            for slug in sorted(slugs):
                tenant_id = tenants[slug]
                cur.execute("SELECT set_config('app.current_tenant_id', %s, true)", (tenant_id,))
                cur.execute("SELECT count(*) FROM students WHERE tenant_id::text <> %s", (tenant_id,))
                foreign = cur.fetchone()[0]
                if foreign != 0:
                    raise ValueError(f"{slug} : des élèves d'un autre établissement sont visibles")
                metrics = {}
                metrics_sql = {
                    "students": "SELECT count(*) FROM students WHERE tenant_id::text = %s",
                    "enrollments": "SELECT count(*) FROM enrollments WHERE tenant_id::text = %s",
                    "parents": "SELECT count(DISTINCT parent_id) FROM parent_students WHERE tenant_id::text = %s",
                    "teachers": "SELECT count(DISTINCT user_id) FROM user_roles WHERE tenant_id::text = %s AND role = 'TEACHER'",
                }
                for name, sql in metrics_sql.items():
                    cur.execute(sql, (tenant_id,))
                    metrics[name] = cur.fetchone()[0]
                cur.execute("""
                    SELECT invoice_number, total_amount, paid_amount
                    FROM invoices WHERE tenant_id::text = %s ORDER BY invoice_number
                    LIMIT %s
                """, (tenant_id, MAX_ROWS + 1))
                invoices = cur.fetchall()
                if len(invoices) > MAX_ROWS:
                    raise ValueError("trop de factures pour un exercice de démonstration")
                invoice_data = [
                    {"key": number, "amount_minor": as_integer_money(total),
                     "paid_minor": as_integer_money(paid or 0)}
                    for number, total, paid in invoices
                ]
                cur.execute("""
                    SELECT i.invoice_number, p.amount
                    FROM payments p
                    JOIN invoices i ON i.id = p.invoice_id AND i.tenant_id = p.tenant_id
                    WHERE p.tenant_id::text = %s AND p.status = 'COMPLETED'
                    ORDER BY i.invoice_number, p.id
                    LIMIT %s
                """, (tenant_id, MAX_ROWS + 1))
                payments = cur.fetchall()
                if len(payments) > MAX_ROWS:
                    raise ValueError("trop de versements pour un exercice de démonstration")
                payment_data = [{"invoice_key": number, "amount_minor": as_integer_money(amount)}
                                for number, amount in payments]
                report.append({"key": slug, **metrics, "invoices": invoice_data,
                               "payments": payment_data, "rls_role": role,
                               "foreign_tenant_rows_visible": foreign})
        finally:
            conn.rollback()  # annule SET LOCAL ; ne modifie aucune donnée
    return {"tenants": report}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", action="append", required=True, help="Slug synthétique (répéter 2 fois)")
    parser.add_argument("--output", type=Path, required=True, help="Chemin local JSON, pas dans Git")
    args = parser.parse_args(argv)
    try:
        url = os.environ.get("C01A_TEST_DATABASE_URL", "")
        check_target(url, os.environ.get("C01A_ALLOW_READONLY_EXPORT"))
        if args.output.exists():
            raise ValueError("fichier de sortie existant : refus de remplacer une preuve")
        # Import tardif : les tests statiques ne requièrent pas une base PostgreSQL.
        import psycopg
        # psycopg n'accepte pas le suffixe SQLAlchemy dans l'URL.
        with psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://", 1),
                             connect_timeout=5) as conn:
            data = extract(conn, args.slug)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as file:
            os.chmod(args.output, 0o600)
            json.dump(data, file, ensure_ascii=False, indent=2)
        print(f"Export anonyme : {len(data['tenants'])} établissements, fichier local créé.")
        return 0
    except (OSError, ValueError, ImportError) as exc:
        # Ne jamais imprimer l'URL de connexion ni une chaîne d'exception driver.
        print("Export refusé ou impossible : vérifier garde-fous, rôle, schéma et source synthétique.", file=sys.stderr)
        if isinstance(exc, ValueError):
            print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
