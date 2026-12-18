"""GET /parents/children/ : nombre de requêtes constant (FINAL99 phase 5, P506).

La réponse sérialise ``student`` et ``parent`` de chaque lien parent-élève
(schéma ``ParentStudent``). Sans chargement groupé, chaque enfant déclenchait
sa propre requête (1 + N) : coût observé sur le parcours « accès parents »,
le seul encore en échec à 100 utilisateurs lors de la campagne de charge.
"""
import uuid
from datetime import date

from sqlalchemy import event

from conftest import get_test_client

get_test_client()  # crée le schéma de test (comme les autres modules de test)

from app.core.database import SessionLocal, engine  # noqa: E402
from app.crud import parents as crud_parents  # noqa: E402
from app.models.parent_student import ParentStudent  # noqa: E402
from app.models.student import Gender, Student, StudentStatus  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.schemas.parents import ParentStudent as ParentStudentSchema  # noqa: E402


def _family(children: int):
    tenant_id, parent_id = uuid.uuid4(), uuid.uuid4()
    other_tenant = uuid.uuid4()
    with SessionLocal() as db:
        for tid in (tenant_id, other_tenant):
            db.add(Tenant(id=tid, name="École N+1", slug=f"n1-{tid.hex[:10]}", type="primary",
                          country="GN", is_active=True, settings={}))
        db.add(User(id=parent_id, tenant_id=tenant_id, email=f"p.{parent_id.hex[:8]}@ecole.test",
                    username=f"p.{parent_id.hex[:8]}", first_name="Parent", last_name="Fictif",
                    password_hash="x", is_active=True))
        db.flush()
        for i in range(children):
            sid = uuid.uuid4()
            db.add(Student(id=sid, tenant_id=tenant_id, registration_number=f"N1-{sid.hex[:8]}",
                           first_name=f"Enfant{i}", last_name="Fictif", date_of_birth=date(2014, 1, 1),
                           gender=Gender.FEMALE, status=StudentStatus.ACTIVE))
            db.flush()
            db.add(ParentStudent(id=uuid.uuid4(), tenant_id=tenant_id, parent_id=parent_id, student_id=sid))
        db.commit()
    return tenant_id, parent_id, other_tenant


def _count_selects(fn):
    statements: list[str] = []

    def _record(_conn, _cursor, statement, *_args):
        sql = statement.lstrip().upper()
        # Sous PostgreSQL, chaque transaction commence par poser le contexte RLS
        # (SELECT set_config(...)) : ce n'est pas une lecture de données.
        if sql.startswith("SELECT") and not sql.startswith("SELECT SET_CONFIG("):
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    return result, statements


def _serialized_children(tenant_id, parent_id):
    with SessionLocal() as db:
        rows = crud_parents.get_parent_children(db, parent_id=parent_id, tenant_id=tenant_id)
        return [ParentStudentSchema.model_validate(row).model_dump() for row in rows]


def test_children_and_parent_are_loaded_in_constant_queries():
    small_tenant, small_parent, _ = _family(children=1)
    big_tenant, big_parent, _ = _family(children=6)

    small, small_selects = _count_selects(lambda: _serialized_children(small_tenant, small_parent))
    big, big_selects = _count_selects(lambda: _serialized_children(big_tenant, big_parent))

    assert len(small) == 1 and len(big) == 6
    assert all(item["student"] and item["student"]["last_name"] == "Fictif" for item in big)
    assert all(item["parent"] and item["parent"]["id"] == big_parent for item in big)
    # Même nombre de requêtes pour 1 ou 6 enfants (liens + élèves + parent).
    assert len(big_selects) == len(small_selects) <= 3, big_selects


def test_children_stay_scoped_to_the_tenant():
    tenant_id, parent_id, other_tenant = _family(children=2)
    assert len(_serialized_children(tenant_id, parent_id)) == 2
    assert _serialized_children(other_tenant, parent_id) == []
