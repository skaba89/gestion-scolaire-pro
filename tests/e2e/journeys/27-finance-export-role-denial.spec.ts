import { expect, test } from '@playwright/test';
import { API, api, tokenOf } from './helpers';

/**
 * Qualification RBAC financière sur stack CI réelle PostgreSQL/RLS.
 * Contrôle négatif enseignant (aucune sortie de données financières).
 * Les comptes sont synthétiques, sans accès à la production.
 */
test('FIN-RBAC — un enseignant ne peut pas exporter les paiements ou factures', async ({ request }) => {
  const owner = api(request, 'admin');
  const positive = await owner.get('/payments/export/');
  expect(positive.status()).toBe(200);
  expect(positive.headers()['content-type']).toContain('text/csv');

  const headers = { Authorization: `Bearer ${tokenOf('teacher')}` };
  const teacherExport = await request.get(`${API}/payments/export/`, { headers });
  expect(teacherExport.status(), 'Export financier réservé aux rôles autorisés').toBe(403);
  expect(teacherExport.headers()['content-type'] ?? '').not.toContain('text/csv');

  const teacherPayments = await request.get(`${API}/payments/payments/`, { headers });
  expect(teacherPayments.status(), 'Liste des encaissements inaccessible à un enseignant').toBe(403);

  const teacherInvoices = await request.get(`${API}/payments/invoices/`, { headers });
  expect(teacherInvoices.status(), 'Liste des factures inaccessible à un enseignant').toBe(403);
});
