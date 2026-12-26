import { randomUUID } from 'node:crypto';
import { expect, test, type APIRequestContext } from '@playwright/test';
import { API, api, credentials, stateFile, ulsUrl } from './helpers';

test.use({ storageState: stateFile('admin') });

/** Étudiant fictif muni d'une carte, et borne de portail. */
async function studentWithCard(request: APIRequestContext) {
  const admin = api(request, 'admin');
  const mark = `${Date.now().toString(36)}${Math.floor(Math.random() * 1e4)}`;
  const registration = `E2E-CARTE-${mark}`;
  const created = await admin.post('/students/', {
    first_name: 'Awa', last_name: `Fictive-${mark}`, registration_number: registration,
    date_of_birth: '2006-03-12', gender: 'FEMALE',
  });
  expect(created.status()).toBe(201);
  const id = (await created.json()).id as string;
  const issued = await admin.post('/school-life/student-cards/issue/', { student_ids: [id] });
  expect(issued.ok()).toBeTruthy();
  const code = (await issued.json()).cards[0].card_uid as string;
  const device = await admin.post('/kiosk/devices/', { label: `Portail ${mark}` });
  expect(device.status()).toBe(201);
  const token = (await device.json()).token as string;
  const scan = (qr: string, direction = 'IN') => request.post(`${API}/kiosk/scan/`, {
    headers: { 'X-Kiosk-Token': token, 'X-Idempotency-Key': randomUUID() },
    data: { qr_payload: qr, direction },
  });
  return { admin, id, code, registration, lastName: `Fictive-${mark}`, scan };
}

test('une carte perdue cesse de fonctionner et reste dans l’historique', async ({ page, request }) => {
  const { admin, id, code, lastName, scan } = await studentWithCard(request);
  const first = await scan(code);
  expect(first.status()).toBe(200);
  expect((await first.json()).duplicate).toBe(false);
  expect((await (await scan(code)).json()).duplicate).toBe(true);

  await page.goto(ulsUrl('/admin/badges?tab=verify'));
  const verify = async (value: string) => {
    await page.getByLabel('Code du badge').fill(value);
    await page.getByRole('button', { name: 'Vérifier', exact: true }).click();
  };
  await verify(code);
  await expect(page.getByText('Badge valable')).toBeVisible();
  await expect(page.getByText(lastName)).toBeVisible();

  const lost = await admin.post(`/school-life/student-cards/${id}/lost/`, { reissue: true });
  expect(lost.ok()).toBeTruthy();
  const replacement = (await lost.json()).card_uid as string;
  expect(replacement).not.toBe(code);
  expect((await scan(code)).status()).toBe(404);
  expect((await scan(replacement, 'OUT')).status()).toBe(200);

  await verify(code);
  await expect(page.getByText('Badge déclaré perdu')).toBeVisible();
  await expect(page.getByText('Badge valable')).toHaveCount(0);

  await page.getByRole('tab', { name: 'Cartes émises' }).click();
  await page.getByRole('button', { name: 'Perdues' }).click();
  await expect(page.getByRole('row').filter({ hasText: code })).toContainText(lastName);
  await expect(page.getByRole('row').filter({ hasText: replacement })).toHaveCount(0);
});

test('un pointage de la borne se corrige avec un motif', async ({ page, request }) => {
  const { code, registration, scan } = await studentWithCard(request);
  expect((await scan(code)).status()).toBe(200);

  await page.goto(ulsUrl('/admin/badges?tab=history'));
  await page.getByPlaceholder('Rechercher par nom ou numéro...').fill(registration);
  const row = page.getByRole('row').filter({ hasText: registration });
  await expect(row).toContainText('Entrée');
  await row.getByRole('button', { name: 'Corriger' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('combobox', { name: 'Sens' }).click();
  await page.getByRole('option', { name: 'Sortie' }).click();
  const save = dialog.getByRole('button', { name: 'Enregistrer la correction' });
  await expect(save).toBeDisabled();
  await dialog.getByLabel('Motif (obligatoire)').fill('Erreur de sens');
  await save.click();
  await expect(dialog).toHaveCount(0);
  await expect(row).toContainText('Sortie');
});

test('la borne signale la perte de connexion', async ({ page, context }) => {
  const { slug } = credentials().uls;
  await page.addInitScript((key) => window.localStorage.setItem(key, 'jeton-fictif'), `schoolflow:kiosk_token:${slug}`);
  await page.goto(`/kiosk/${slug}`);
  await expect(page.getByRole('heading', { name: 'Kiosque de présence' })).toBeVisible();
  const banner = page.getByText('Hors connexion.');
  await expect(banner).toHaveCount(0);
  await context.setOffline(true);
  await expect(banner).toBeVisible();
  await context.setOffline(false);
  await expect(banner).toHaveCount(0);
});
