import { zodResolver } from "@hookform/resolvers/zod";
import { act, render, screen } from "@testing-library/react";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { describe, expect, it } from "vitest";
import { z } from "zod";
import { Form, FormField, FormItem, FormMessage } from "@/components/ui/form";

const schema = z.object({ items: z.array(z.object({ name: z.string().min(1, "Le nom est requis") })).min(1, "Au moins un article est requis") });
type V = z.infer<typeof schema>;

function Harness({ items, onReady }: { items: V["items"]; onReady: (submit: () => Promise<void>) => void }) {
  const form = useForm<V>({ resolver: zodResolver(schema), defaultValues: { items } });
  useEffect(() => onReady(() => form.handleSubmit(() => undefined)()), [form, onReady]);
  return <Form {...form}><FormField control={form.control} name="items" render={() => <FormItem><FormMessage /></FormItem>} /></Form>;
}

describe("FormMessage et erreurs de tableau (V27, facture)", () => {
  it("affiche le message du sous-champ, pas « undefined »", async () => {
    let submit: () => Promise<void> = async () => undefined;
    render(<Harness items={[{ name: "" }]} onReady={(s) => { submit = s; }} />);
    await act(() => submit());
    expect(await screen.findByText("Le nom est requis")).toBeVisible();
    expect(screen.queryByText("undefined")).toBeNull();
  });
  it("garde le message propre du champ quand il existe", async () => {
    let submit: () => Promise<void> = async () => undefined;
    render(<Harness items={[]} onReady={(s) => { submit = s; }} />);
    await act(() => submit());
    expect(await screen.findByText("Au moins un article est requis")).toBeVisible();
  });
});
