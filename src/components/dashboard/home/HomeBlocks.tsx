import { ArrowRight, type LucideIcon } from "lucide-react";
import { useId, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { cn } from "@/lib/utils";

/** Briques communes aux tableaux de bord : peu de cadres, les chiffres et les actions d'abord. */

export function HomeHeader({ title, subtitle, children }: { title: string; subtitle: string; children?: ReactNode }) {
  // Bandeau d'accueil (style de la production) : fond nuit en dégradé, texte blanc, actions à droite.
  return (
    <div className="home-hero relative overflow-hidden rounded-2xl p-6 text-white shadow-lg sm:p-8">
      <div aria-hidden="true" className="pointer-events-none absolute -end-16 -top-20 h-56 w-56 rounded-full bg-white/10" />
      <div aria-hidden="true" className="pointer-events-none absolute -bottom-24 end-24 h-44 w-44 rounded-full bg-white/5" />
      <div className="relative flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-white/80 first-letter:uppercase">{subtitle}</p>
        </div>
        {/* Les boutons gardent les couleurs de la page : texte foncé sur fond clair. */}
        {children && <div className="flex flex-wrap gap-3 text-foreground">{children}</div>}
      </div>
    </div>
  );
}

interface HomeSectionProps {
  title: string;
  link?: { href: string; label: string };
  children: ReactNode;
  className?: string;
}

export function HomeSection({ title, link, children, className }: HomeSectionProps) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={cn("min-w-0 rounded-xl border border-border bg-card p-5 shadow-sm", className)}>
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 id={id} className="font-display text-lg font-bold">{title}</h2>
        {link && (
          <Link to={link.href} className="shrink-0 text-sm font-semibold text-accent underline underline-offset-4">
            {link.label}
          </Link>
        )}
      </div>
      {children}
    </section>
  );
}

export interface TodoItem {
  id: string;
  count: number | string;
  label: string;
  detail: string;
  action: string;
  href: string;
}

/** « À traiter aujourd'hui » : uniquement ce qui attend une action. */
export function TodoPanel({ title, empty, items }: { title: string; empty: string; items: TodoItem[] }) {
  const id = useId();
  if (items.length === 0) {
    return (
      <section aria-labelledby={id} className="rounded-xl bg-muted p-5">
        <h2 id={id} className="font-display text-lg font-bold">{title}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{empty}</p>
      </section>
    );
  }
  return (
    <section aria-labelledby={id} className="rounded-xl bg-warning/15 p-5 sm:px-6">
      <h2 id={id} className="pb-3 font-display text-lg font-bold">{title}</h2>
      <ul>
        {items.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-warning/50 py-3 last:pb-0">
            <span className="min-w-10 font-display text-2xl font-bold tabular-nums">{item.count}</span>
            <div className="min-w-0 flex-1 basis-48">
              <p className="font-semibold">{item.label}</p>
              <p className="text-sm text-foreground/75">{item.detail}</p>
            </div>
            <Link to={item.href} className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold underline underline-offset-4">
              {item.action}
              <ArrowRight className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

export interface Figure { label: string; value: string; hint?: string; icon?: LucideIcon }

/** Teintes des cartes de chiffres, dans l'ordre : chaque carte garde la sienne d'un écran à l'autre. */
const FIGURE_TONES = [
  "bg-primary text-primary-foreground",
  "bg-success text-success-foreground",
  "bg-warning text-warning-foreground",
  "bg-accent text-accent-foreground",
];

export function FigureStrip({ figures }: { figures: Figure[] }) {
  return (
    <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {figures.map((figure, index) => {
        const Icon = figure.icon;
        return (
          <div key={figure.label} className="flex items-start gap-4 rounded-xl border border-border bg-card p-5 shadow-sm transition-shadow hover:shadow-md">
            {Icon && (
              <span className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded-xl", FIGURE_TONES[index % FIGURE_TONES.length])}>
                <Icon className="h-5 w-5" aria-hidden="true" />
              </span>
            )}
            <div className="flex min-w-0 flex-col">
              <dt className="text-sm text-muted-foreground">{figure.label}</dt>
              <dd className="font-display text-2xl font-bold tracking-tight sm:text-3xl">{figure.value}</dd>
              {figure.hint && <dd className="mt-1 text-sm text-muted-foreground">{figure.hint}</dd>}
            </div>
          </div>
        );
      })}
    </dl>
  );
}

/** Effectifs comparés sur une même échelle ; la valeur est toujours écrite, jamais portée par la seule barre. */
export function BarList({ label, items }: { label: string; items: { label: string; value: number }[] }) {
  const max = Math.max(1, ...items.map((item) => item.value));
  return (
    <ul aria-label={label} className="max-h-80 space-y-4 overflow-y-auto">
      {items.map((item, index) => (
        <li key={`${index}-${item.label}`}>
          <div className="flex items-baseline justify-between gap-4 text-sm">
            <span className="min-w-0 truncate">{item.label}</span>
            <span className="font-semibold tabular-nums">{item.value}</span>
          </div>
          <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
            <div className="h-full rounded-full bg-accent" style={{ width: `${(item.value / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

export interface HomeColumn<Row> { header: string; cell: (row: Row) => ReactNode }

/** Tableau court : première colonne à gauche (en-tête de ligne), les autres à droite. */
export function HomeTable<Row extends { id: string }>({ label, columns, rows }: {
  label: string; columns: HomeColumn<Row>[]; rows: Row[];
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" aria-label={label}>
        <thead>
          <tr className="border-b border-input text-muted-foreground">
            {columns.map((column, index) => (
              <th key={column.header} scope="col" className={cn("py-2.5 font-medium", index === 0 ? "pe-3 text-start" : "ps-3 text-end")}>
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className="border-b border-border">
              {columns.map((column, index) => index === 0
                ? <th key={column.header} scope="row" className="py-3 pe-3 text-start font-semibold">{column.cell(row)}</th>
                : <td key={column.header} className="py-3 ps-3 text-end tabular-nums">{column.cell(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function HomeEmpty({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <p className="flex items-center gap-3 rounded-xl bg-muted p-5 text-sm text-muted-foreground">
      <Icon className="h-5 w-5 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  );
}
