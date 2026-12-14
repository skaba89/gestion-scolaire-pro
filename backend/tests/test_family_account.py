"""Compte famille : solde de tous les enfants, encaissement unique tout ou rien (PostgreSQL, données fictives)."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from test_debt_reminders import HEADERS, LATE, LATER, School, client, postgres_only

from app.api.v1.endpoints.finance import family_account
from app.core.database import SessionLocal
from app.core.security import get_current_user
from app.main import app

URL = "/api/v1/payments/families/"


@pytest.fixture(autouse=True)
def _clear_overrides():
    family_account.limiter.reset()
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _as(school, role, user_id):
    user = {"id": user_id, "roles": [role], "tenant_id": school.id, "_cycle_ids": None}
    app.dependency_overrides[get_current_user] = lambda: user
    return HEADERS


def rows(sql, **params):
    with SessionLocal() as db:
        return db.execute(text(sql), params).mappings().all()


def invoice_state(invoice_id):
    (row,) = rows("SELECT paid_amount, status::text AS status FROM invoices WHERE id = :i", i=invoice_id)
    return row["paid_amount"], row["status"]


def payments_of(school):
    return rows("SELECT amount, reference, invoice_id, notes FROM payments WHERE tenant_id = :t ORDER BY reference", t=school.id)


def register(school, parent, lines, *, amount=None, key=None, headers=None, **extra):
    family_account.limiter.reset()
    body = {"amount": sum(v for _, v in lines) if amount is None else amount, "method": "CASH",
            "allocations": [{"invoice_id": i, "amount": v} for i, v in lines], **extra}
    headers = headers or {**school.as_role(), "X-Idempotency-Key": key or str(uuid.uuid4())}
    return client.post(f"{URL}{parent}/register/", json=body, headers=headers)


@pytest.fixture
def family():
    school = School()
    (parent,), (awa, binta) = school.family("Awa", "Binta")
    # La clé d'idempotence référence un compte réel : le comptable existe en base.
    (accountant,), _ = school.family(parents=1)
    school.as_role = lambda role="ACCOUNTANT": _as(school, role, accountant)
    first = school.invoice(awa, 100000.0, 40000.0, "PARTIAL", due=LATE)
    second = school.invoice(binta, 50000.0, due=LATER)
    return school, parent, first, second


@postgres_only
def test_account_gathers_every_child_and_separates_what_is_overdue(family):
    school, parent, first, second = family
    school.invoice(rows("SELECT student_id FROM invoices WHERE id = :i", i=first)[0]["student_id"], status="DRAFT")
    body = client.get(f"{URL}{parent}/", headers=school.as_role()).json()
    assert body["totals"] == [{"currency": "GNF", "remaining": 110000.0, "overdue": 60000.0}]
    assert [(c["name"], [i["id"] for i in c["invoices"]]) for c in body["children"]] == [
        ("Awa Fictif", [first]), ("Binta Fictif", [second])]


@postgres_only
def test_one_collection_settles_several_invoices_under_one_receipt(family):
    school, parent, first, second = family
    response = register(school, parent, [(first, 60000), (second, 15000)])
    assert response.status_code == 201, response.text
    receipt = response.json()["receipt_number"]
    assert (invoice_state(first), invoice_state(second)) == ((100000.0, "PAID"), (15000.0, "PARTIAL"))
    saved = payments_of(school)
    assert [(p["amount"], p["reference"]) for p in saved] == [(60000.0, f"{receipt}-1"), (15000.0, f"{receipt}-2")]
    assert sum(p["amount"] for p in saved) == response.json()["amount"]
    assert all(f"Reçu famille {receipt}" in p["notes"] for p in saved)
    audit = rows("SELECT 1 FROM audit_logs WHERE tenant_id = :t AND action = 'REGISTER_FAMILY_PAYMENT'", t=school.id)
    assert len(audit) == 1


@postgres_only
def test_a_cheque_settles_the_family_account(family):
    school, parent, first, second = family
    response = register(school, parent, [(first, 60000), (second, 15000)], method="CHECK")
    assert response.status_code == 201, response.text
    methods = rows("SELECT DISTINCT payment_method::text AS method FROM payments WHERE tenant_id = :t", t=school.id)
    assert [m["method"] for m in methods] == ["CHECK"]


@postgres_only
def test_each_line_can_be_reversed_alone(family):
    school, parent, first, second = family
    lines = register(school, parent, [(first, 60000), (second, 15000)]).json()["lines"]
    response = client.post(f"/api/v1/payments/{lines[0]['payment_id']}/reverse/", json={}, headers=school.as_role())
    assert response.status_code == 200, response.text
    assert (invoice_state(first)[0], invoice_state(second)[0]) == (40000.0, 15000.0)


@postgres_only
@pytest.mark.parametrize("case, expected", [("trop", 409), ("inconnue", 404), ("autre famille", 404), ("autre école", 404),
                                             ("annulée", 409), ("somme", 422), ("double", 422), ("négatif", 422),
                                             ("mode inconnu", 422), ("sans clé", 400)])
def test_a_refusal_leaves_no_trace(family, case, expected):
    school, parent, first, second = family
    lines, extra = [(first, 60000), (second, 15000)], {}
    if case == "trop":
        lines[1] = (second, 50001)
    elif case == "inconnue":
        lines[1] = (str(uuid.uuid4()), 10)
    elif case in ("autre famille", "autre école"):
        owner = school if case == "autre famille" else School()
        _, (stranger,) = owner.family("Cire")
        lines[1] = (owner.invoice(stranger), 10)
    elif case == "annulée":
        with SessionLocal() as db:
            db.execute(text("UPDATE invoices SET status = 'CANCELLED' WHERE id = :i"), {"i": second})
            db.commit()
    elif case == "somme":
        extra["amount"] = 80000
    elif case == "double":
        lines[1] = (first, 10)
    elif case == "négatif":
        lines[1] = (second, -10)
    elif case == "mode inconnu":
        extra["method"] = "BITCOIN"
    elif case == "sans clé":
        extra["headers"] = school.as_role()
    response = register(school, parent, lines, **extra)
    assert response.status_code == expected, response.text
    assert payments_of(school) == []
    assert invoice_state(first) == (40000.0, "PARTIAL")


@postgres_only
def test_a_reference_already_used_cancels_everything(family):
    school, parent, first, second = family
    assert register(school, parent, [(first, 1000)], reference=f"OM-{first}").status_code == 201
    again = register(school, parent, [(first, 1000)], reference=f"OM-{first}")
    assert again.status_code == 409
    assert (len(payments_of(school)), invoice_state(first)[0]) == (1, 41000.0)


@postgres_only
def test_replay_returns_the_first_result_and_a_different_body_is_refused(family):
    school, parent, first, second = family
    headers = {**school.as_role(), "X-Idempotency-Key": "guichet-1"}
    original = register(school, parent, [(first, 60000), (second, 15000)], headers=headers)
    replay = register(school, parent, [(first, 60000), (second, 15000)], headers=headers)
    assert (replay.status_code, replay.json()) == (201, original.json())
    assert register(school, parent, [(second, 15000)], headers=headers).status_code == 409
    assert len(payments_of(school)) == 2


@postgres_only
@pytest.mark.parametrize("same_key", [True, False])
def test_twenty_simultaneous_collections_never_take_more_than_the_balance(family, same_key, monkeypatch):
    monkeypatch.setattr(family_account.limiter, "enabled", False)
    school, parent, first, second = family
    headers = school.as_role()

    def collect(index):
        # Ordres opposés : sans verrou ordonné, deux encaissements s'interbloqueraient.
        lines = [(first, 60000), (second, 50000)]
        if not same_key and index % 2:
            lines.reverse()
        key = "meme-cle" if same_key else f"cle-{index}"
        return register(school, parent, lines, headers={**headers, "X-Idempotency-Key": key})

    with ThreadPoolExecutor(20) as pool:
        responses = list(pool.map(collect, range(20)))
    codes = [r.status_code for r in responses]
    assert codes.count(201) == (20 if same_key else 1) and set(codes) <= {201, 409}, codes
    if same_key:
        assert len({r.json()["receipt_number"] for r in responses}) == 1
    assert len(payments_of(school)) == 2
    assert (invoice_state(first), invoice_state(second)) == ((100000.0, "PAID"), (50000.0, "PAID"))


@postgres_only
def test_search_finds_a_family_by_parent_or_child_within_the_school(family):
    school, parent, *_ = family
    other = School()
    other.family("Awa")

    def search(q):
        response = client.get(URL, params={"q": q}, headers=school.as_role())
        assert response.status_code == 200, response.text
        return [f["parent_id"] for f in response.json()["items"]]
    assert search("binta") == search("Parent Fictif") == [parent]
    assert search("REG-") == [parent]
    assert search("%%") == search("__") == search("  ") == []  # jokers SQL neutralisés
    (item,) = client.get(URL, params={"q": "binta"}, headers=school.as_role()).json()["items"]
    assert len(item["children"]) == 2  # tous les enfants, pas seulement celui trouvé


@postgres_only
def test_family_of_another_school_is_unknown(family):
    _, parent, *_ = family
    assert client.get(f"{URL}{parent}/", headers=School().as_role()).status_code == 404


@postgres_only
def test_parent_reads_only_their_own_account(family):
    school, parent, *_ = family
    school.family("Cire")

    def own(user_id):
        return client.get("/api/v1/parents/family-account/", headers=_as(school, "PARENT", user_id))
    assert own(parent).json()["totals"][0]["remaining"] == 110000.0
    assert own(str(uuid.uuid4())).json()["children"] == []
    # Le compte d'une famille par identifiant, la recherche et l'encaissement restent au personnel.
    own(parent)
    assert client.get(f"{URL}{parent}/", headers=HEADERS).status_code == 403
    assert client.get(URL, params={"q": "Awa"}, headers=HEADERS).status_code == 403
    assert client.post(f"{URL}{parent}/register/", json={}, headers=HEADERS).status_code == 403


def test_authentication_is_required():
    parent = uuid.uuid4()
    for method, url in (("GET", URL + "?q=awa"), ("GET", f"{URL}{parent}/"), ("POST", f"{URL}{parent}/register/"),
                        ("GET", "/api/v1/parents/family-account/")):
        assert client.request(method, url).status_code in (401, 403), url
