import { expect, test } from '@playwright/test';
import { api } from './helpers';

/**
 * FIN-IDOR-FK : exercice réel sur PostgreSQL 16 et RLS avec deux écoles
 * synthétiques. Aucun opérateur de paiement ou service externe contacté.
 */
test('la modification de facture refuse un élève d’un autre établissement sans mutation', async ({ request }) => {
  const owner = api(request, 'admin');
  const witness = api(request, 'witness');

  const ownResponse = await owner.get('/students/?page_size=100');
  const foreignResponse = await witness.get('/students/?page_size=100');
  expect(ownResponse.status()).toBe(200);
  expect(foreignResponse.status()).toBe(200);
  const ownStudents = (await ownResponse.json()).items as Array<{ id: string }>;
  const foreignStudents = (await foreignResponse.json()).items as Array<{ id: string }>;
  expect(ownStudents.length, 'Élève propriétaire fictif requis').toBeGreaterThan(0);
  expect(foreignStudents.length, 'Élève étranger fictif requis').toBeGreaterThan(0);
  const ownStudentId = ownStudents[0].id;
  const foreignStudentId = foreignStudents[0].id;
  expect(foreignStudentId).not.toBe(ownStudentId);

  const created = await owner.post('/payments/invoices/', {
    student_id: ownStudentId,
    total_amount: 184000,
    notes: 'Test FK inter-tenant sur facture fictive',
  });
  expect(created.status()).toBe(201);
  const invoiceId = (await created.json()).invoice_id as string;
  expect(invoiceId).toBeTruthy();

  const before = await owner.get(`/payments/invoices/?student_id=${ownStudentId}`);
  expect(before.status()).toBe(200);
  const existing = (await before.json()).items.find((i: { id: string }) => i.id === invoiceId);
  expect(existing).toBeTruthy();

  const attempt = await owner.put(`/payments/invoices/${invoiceId}/`, {
    student_id: foreignStudentId,
    total_amount: 1,
    notes: 'Réaffectation interdite',
  });
  expect(attempt.status(), 'L’ID de l’élève d’une autre école doit être refusé').toBe(404);

  const after = await owner.get(`/payments/invoices/?student_id=${ownStudentId}`);
  expect(after.status()).toBe(200);
  const persisted = (await after.json()).items.find((i: { id: string }) => i.id === invoiceId);
  expect(persisted, 'La facture doit rester dans son établissement').toBeTruthy();
  expect(persisted.student_id).toBe(ownStudentId);
  expect(Number(persisted.total_amount)).toBe(184000);
  expect(Number(persisted.paid_amount)).toBe(0);
});
