import { expect, test, type Page } from '@playwright/test';
import { stateFile, ulsUrl } from './helpers';

/**
 * Parcours 34 — espace administration sur téléphone (FINAL99 V2-019).
 *
 * La coque d'administration masque tout débordement horizontal
 * (overflow-x: hidden) : un en-tête ou une barre d'onglets trop large n'est
 * pas défilable, il est rogné, et ses boutons deviennent inatteignables
 * (« Nouvel événement » coupé en « Nouve », « Suivant » hors écran).
 *
 * En 390x844, chaque page listée ne doit montrer aucun élément visible
 * (texte, bouton, champ) qui dépasse le bord droit de l'écran, sauf s'il
 * se trouve dans un conteneur prévu pour défiler (overflow-x auto/scroll,
 * par exemple un tableau large).
 */

const PAGES = [
  '/admin/academic-years', '/admin/accounting-exports', '/admin/ai-insights', '/admin/analytics',
  '/admin/announcements', '/admin/calendar', '/admin/clubs', '/admin/documentation',
  '/admin/events', '/admin/gamification', '/admin/hr', '/admin/inventory',
  '/admin/levels', '/admin/profile', '/admin/subjects', '/admin/university-guide',
];

async function clipped(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const vw = window.innerWidth;
    const out: string[] = [];
    for (const el of Array.from(document.querySelectorAll<HTMLElement>('main *'))) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0 || r.right <= vw + 1 || r.left >= vw) continue;
      const ownText = Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent?.trim());
      const control = ['INPUT', 'SELECT', 'BUTTON', 'TEXTAREA', 'IMG'].includes(el.tagName);
      if (!ownText && !control) continue;
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.opacity === '0' || cs.pointerEvents === 'none') continue;
      let a = el.parentElement;
      let scrollable = false;
      while (a && a !== document.body) {
        const o = getComputedStyle(a).overflowX;
        if (o === 'auto' || o === 'scroll') { scrollable = true; break; }
        a = a.parentElement;
      }
      if (scrollable) continue;
      out.push(`<${el.tagName.toLowerCase()}> « ${(el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 40)} » dépasse de ${Math.round(r.right - vw)} px`);
    }
    return out;
  });
}

test.use({ storageState: stateFile('admin'), viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });

test('admin : aucune action ni texte rogné en 390 px', async ({ page }) => {
  test.setTimeout(PAGES.length * 30_000);
  const defects: Record<string, string[]> = {};
  for (const href of PAGES) {
    await page.goto(ulsUrl(href));
    await page.waitForLoadState('networkidle', { timeout: 15_000 }).catch(() => undefined);
    await page.waitForTimeout(500);
    const found = await clipped(page);
    if (found.length) defects[href] = found.slice(0, 5);
  }
  expect(defects).toEqual({});
});
