"""Conservation des passages (P15-L7) : pointages et noms de visiteurs gardés un an, puis effacés.

Les politiques RLS de ces tables n'ont pas toutes de contexte « plateforme » : la purge passe donc
établissement par établissement, dans le contexte de chacun.
"""
from datetime import datetime, timedelta, timezone

from app.core.database import platform_db_session, reset_tenant_context, switch_tenant_context
from app.models.id_badge import IdBadge
from app.models.student_check_in import StudentCheckIn
from app.models.tenant import Tenant

ERASED_NAME = "Visiteur (effacé)"
MIN_DAYS = 30  # un réglage erroné (0, négatif) ne doit jamais vider l'historique récent


def purge_old_scans(retention_days: int) -> dict:
    days = max(MIN_DAYS, retention_days)
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    scans = visitors = 0
    with platform_db_session() as db:
        # Établissements désactivés compris : leurs données de passage expirent aussi.
        for (tenant_id,) in db.query(Tenant.id).all():
            switch_tenant_context(db, str(tenant_id))
            scans += db.query(StudentCheckIn).filter(
                StudentCheckIn.tenant_id == tenant_id, StudentCheckIn.checked_at < cutoff,
            ).delete(synchronize_session=False)
            # Le badge reste (numéro, dates, statut) ; l'identité du visiteur disparaît.
            visitors += db.query(IdBadge).filter(
                IdBadge.tenant_id == tenant_id, IdBadge.holder_type == "VISITOR",
                IdBadge.expires_on < cutoff.date(), IdBadge.visitor_name != ERASED_NAME,
            ).update({"visitor_name": ERASED_NAME, "visitor_company": None, "visitor_host": None},
                     synchronize_session=False)
            db.commit()
        reset_tenant_context(db)
    return {"scans_deleted": scans, "visitors_erased": visitors, "retention_days": days}
