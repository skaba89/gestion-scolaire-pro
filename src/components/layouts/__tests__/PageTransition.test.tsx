import { render, screen } from "@testing-library/react";
import { lazy, Suspense } from "react";
import { expect, it } from "vitest";
import { PageTransition } from "../PageTransition";

it("garde la mise en page visible pendant le chargement d'une page lazy", async () => {
  let resolve!: (m: { default: () => JSX.Element }) => void;
  const Page = lazy(() => new Promise<{ default: () => JSX.Element }>((r) => { resolve = r; }));
  render(
    <Suspense fallback={<p>global</p>}>
      <nav>menu</nav>
      <PageTransition><Page /></PageTransition>
    </Suspense>,
  );
  // Si l'attente remontait au Suspense global, le menu serait masqué et l'animation interrompue.
  expect(screen.queryByText("global")).not.toBeInTheDocument();
  expect(screen.getByText("menu")).toBeVisible();
  resolve({ default: () => <h1>contenu</h1> });
  expect(await screen.findByText("contenu")).toBeInTheDocument();
});
