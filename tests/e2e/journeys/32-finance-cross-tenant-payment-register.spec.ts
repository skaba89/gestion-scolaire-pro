import { expect, test } from '@playwright/test';
import { API, api, credentials, tokenOf } from './helpers';

/**
 * FIN-REGISTER-IDOR : tests de non-régression sur PostgreSQL 16/RLS réels
 * (établissements synthétiques). Paiement CASH fictif, jamais de passerelle.
 */
/**
 * Les parcours Playwright partagent le même IP et le endpoint financier est
 * limité à 10 appels/minute en CI. Un 429 ne prouve PAS l'isolation tenant.
 * Attendre uniquement la fin du quota, puis EXIGER le véritable 404 de l'API.
 * Boucle bornée : une saturation prolongée échoue explicitement.
 */
async function withoutSharedRateLimit(call: () => Promise<{ status(): number }>) {
  const started = Date.now();
  while (true) {
    const response = await call();
    if (response.status() !== 429) return response;
    if (Date.now() - started > 85_000) {
      throw new Error('FIN-REGISTER-IDOR: quota 429 encore actif après 85s; isolation non vérifiée');
    }
    await new Promise((resolve) => setTimeout(resolve, 2_500));
  }
}

test('un autre établissement ne peut enregistrer de paiement sur une facture étrangère', async ({ request }) => {
  test.setTimeout(210_000);
  const owner = api(request, 'admin');
  const studentsResp = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(studentsResp.status()).toBe(200);
  const students = (await studentsResp.json()).items as Array<{ id: string; registration_number: string }>;
  const child = students.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'élève synthétique requis').toBeTruthy();

  const created = await owner.post('/payments/invoices/', {
    student_id: child!.id,
    total_amount: 250000,
    notes: 'E2E FIN-REGISTER-IDOR facture synthétique',
  });
  expect(created.status()).toBe(201);
  const invoiceId = (await created.json()).invoice_id as string;
  expect(invoiceId).toBeTruthy();

  const forgedReference = `E2E-IDOR-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const body = { invoice_id: invoiceId, amount: 125000, method: 'CASH', reference: forgedReference };
  const foreign = await withoutSharedRateLimit(() => api(request, 'witness').post('/payments/register/', body));
  expect(foreign.status(), 'le témoin ne peut encaisser la facture étrangère').toBe(404);

  const forced = await withoutSharedRateLimit(() => request.post(`${API}/payments/register/`, {
    headers: {
      Authorization: `Bearer ${tokenOf('witness')}`,
      'X-Tenant-ID': credentials().uls.id,
    },
    data: body,
  }));
  expect(forced.status(), 'en-tête X-Tenant-ID forgé doit être ignoré').toBe(404);

  const invoicesResp = await owner.get(`/payments/invoices/?student_id=${child!.id}&page_size=100`);
  expect(invoicesResp.status()).toBe(200);
  const invoicePayload = await invoicesResp.json();
  const invoices = (Array.isArray(invoicePayload) ? invoicePayload : invoicePayload.items ?? []) as
    Array<{ id: string; paid_amount: number; status: string }>;
  const invoice = invoices.find((i) => i.id === invoiceId);
  expect(invoice).toBeTruthy();
  expect(Number(invoice!.paid_amount), 'aucun encaissement étranger').toBe(0);
  expect(invoice!.status).toBe('PENDING');

  const paymentsResp = await owner.get(`/payments/payments/?student_id=${child!.id}&page_size=100`);
  expect(paymentsResp.status()).toBe(200);
  const paymentPayload = await paymentsResp.json();
  const payments = (Array.isArray(paymentPayload) ? paymentPayload : paymentPayload.items ?? []) as
    Array<{ reference: string }>;
  expect(payments.filter((p) => p.reference === forgedReference)).toHaveLength(0);
});
