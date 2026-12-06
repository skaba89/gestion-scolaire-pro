import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/** Recette réelle CI PostgreSQL/RLS, écoles et encaissements synthétiques. */
test('FIN-REVERSE-IDOR — une autre école ne peut annuler le paiement du propriétaire', async ({ request }) => {
  const owner = api(request, 'admin');
  const studentsResp = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(studentsResp.status()).toBe(200);
  const students = (await studentsResp.json()).items as Array<{ id: string; registration_number: string }>;
  const child = students.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'élève synthétique requis').toBeTruthy();

  const created = await owner.post('/payments/invoices/', {
    student_id: child!.id,
    total_amount: 180000,
    notes: 'E2E annulation inter-écoles interdite',
  });
  expect(created.status()).toBe(201);
  const invoiceId = (await created.json()).invoice_id as string;
  const reference = `E2E-RV-IDOR-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const registered = await owner.post('/payments/register/', {
    invoice_id: invoiceId, amount: 80000, method: 'CASH', reference,
  });
  expect(registered.status()).toBe(201);
  const paymentId = (await registered.json()).id as string;

  const readInvoice = async () => {
    const response = await owner.get(`/payments/invoices/?student_id=${child!.id}`);
    expect(response.status()).toBe(200);
    const data = await response.json();
    const rows = (Array.isArray(data) ? data : data.items ?? []) as
      Array<{ id: string; paid_amount: number; status: string }>;
    const found = rows.find((row) => row.id === invoiceId);
    expect(found).toBeTruthy();
    return found!;
  };
  expect(Number((await readInvoice()).paid_amount)).toBe(80000);

  const otherSchool = await api(request, 'witness').post(
    `/payments/${paymentId}/reverse/`, { notes: 'Tentative inter-école' },
  );
  expect(otherSchool.status()).toBe(404);

  const forged = await request.post(`${API}/payments/${paymentId}/reverse/`, {
    headers: {
      Authorization: `Bearer ${tokenOf('witness')}`,
      'X-Tenant-ID': credentials().uls.id,
    },
    data: { notes: 'Tentative via en-tête forgé' },
  });
  expect(forged.status()).toBe(404);

  const after = await readInvoice();
  expect(Number(after.paid_amount)).toBe(80000);
  expect(after.status).toBe('PARTIAL');

  const payments = await owner.get(`/payments/payments/?page_size=100&student_id=${child!.id}`);
  expect(payments.status()).toBe(200);
  const payload = await payments.json();
  const items = (Array.isArray(payload) ? payload : payload.items ?? []) as
    Array<{ id: string; reference: string; status: string }>;
  const saved = items.find((item) => item.id === paymentId);
  expect(saved).toBeTruthy();
  expect(saved!.status).toBe('COMPLETED');
  expect(saved!.reference).toBe(reference);
});
