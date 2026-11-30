/**
 * Différences entre un brouillon et la page en ligne : l'aperçu ne montre que les sections, pas
 * l'adresse, le SEO, le menu ni les couleurs.
 */
import { useTranslation } from "react-i18next";

// Page ou brouillon, quel que soit son type exact : seuls les champs de LABELS et les sections sont lus.
export type PageContent = object;

const read = (page: PageContent, field: string): unknown => (page as Record<string, unknown>)[field];

// Mêmes champs que SNAPSHOT_FIELDS côté API (les sections sont traitées à part).
const LABELS: Record<string, string> = {
  title: "colTitle",
  slug: "changeAddress",
  page_type: "fieldType",
  template: "selectedTemplate",
  show_in_nav: "fieldShowNav",
  nav_label: "fieldNavLabel",
  meta_title: "metaTitle",
  meta_description: "metaDescription",
  primary_color: "primaryColor",
  secondary_color: "secondaryColor",
};

const normal = (value: unknown) => (value === "" || value === undefined ? null : value);
const sections = (page: PageContent): unknown[] => {
  const content = read(page, "content");
  return Array.isArray(content) ? content : [];
};

export function changedFields(live: PageContent, draft: PageContent): string[] {
  return Object.keys(LABELS).filter((field) => field in draft && normal(read(live, field)) !== normal(read(draft, field)));
}

export function sectionsChanged(live: PageContent, draft: PageContent): boolean {
  return "content" in draft && JSON.stringify(sections(live)) !== JSON.stringify(sections(draft));
}

export function PageChanges({ live, draft }: { live: PageContent; draft: PageContent }) {
  const { t } = useTranslation();
  const show = (value: unknown) => {
    if (typeof value === "boolean") return t(value ? "publicPages.yes" : "publicPages.changeNo");
    return normal(value) === null ? t("publicPages.changeEmpty") : String(value);
  };
  const fields = changedFields(live, draft);
  const content = sectionsChanged(live, draft);
  return (
    <section aria-label={t("publicPages.changesTitle")} className="rounded-lg border p-3 text-sm space-y-2">
      <p className="font-medium">{t("publicPages.changesTitle")}</p>
      {fields.length === 0 && !content && <p>{t("publicPages.changesNone")}</p>}
      <dl className="space-y-2">
        {fields.map((field) => (
          <div key={field}>
            <dt className="font-medium">{t(`publicPages.${LABELS[field]}`)}</dt>
            <dd className="break-words">
              <del className="text-muted-foreground">{show(read(live, field))}</del> → <ins className="no-underline">{show(read(draft, field))}</ins>
            </dd>
          </div>
        ))}
        {content && (
          <div>
            <dt className="font-medium">{t("publicPages.changeSections")}</dt>
            <dd>{sections(live).length} → {sections(draft).length}</dd>
          </div>
        )}
      </dl>
    </section>
  );
}
