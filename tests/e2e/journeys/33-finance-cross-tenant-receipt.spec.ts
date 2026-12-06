import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/** FIN-RECEIPT-IDOR — reçu fictif, PostgreSQL 16/RLS, aucun paiement externe. */
test('un reçu de paiement reste inaccessible à une autre école même avec tenant forgé', async ({ request }) => {
  const owner = api(request, 'admin');
  const studentsResp = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(studentsResp.status()).toBe(200);
  const students = (await studentsResp.json()).items as Array<{ id: string; registration_number: string }>;
  const child = students.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'élève synthétique requis').toBeTruthy();

  const created = await owner.post('/payments/invoices/', {
    student_id: child!.id,
    total_amount: 185000,
    notes: 'E2E reçu inter-tenant fictif',
  });
  expect(created.status()).toBe(201);
  const invoiceId = (await created.json()).invoice_id as string;
  const reference = `E2E-RCT-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

  // Le parcours conserve un témoin positif : un reçu existant, créé par son propriétaire.
  const registered = await owner.post('/payments/register/', {
    invoice_id: invoiceId, amount: 25000, method: 'CASH', reference,
  });
  expect(registered.status()).toBe(201);
  const paymentId = (await registered.json()).id as string;
  const positive = await owner.get(`/payments/${paymentId}/receipt/`);
  expect(positive.status()).toBe(200);
  expect((await positive.json()).receipt_number).toBe(reference);

  // L'établissement témoin ne lit ni le reçu ni son HTML/base64.
  const witness = await api(request, 'witness').get(`/payments/${paymentId}/receipt/`);
  expect(witness.status(), 'reçu hors établissement refusé').toBe(404);

  const forced = await request.get(`${API}/payments/${paymentId}/receipt/`, {
    headers: {
      Authorization: `Bearer ${tokenOf('witness')}`,
      'X-Tenant-ID': credentials().uls.id,
    },
  });
  expect(forced.status(), 'en-tête tenant forgé sans privilèges').toBe(404);

  // Contrôle final : le reçu propriétaire reste disponible et inchangé.
  const reread = await owner.get(`/payments/${paymentId}/receipt/`);
  expect(reread.status()).toBe(200);
  expect((await reread.json()).receipt_number).toBe(reference);
});
