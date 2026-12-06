import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/** PostgreSQL réel, deux écoles fictives, aucune sortie de paiement. */
test('FIN-CREATE-IDOR — l’école témoin ne peut facturer un élève de l’école propriétaire', async ({ request }) => {
  const owner = api(request, 'admin');
  const witness = api(request, 'witness');

  const studentsResp = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(studentsResp.status()).toBe(200);
  const students = (await studentsResp.json()).items as Array<{ id: string; registration_number: string }>;
  const child = students.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'élève fictif de l’école propriétaire nécessaire').toBeTruthy();

  const before = await owner.get(`/payments/invoices/?student_id=${child!.id}&page_size=100`);
  expect(before.status()).toBe(200);
  const baseline = (await before.json()).total as number;

  const body = {
    student_id: child!.id,
    total_amount: 222222,
    notes: 'FIN-CREATE-IDOR tentative de facture inter-tenant fictive',
  };
  const foreign = await witness.post('/payments/invoices/', body);
  expect(foreign.status(), 'Une école ne facture pas un élève étranger').toBe(404);

  const forced = await request.post(`${API}/payments/invoices/`, {
    headers: {
      Authorization: `Bearer ${tokenOf('witness')}`,
      'X-Tenant-ID': credentials().uls.id,
    },
    data: body,
  });
  expect(forced.status(), 'X-Tenant-ID forgé reste sans effet').toBe(404);

  const after = await owner.get(`/payments/invoices/?student_id=${child!.id}&page_size=100`);
  expect(after.status()).toBe(200);
  expect((await after.json()).total, 'Aucune facture étrangère insérée').toBe(baseline);
});
