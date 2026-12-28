import { expect, test } from '@playwright/test';
import { api, credentials, stateFile } from './helpers';

/**
 * Parcours 36 — page « Capacités et services » du super administrateur.
 * Vrai navigateur, vraie API sous RLS. Agit sur l'établissement témoin et remet ses réglages en fin de parcours.
 */
test.use({ storageState: stateFile('platform') });

const capacityUrl = () => `/platform/tenants/${credentials().witness.id}/capacity/`;

test.afterEach(async ({ request }) => {
  const plan = { custom: false };
  const reset = await api(request, 'platform').patch(capacityUrl(), {
    limits: { max_students: plan, max_teachers: plan, max_staff: plan, max_ai_requests: plan }, ai_enabled: true,
  });
  expect(reset.status()).toBe(200);
});

test('le super administrateur règle les limites et coupe l\'IA d\'une école', async ({ page, request }) => {
  await page.goto('/super-admin');
  await page.getByRole('row').filter({ hasText: 'Établissement témoin E2E' }).getByTitle('Capacités et services').click();
  await expect(page.getByRole('heading', { name: 'Capacités et services' })).toBeVisible();
  await expect(page.getByText(/Établissement témoin E2E ·/)).toBeVisible();

  const save = page.getByRole('button', { name: 'Enregistrer' });
  await expect(save).toBeDisabled();
  await page.getByLabel('Élèves', { exact: true }).click();
  await page.getByRole('option', { name: "Limite propre à l'école" }).click();
  await page.getByLabel('Nouvelle limite : Élèves').fill('700');
  await page.getByLabel("Autoriser l'assistant IA pour cette école").click();
  await save.click();
  await expect(page.getByText('Capacités mises à jour.')).toBeVisible();
  await expect(page.getByText(/^Utilisé : \d+ \/ 700$/)).toBeVisible();
  await page.screenshot({ path: 'e2e-screens/capacites-bureau.png', fullPage: true });

  await page.reload(); // la valeur vient du serveur, pas de l'écran
  await expect(page.getByLabel('Nouvelle limite : Élèves')).toHaveValue('700');
  await expect(page.getByLabel("Autoriser l'assistant IA pour cette école")).not.toBeChecked();
  const refused = await api(request, 'witness').post('/ai/chat', { message: 'Bonjour' });
  expect([402, 403]).toContain(refused.status()); // 402 si l'offre du témoin n'ouvre pas l'IA

  await page.getByRole('button', { name: 'Revenir aux limites du forfait' }).click();
  // Le champ disparaît dès le choix, avant l'enregistrement : attendre la réponse du serveur.
  const saved = page.waitForResponse((r) => r.request().method() === 'PATCH' && r.url().endsWith(capacityUrl()));
  await save.click();
  expect((await saved).status()).toBe(200);
  await expect(page.getByLabel('Nouvelle limite : Élèves')).toHaveCount(0);
  const data = await (await api(request, 'platform').get(capacityUrl())).json();
  expect(data.limits.max_students.custom).toBe(false);
});

test('la page tient sur un téléphone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/super-admin/tenants/${credentials().witness.id}/capacity`);
  await expect(page.getByText('État des services')).toBeVisible();
  const overflow = await page.evaluate(() =>
    Array.from(document.querySelectorAll<HTMLElement>('main button, main input, main p, main h1, main span'))
      .filter((el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().right > window.innerWidth + 1)
      .map((el) => el.innerText || el.tagName));
  await page.screenshot({ path: 'e2e-screens/capacites-telephone.png', fullPage: true });
  expect(overflow).toEqual([]);
});

test('un administrateur d\'école n\'y a pas accès', async ({ request }) => {
  const witness = api(request, 'witness');
  expect((await witness.get(capacityUrl())).status()).toBe(403);
  expect((await witness.patch(capacityUrl(), { ai_enabled: true })).status()).toBe(403);
});
