import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/**
 * Qualification institutionnelle — scénario inter-établissements financier.
 *
 * Stack réelle PostgreSQL + RLS, comptes synthétiques de seed_e2e.py.
 * Aucun fournisseur externe contacté : facture sans paiement effectif.
 * Une école témoin ne peut consulter la facture ni la liste des factures
 * d'un étudiant appartenant à l'école ULS, même avec X-Tenant-ID forcé.
 */
test('un établissement témoin ne peut récupérer les factures d’un élève d’une autre école', async ({ request }) => {
  const admin = api(request, 'admin');
  const witness = api(request, 'witness');

  const studentsResp = await admin.get('/students/?search=E2E-ROLE-ETU');
  expect(studentsResp.status()).toBe(200);
  const students = (await studentsResp.json()).items as Array<{ id: string; registration_number: string }>;
  const child = students.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'élève fictif présent pour éviter un faux succès RLS').toBeTruthy();

  const created = await admin.post('/payments/invoices/', {
    student_id: child!.id,
    total_amount: 125000,
    notes: 'E2E contrôle isolation financière institutionnelle',
  });
  expect(created.status()).toBe(201);
  const invoiceId = (await created.json()).invoice_id as string;
  expect(invoiceId).toBeTruthy();

  // Contrôle positif : l'école propriétaire retrouve vraiment sa facture.
  const ownerList = await admin.get(`/payments/invoices/?student_id=${child!.id}`);
  expect(ownerList.status()).toBe(200);
  const ownerPayload = await ownerList.json();
  const owned = Array.isArray(ownerPayload) ? ownerPayload : (ownerPayload.items ?? []);
  expect(owned.some((inv: { id: string }) => inv.id === invoiceId)).toBe(true);

  // Contrôle négatif réel : réponse 403/404 ou liste filtrée sans la facture.
  const foreignList = await witness.get(`/payments/invoices/?student_id=${child!.id}`);
  expect([200, 403, 404]).toContain(foreignList.status());
  if (foreignList.status() === 200) {
    const payload = await foreignList.json();
    const items = Array.isArray(payload) ? payload : (payload.items ?? []);
    expect(items.some((inv: { id: string }) => inv.id === invoiceId)).toBe(false);
  }

  // Un header client prétendant être le tenant A ne doit pas changer le résultat.
  const forced = await request.get(
    `${API}/payments/invoices/?student_id=${child!.id}`,
    {
      headers: {
        Authorization: `Bearer ${tokenOf('witness')}`,
        'X-Tenant-ID': credentials().uls.id,
      },
    },
  );
  expect([200, 403, 404]).toContain(forced.status());
  if (forced.status() === 200) {
    const payload = await forced.json();
    const items = Array.isArray(payload) ? payload : (payload.items ?? []);
    expect(items.some((inv: { id: string }) => inv.id === invoiceId)).toBe(false);
  }

  // Aucun accès direct à une ressource d'un autre établissement.
  const foreignDetail = await witness.get(`/payments/invoices/${invoiceId}/`);
  expect([403, 404, 405]).toContain(foreignDetail.status());
});
