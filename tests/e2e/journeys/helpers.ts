import fs from 'node:fs';
import path from 'node:path';
import type { APIRequestContext, Page } from '@playwright/test';

export type Account = { email: string; password: string };
/** Comptes de recette de l'Université La Source (scripts/ci/seed_e2e.py). */
export const ULS_ROLES = [
  'admin', 'teacher', 'director', 'secretary', 'accountant',
  'department_head', 'student', 'parent', 'alumni',
] as const;
export type UlsRole = (typeof ULS_ROLES)[number];
export type Credentials = {
  uls: { id: string; slug: string } & Record<UlsRole, Account>;
  witness: { id: string; slug: string; admin: Account };
  platform: { admin: Account };
};
export type Role = UlsRole | 'witness' | 'platform';

export const API = `${process.env.E2E_API_ORIGIN ?? 'http://localhost:8000'}/api/v1`;
export const AUTH_DIR = path.resolve('test-results/.auth-journeys');

export function credentials(): Credentials {
  const file = process.env.E2E_CREDENTIALS_FILE;
  if (!file) throw new Error('E2E_CREDENTIALS_FILE manquant (comptes créés par scripts/ci/seed_e2e.py).');
  return JSON.parse(fs.readFileSync(file, 'utf8')) as Credentials;
}

export function account(role: Role): { slug: string | null; account: Account } {
  const c = credentials();
  if (role === 'platform') return { slug: null, account: c.platform.admin };
  if (role === 'witness') return { slug: c.witness.slug, account: c.witness.admin };
  return { slug: c.uls.slug, account: c.uls[role] };
}

export const stateFile = (role: Role) => path.join(AUTH_DIR, `${role}.json`);

/** Jeton d'accès de la session enregistrée (localStorage du frontend). */
export function tokenOf(role: Role): string {
  const state = JSON.parse(fs.readFileSync(stateFile(role), 'utf8'));
  for (const origin of state.origins ?? []) {
    const item = (origin.localStorage ?? []).find((i: { name: string }) => i.name === 'schoolflow:access_token');
    if (item) return item.value;
  }
  throw new Error(`Aucun jeton dans la session ${role}`);
}

export function api(request: APIRequestContext, role: Role) {
  const headers = { Authorization: `Bearer ${tokenOf(role)}` };
  return {
    get: (url: string) => request.get(`${API}${url}`, { headers }),
    post: (url: string, data: unknown) => request.post(`${API}${url}`, { headers, data }),
    put: (url: string, data: unknown) => request.put(`${API}${url}`, { headers, data }),
    patch: (url: string, data: unknown) => request.patch(`${API}${url}`, { headers, data }),
    delete: (url: string) => request.delete(`${API}${url}`, { headers }),
  };
}

/** URL d'une page de l'établissement Université La Source. */
export const ulsUrl = (p: string) => `/${credentials().uls.slug}${p}`;

/** Connexion par l'interface, comme un utilisateur réel. */
export async function loginThroughUi(page: Page, role: Role): Promise<void> {
  const { slug, account: acc } = account(role);
  // La visite guidée d'accueil (OnboardingTour) s'affiche 1 s après le premier
  // tableau de bord tant que « onboarding-completed » est absent du stockage
  // local. Son voile plein écran intercepte alors les clics du menu : selon la
  // vitesse de la machine, le parcours clique avant ou après son apparition.
  // On la marque terminée, comme le ferait l'utilisateur en la fermant ; la
  // clé est conservée dans les sessions enregistrées (storageState).
  await page.addInitScript(() => window.localStorage.setItem('onboarding-completed', 'true'));
  const loginPath = slug ? `/${slug}/login` : '/auth';
  await page.goto(loginPath);
  await page.locator('#email').fill(acc.email);
  await page.locator('#password').fill(acc.password);
  await page.getByRole('button', { name: 'Se connecter' }).click();
  await page.waitForURL((url) => url.pathname !== loginPath, { timeout: 30_000 });
  await page.waitForLoadState('networkidle');
}

/**
 * Adresses de toutes les pages atteignables par le menu d'un portail : entrées du menu latéral
 * (groupes repliables compris) puis, pour chaque rubrique, ses onglets et ses listes déroulantes.
 */
export async function collectMenuLinks(page: Page): Promise<string[]> {
  const found = new Set<string>();
  const collect = async (selector: string) => {
    const hrefs = await page.locator(selector).evaluateAll((links) =>
      links.map((a) => (a.getAttribute('href') ?? '').split(/[?#]/)[0]));
    for (const href of hrefs) if (href) found.add(href);
    return hrefs;
  };
  await collect('aside a[href], nav a[href]');
  const groups = page.locator('aside nav button[aria-expanded]');
  for (let i = 0; i < await groups.count(); i++) {
    if ((await groups.nth(i).getAttribute('aria-expanded')) === 'false') {
      await groups.nth(i).click({ timeout: 3_000 }).catch(() => undefined);
    }
    await collect('aside a[href], nav a[href]');
  }
  // Première page de chaque rubrique : lien direct, ou premier lien de la liste qu'ouvre son bouton
  // (menu déplié). Repli sur tous les liens pour les portails sans rubriques.
  const areaStarts = await page.locator('aside nav [data-nav-area]').evaluateAll((entries) =>
    entries.map((entry) => {
      const link = entry instanceof HTMLAnchorElement
        ? entry
        : document.getElementById(entry.getAttribute('aria-controls') ?? '')?.querySelector('a[href]');
      return (link?.getAttribute('href') ?? '').split(/[?#]/)[0];
    }).filter(Boolean));
  for (const area of new Set(areaStarts.length ? areaStarts : await collect('aside nav a[href]'))) {
    await page.evaluate((target) => {
      window.history.pushState({}, '', target);
      window.dispatchEvent(new PopStateEvent('popstate'));
    }, area);
    // La page précédente reste affichée, avec ses onglets, tant que la nouvelle se charge : lire les
    // onglets après un délai fixe en perdait sur une machine lente.
    await page.locator(`aside nav a[aria-current="page"][href="${area}"]`).first()
      .waitFor({ state: 'attached', timeout: 20_000 });
    await collect('main nav a[href]');
    const lists = page.locator('main nav button[aria-haspopup="menu"]');
    for (let i = 0; i < await lists.count(); i++) {
      await lists.nth(i).click({ timeout: 3_000 });
      await page.getByRole('menu').waitFor({ timeout: 3_000 });
      await collect('[role="menu"] a[href]');
      await page.keyboard.press('Escape');
      await page.getByRole('menu').waitFor({ state: 'hidden', timeout: 3_000 });
    }
  }
  return [...found];
}

/**
 * Ouvre une rubrique du menu d'administration sur sa première page : lien direct, ou bouton qui
 * déplie la liste de ses pages.
 */
export async function openMenuArea(page: Page, name: RegExp): Promise<void> {
  const menu = page.locator('aside nav');
  const link = menu.locator('a[data-nav-area]').filter({ hasText: name });
  if (await link.count()) {
    await link.first().click();
    return;
  }
  const button = menu.getByRole('button', { name });
  if ((await button.getAttribute('aria-expanded')) === 'false') await button.click();
  await page.locator(`#${await button.getAttribute('aria-controls')} a[href]`).first().click();
}
