import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/**
 * REC / CI PostgreSQL réel, comptes synthétiques.
 * Le virement CASH est déclaré par un administrateur fictif dans une base jetable.
 * Aucun prestataire de paiement ni utilisateur réel n'est contacté.
 */
test('FIN-EXPORT — CSV des paiements sans fuite inter-tenant, même avec X-Tenant-ID forgé', async ({ request }) => {
  const owner = api(request, 'admin');
  const getStudents = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(getStudents.status()).toBe(200);
  const students = (await getStudents.json()).items as Array<{ id: string; registration_number: string }>;
  const child = students.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'Élève témoin propriétaire indispensable').toBeTruthy();

  const created = await owner.post('/payments/invoices/', {
    student_id: child!.id,
    total_amount: 97531,
    notes: 'E2E export CSV multi-tenant isolé',
  });
  expect(created.status()).toBe(201);
  const invoiceId = (await created.json()).invoice_id as string;
  expect(invoiceId).toBeTruthy();

  const reference = `E2E-CSV-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const paid = await owner.post('/payments/register/', {
    invoice_id: invoiceId,
    amount: 97531,
    method: 'CASH',
    reference,
    notes: 'Paiement synthétique uniquement',
  });
  expect(paid.status()).toBe(201);

  const ownerExport = await owner.get(`/payments/export/?student_id=${child!.id}`);
  expect(ownerExport.status()).toBe(200);
  expect(ownerExport.headers()['content-type']).toContain('text/csv');
  expect(await ownerExport.text()).toContain(reference);

  const foreign = await api(request, 'witness').get(`/payments/export/?student_id=${child!.id}`);
  expect([200, 403, 404]).toContain(foreign.status());
  if (foreign.status() === 200) {
    expect(await foreign.text()).not.toContain(reference);
  }

  const forged = await request.get(`${API}/payments/export/?student_id=${child!.id}`, {
    headers: {
      Authorization: `Bearer ${tokenOf('witness')}`,
      'X-Tenant-ID': credentials().uls.id,
    },
  });
  expect([200, 403, 404]).toContain(forged.status());
  if (forged.status() === 200) {
    expect(await forged.text()).not.toContain(reference);
  }
});
