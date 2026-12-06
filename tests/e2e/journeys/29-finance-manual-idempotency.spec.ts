import { expect, test } from '@playwright/test';
import { API, api, tokenOf } from './helpers';

/**
 * FIN-IDEM-REG : vérifie un encaissement MANUEL sur PostgreSQL réel en CI.
 * Aucun appel aux fournisseurs Mobile Money : cette preuve ne qualifie
 * pas l'idempotence de POST /payments/intent/ ni /parents/payments/create/.
 */
test('FIN-IDEM-REG — même clé = un encaissement, clé avec corps différent = 409', async ({ request }) => {
  const owner = api(request, 'admin');
  const studentsResponse = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(studentsResponse.status()).toBe(200);
  const students = (await studentsResponse.json()).items as Array<{ id: string; registration_number: string }>;
  const child = students.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'élève fictif nécessaire').toBeTruthy();

  const created = await owner.post('/payments/invoices/', {
    student_id: child!.id,
    total_amount: 200000,
    notes: 'E2E test idempotence du paiement manuel',
  });
  expect(created.status()).toBe(201);
  const invoiceId = (await created.json()).invoice_id as string;
  expect(invoiceId).toBeTruthy();

  const nonce = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const idemKey = `e2e-manual-idem-${nonce}`;
  const reference = `E2E-IDEM-${nonce}`;
  const body = { invoice_id: invoiceId, amount: 75000, method: 'CASH', reference };
  const makeRequest = (data: unknown) => request.post(`${API}/payments/register/`, {
    headers: {
      Authorization: `Bearer ${tokenOf('admin')}`,
      'X-Idempotency-Key': idemKey,
    },
    data,
  });

  const first = await makeRequest(body);
  expect(first.status()).toBe(201);
  const firstBody = await first.json();
  expect(firstBody.paid_amount).toBe(75000);

  const repeated = await makeRequest(body);
  expect([200, 201]).toContain(repeated.status());
  const repeatedBody = await repeated.json();
  expect(repeatedBody.id).toBe(firstBody.id);
  expect(repeatedBody.reference).toBe(firstBody.reference);

  const changed = await makeRequest({ ...body, amount: 76000 });
  expect(changed.status()).toBe(409);

  const ownerInvoice = await owner.get(`/payments/invoices/?student_id=${child!.id}`);
  expect(ownerInvoice.status()).toBe(200);
  const payload = await ownerInvoice.json();
  const invoices = (Array.isArray(payload) ? payload : payload.items ?? []) as
    Array<{ id: string; paid_amount: number; status: string }>;
  const invoice = invoices.find((item) => item.id === invoiceId);
  expect(invoice).toBeTruthy();
  expect(Number(invoice!.paid_amount), 'aucune double comptabilisation').toBe(75000);
  expect(invoice!.status).toBe('PARTIAL');

  const payments = await owner.get('/payments/payments/?page_size=100');
  expect(payments.status()).toBe(200);
  const items = (await payments.json()).items as Array<{ id: string; reference: string }>;
  expect(items.filter((item) => item.reference === reference)).toHaveLength(1);
});
