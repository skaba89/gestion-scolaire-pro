import { expect, test } from '@playwright/test';
import { api } from './helpers';

/**
 * FIN-DUP-REF — un même numéro de reçu ne peut créditer deux factures.
 * Test PostgreSQL réel en CI, établissement et règlements synthétiques.
 * Ne teste pas les flux des opérateurs Mobile Money en ligne.
 */
test('référence de paiement dupliquée : 409 et aucun crédit de la seconde facture', async ({ request }) => {
  const owner = api(request, 'admin');
  const lookup = await owner.get('/students/?search=E2E-ROLE-ETU');
  expect(lookup.status()).toBe(200);
  const children = (await lookup.json()).items as Array<{ id: string; registration_number: string }>;
  const child = children.find((s) => s.registration_number === 'E2E-ROLE-ETU');
  expect(child, 'élève synthétique requis pour un contrôle positif').toBeTruthy();

  const createInvoice = async (label: string): Promise<string> => {
    const response = await owner.post('/payments/invoices/', {
      student_id: child!.id,
      total_amount: 180000,
      notes: `FIN-DUP-REF ${label}`,
    });
    expect(response.status()).toBe(201);
    const id = (await response.json()).invoice_id as string;
    expect(id).toBeTruthy();
    return id;
  };

  const firstInvoice = await createInvoice('A');
  const secondInvoice = await createInvoice('B');
  expect(secondInvoice).not.toBe(firstInvoice);
  const reference = `E2E-UNIQUE-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

  const registered = await owner.post('/payments/register/', {
    invoice_id: firstInvoice, amount: 80000, method: 'CASH', reference,
  });
  expect(registered.status()).toBe(201);

  const repeated = await owner.post('/payments/register/', {
    invoice_id: secondInvoice, amount: 80000, method: 'CASH', reference,
  });
  expect(repeated.status(), 'Une référence de reçu doit être unique').toBe(409);

  const invoicesResponse = await owner.get(`/payments/invoices/?student_id=${child!.id}&page_size=100`);
  expect(invoicesResponse.status()).toBe(200);
  const payload = await invoicesResponse.json();
  const invoices = (Array.isArray(payload) ? payload : payload.items ?? []) as
    Array<{ id: string; paid_amount: number; status: string }>;
  const invoiceA = invoices.find((i) => i.id === firstInvoice);
  const invoiceB = invoices.find((i) => i.id === secondInvoice);
  expect(invoiceA).toBeTruthy();
  expect(invoiceB).toBeTruthy();
  expect(Number(invoiceA!.paid_amount)).toBe(80000);
  expect(invoiceA!.status).toBe('PARTIAL');
  expect(Number(invoiceB!.paid_amount), 'Une erreur de doublon ne doit rien créditer').toBe(0);
  expect(invoiceB!.status).toBe('PENDING');

  const paymentsResponse = await owner.get(`/payments/payments/?student_id=${child!.id}&page_size=100`);
  expect(paymentsResponse.status()).toBe(200);
  const paymentsPayload = await paymentsResponse.json();
  const payments = (Array.isArray(paymentsPayload) ? paymentsPayload : paymentsPayload.items ?? []) as
    Array<{ reference: string; invoice_id: string }>;
  expect(payments.filter((payment) => payment.reference === reference)).toHaveLength(1);
});
