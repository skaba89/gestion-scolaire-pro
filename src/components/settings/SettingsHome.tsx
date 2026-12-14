import { useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { ArrowRight, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SETTINGS_GROUPS, SETUP_STEPS, matchesSearch, type SettingsSectionId } from "@/lib/settings-sections";

const linkTo = (id: SettingsSectionId) => ({ search: `?section=${id}` });

/** Accueil des paramètres : tous les réglages rangés par groupe, avec une recherche. */
export const SettingsHome = ({ tenantName }: { tenantName?: string }) => {
  const { t } = useTranslation();
  const [query, setQuery] = useState("");

  const groups = SETTINGS_GROUPS.map((group) => {
    const title = t(`settingsHub.groups.${group.id}`);
    const sections = group.sections
      .map((id) => ({
        id,
        label: t(`settingsHub.sections.${id}.label`),
        hint: t(`settingsHub.sections.${id}.hint`),
      }))
      .filter((section) => matchesSearch(`${title} ${section.label} ${section.hint}`, query));
    return { id: group.id, title, sections };
  }).filter((group) => group.sections.length > 0);

  const searching = query.trim() !== "";

  return (
    <div className="space-y-8">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold text-foreground">{t("settings.title")}</h1>
          {tenantName && <p className="text-muted-foreground">{tenantName}</p>}
        </div>
        <div className="relative sm:w-72">
          <Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
          <Input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            aria-label={t("settingsHub.search")}
            placeholder={t("settingsHub.search")}
            className="h-11 bg-card ps-10"
          />
        </div>
      </div>

      {groups.length === 0 ? (
        <div role="status" className="space-y-3 border-t-2 border-foreground pt-5">
          <p>{t("settingsHub.noResult", { query: query.trim() })}</p>
          <Button variant="outline" onClick={() => setQuery("")}>{t("settingsHub.showAll")}</Button>
        </div>
      ) : (
        <div className="gap-10 md:columns-2 xl:columns-3">
          {groups.map((group) => (
            <section key={group.id} aria-labelledby={`settings-${group.id}`} className="mb-8 break-inside-avoid">
              <h2 id={`settings-${group.id}`} className="border-b-2 border-foreground pb-2.5 font-display text-lg font-semibold">
                {group.title}
              </h2>
              <ul>
                {group.sections.map((section) => (
                  <li key={section.id} className="border-b border-border">
                    <Link
                      to={linkTo(section.id)}
                      aria-label={section.label}
                      aria-describedby={`settings-hint-${section.id}`}
                      className="group flex min-h-14 items-center justify-between gap-3 py-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <span>
                        <span className="block font-semibold text-foreground group-hover:underline">{section.label}</span>
                        <span id={`settings-hint-${section.id}`} className="block text-sm text-muted-foreground">
                          {section.hint}
                        </span>
                      </span>
                      <ArrowRight className="h-4 w-4 shrink-0 text-accent rtl:rotate-180" aria-hidden="true" />
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}

      {!searching && (
        <section aria-labelledby="settings-setup" className="rounded-xl bg-muted/50 p-5">
          <h2 id="settings-setup" className="font-display text-lg font-semibold">{t("settingsHub.setupTitle")}</h2>
          <p className="text-sm text-muted-foreground">{t("settingsHub.setupHint")}</p>
          <ol className="mt-3 flex flex-wrap gap-x-6 gap-y-1">
            {SETUP_STEPS.map((id, index) => (
              <li key={id}>
                <Link to={linkTo(id)} className="inline-flex min-h-10 items-center gap-1.5 text-sm font-medium underline underline-offset-4">
                  {index + 1}. {t(`settingsHub.sections.${id}.label`)}
                </Link>
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
};
