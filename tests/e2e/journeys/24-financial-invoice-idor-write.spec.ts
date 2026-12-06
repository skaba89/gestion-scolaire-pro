import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/**
 * Qualification réelle sur stack CI PostgreSQL 16 / rôle NOBYPASSRLS.
 * Établissements et utilisateurs uniquement synthétiques (global-setup).
 * Aucun appel vers un prestataire de paiement ni la production.
 *
 * Le témoin doit échouer à modifier une facture de l'école propriétaire,
 * même avec X-Tenant-ID forgé. Vérification finale sur la source propriétaire
 * pour distinguer un refus réel d'un contrôle purement superficiel.
 */
test('FIN-IDOR — refus de modification inter-tenant et facture propriétaire inchangée', async ({ request }) => {
  const owner = api(request, 'admin');
  const lookup = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(lookup.status()).toBe(200);
  const items = (await lookup.json()).items as Array<{ id: string; registration_number: string }>;
  const child = items.find((item) => item.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'Un élève propriétaire réel est indispensable au test').toBeTruthy();

  const originalAmount = 125000;
  const attemptedAmount = 1;
  const create = await owner.post('/payments/invoices/', {
    student_id: child!.id,
    total_amount: originalAmount,
    notes: 'E2E FIN-IDOR validation recette isolée',
  });
  expect(create.status()).toBe(201);
  const invoiceId = (await create.json()).invoice_id as string;
  expect(invoiceId).toBeTruthy();

  const ownerInvoice = async () => {
    const response = await owner.get(`/payments/invoices/?student_id=${child!.id}`);
    expect(response.status()).toBe(200);
    const payload = await response.json();
    const invoices = (Array.isArray(payload) ? payload : payload.items ?? []) as
      Array<{ id: string; total_amount: number; paid_amount: number; status: string }>;
    const invoice = invoices.find((item) => item.id === invoiceId);
    expect(invoice, 'Facture réellement retrouvée chez le propriétaire').toBeTruthy();
    return invoice!;
  };

  const before = await ownerInvoice();
  expect(Number(before.total_amount)).toBe(originalAmount);

  const updateBody = {
    student_id: child!.id,
    total_amount: attemptedAmount,
    notes: 'E2E tentative inter-tenant refusée',
  };
  const foreign = await request.put(`${API}/payments/invoices/${invoiceId}/`, {
    headers: { Authorization: `Bearer ${tokenOf('witness')}` },
    data: updateBody,
  });
  expect(foreign.status(), 'Le témoin ne peut modifier la facture étrangère').toBe(404);

  const forged = await request.put(`${API}/payments/invoices/${invoiceId}/`, {
    headers: {
      Authorization: `Bearer ${tokenOf('witness')}`,
      'X-Tenant-ID': credentials().uls.id,
    },
    data: updateBody,
  });
  expect(forged.status(), 'Forcer X-Tenant-ID ne doit pas élargir les droits').toBe(404);

  const after = await ownerInvoice();
  expect(Number(after.total_amount)).toBe(originalAmount);
  expect(Number(after.paid_amount)).toBe(Number(before.paid_amount));
  expect(after.status).toBe(before.status);
});
