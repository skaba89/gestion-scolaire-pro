"""RLS : lire le contexte d'établissement une fois par requête sur cinq tables volumineuses.

Revision ID: 20261213_0002
Revises: 20261213_0001
Create Date: 2026-12-13

La politique comparait ``tenant_id`` à ``current_setting(...)``, réévalué (conversion en UUID
comprise) pour chaque ligne lue. Placée dans une sous-requête scalaire non corrélée, la même
expression est évaluée une seule fois (InitPlan).

La règle ne change pas : même comparaison, même résultat sans contexte. Seul ``USING`` est réécrit ;
``WITH CHECK``, qui valide les écritures, reste tel quel. Aucune donnée modifiée ; l'ancienne image de
l'API fonctionne avec les deux formes.

Échec volontaire, sans effet, si une politique n'a pas exactement la forme attendue : on ne réécrit
jamais une règle d'isolation que l'on ne reconnaît pas.
"""
from alembic import op
from sqlalchemy import text

revision = "20261213_0002"
down_revision = "20261213_0001"
branch_labels = None
depends_on = None
backward_compatible = True

TABLES = ("attendance", "grades", "invoices", "payments", "students")

CONTEXT = "(NULLIF(current_setting('app.current_tenant_id'::text, true), ''::text))::uuid"
PER_ROW = f"(NOT (tenant_id IS DISTINCT FROM {CONTEXT}))"
ONCE = f"(NOT (tenant_id IS DISTINCT FROM ( SELECT {CONTEXT})))"
# PostgreSQL nomme la colonne de la sous-requête quand il restitue l'expression.
ONCE_RENDERED = f'(NOT (tenant_id IS DISTINCT FROM ( SELECT {CONTEXT} AS "nullif")))'


def _policies(bind, table: str) -> list:
    return bind.execute(text(
        "SELECT polname, polpermissive, polcmd::text, pg_get_expr(polqual, polrelid), "
        "pg_get_expr(polwithcheck, polrelid) FROM pg_policy WHERE polrelid = to_regclass(:t)"
    ), {"t": f"public.{table}"}).all()


def _rewrite(target: str, target_rendered: str, source_rendered: str) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    bind.execute(text("SET LOCAL lock_timeout = '5s'"))
    for table in TABLES:
        name = f"{table}_tenant_isolation"
        found = [(p[0], p[1], p[2], " ".join((p[3] or "").split()), p[4]) for p in _policies(bind, table)]
        if found == [(name, True, "*", target_rendered, PER_ROW)]:
            continue
        if found != [(name, True, "*", source_rendered, PER_ROW)]:
            raise RuntimeError(f"Politique RLS inattendue sur {table} : aucune modification appliquée. Trouvé : {found}")
        # Noms et expressions constants ci-dessus : aucune valeur extérieure.
        bind.execute(text(f"ALTER POLICY {name} ON public.{table} USING {target}".replace(":", r"\:")))


def upgrade() -> None:
    _rewrite(ONCE, ONCE_RENDERED, PER_ROW)


def downgrade() -> None:
    _rewrite(PER_ROW, PER_ROW, ONCE_RENDERED)
