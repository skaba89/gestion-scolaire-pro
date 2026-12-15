import { expect, test } from '@playwright/test';
import { api, openMenuArea, stateFile, ulsUrl } from './helpers';

/**
 * Navigation + genuine UI/browser workflow on CI's seeded PostgreSQL stack.
 * This fails if the page is removed from AdminRoutes or the sidebar,
 * even when the API itself remains healthy.
 */
test.describe.serial('Alertes précoces — direction scolaire', () => {
  test.use({ storageState: stateFile('admin') });

  test('le menu ouvre la page et une alerte peut être créée, prise en charge et résolue', async ({ page, request }) => {
    // Parcours le plus long du fichier (navigation + création + 2 mutations).
    // Sous charge partagée (runner CI), le rendu/hydratation de la SPA et
    // les allers-retours réseau peuvent à eux seuls approcher les 60 s par
    // défaut avant même la création de l'alerte — confirmé en reproduisant
    // ce dépassement localement sous contention CPU (timeout exact à la
    // même ligne qu'en CI, dans openMenuArea). Le reste de la suite garde
    // le budget par défaut.
    test.setTimeout(120_000);
    const marker = `E2E-ALERTE-${Date.now().toString(36)}`;
    const studentsResponse = await api(request, 'admin').get('/students/?page_size=10');
    expect(studentsResponse.status()).toBe(200);
    const students = await studentsResponse.json();
    expect(students.items.length).toBeGreaterThan(0);
    const student = students.items[0] as {
      id: string; first_name: string; last_name: string; registration_number: string;
    };

    await page.goto(ulsUrl('/admin'));
    // Menu « Étudiants », puis liste « Vie étudiante » parmi ses onglets.
    await openMenuArea(page, /^(Étudiants|Élèves)$/);
    await page.locator('main nav').getByRole('button', { name: /Vie Étudiante|Vie scolaire/i }).click();
    const link = page.getByRole('menuitem', { name: 'Alertes précoces' });
    await expect(link).toBeVisible();
    const summaryLoaded = page.waitForResponse(resp =>
      resp.url().includes('/school-life/early-warnings/summary/') &&
      resp.request().method() === 'GET' && resp.status() === 200
    );
    const newPageLoaded = page.waitForResponse(resp =>
      resp.url().includes('/school-life/early-warnings/paginated/') &&
      resp.url().includes('status=new') && resp.status() === 200
    );
    await link.click();
    const summaryResponse = await summaryLoaded;
    const summary = await summaryResponse.json();
    expect(summary.new + summary.processing + summary.closed).toBe(summary.total);
    await newPageLoaded;
    await expect(page.getByRole('tab', { name: `Nouvelles alertes : ${summary.new}`, exact: true })).toBeVisible();
    await expect(page.getByRole('tab', { name: `Alertes en cours : ${summary.processing}`, exact: true })).toBeVisible();
    await expect(page.getByRole('tab', { name: `Alertes clôturées : ${summary.closed}`, exact: true })).toBeVisible();
    await expect(page).toHaveURL(/\/admin\/early-warnings$/);
    await expect(page.getByRole('button', { name: 'Créer une alerte' })).toBeVisible();

    await page.getByRole('button', { name: 'Créer une alerte' }).click();
    const form = page.getByRole('dialog');
    await form.getByLabel('Élève concerné').fill(student.registration_number);
    await form.getByRole('button', { name: new RegExp(student.registration_number) }).click();
    await form.getByLabel('Titre').fill(marker);
    await form.getByLabel('Description').fill('Suivi individualisé requis');
    const created = page.waitForResponse(resp =>
      resp.url().endsWith('/school-life/early-warnings/') && resp.request().method() === 'POST'
    );
    await form.getByRole('button', { name: "Créer l'alerte" }).click();
    expect((await created).status()).toBe(201);
    await expect(form).toBeHidden();

    // Use the alert title to scope the mutation button to the correct card.
    const title = page.getByText(marker, { exact: true });
    await expect(title).toBeVisible();
    const card = title.locator('xpath=ancestor::*[contains(@class,"border")][1]');
    const acknowledged = page.waitForResponse(resp =>
      /\/school-life\/early-warnings\/[0-9a-f-]+\/$/.test(resp.url()) &&
      resp.request().method() === 'PUT'
    );
    await card.getByRole('button').first().click();
    expect((await acknowledged).status()).toBe(200);

    await page.getByRole('tab').nth(1).click();
    const processingTitle = page.getByText(marker, { exact: true });
    await expect(processingTitle).toBeVisible();
    const processingCard = processingTitle.locator('xpath=ancestor::*[contains(@class,"border")][1]');
    await processingCard.getByRole('button').click();
    const resolution = page.getByRole('dialog');
    const confirm = resolution.getByRole('button', { name: /confirmer|résoudre|terminer/i });
    await expect(confirm).toBeDisabled();
    await resolution.getByRole('textbox').fill('Entretien avec la famille réalisé');
    await expect(confirm).toBeEnabled();
    const resolved = page.waitForResponse(resp =>
      /\/school-life\/early-warnings\/[0-9a-f-]+\/$/.test(resp.url()) &&
      resp.request().method() === 'PUT'
    );
    await confirm.click();
    expect((await resolved).status()).toBe(200);
    const records = await api(request, 'admin').get('/school-life/early-warnings/');
    expect(records.status()).toBe(200);
    const persisted = (await records.json()).find((w: { title: string }) => w.title === marker);
    expect(persisted).toMatchObject({
      status: 'resolved', resolution_notes: 'Entretien avec la famille réalisé',
      student_id: student.id,
    });
  });
});

test.describe('Alertes précoces — contrôle des rôles', () => {
  test.use({ storageState: stateFile('teacher') });
  test("l'enseignant ne voit pas le lien de gestion des alertes", async ({ page, request }) => {
    await page.goto(ulsUrl('/teacher'));
    await expect(page.getByRole('link', { name: 'Alertes précoces' })).toHaveCount(0);
    const resp = await api(request, 'teacher').get('/school-life/early-warnings/');
    expect(resp.status()).toBe(403);
    const summaryDenied = await api(request, 'teacher').get('/school-life/early-warnings/summary/');
    expect(summaryDenied.status()).toBe(403);
    const paginatedDenied = await api(request, 'teacher').get('/school-life/early-warnings/paginated/?group=processing');
    expect(paginatedDenied.status()).toBe(403);
  });
});
