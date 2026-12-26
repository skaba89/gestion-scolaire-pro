import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";
import { Printer } from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * Aperçu plein écran avant impression : seules les planches (`children`) sont imprimées.
 *
 * Monté directement sous <body> ; à l'impression, le reste de la page est retiré (`display: none`)
 * et non masqué : un élément seulement invisible garde sa place et décalerait les planches.
 */
export default function CardPrintOverlay({ title, onClose, children }: {
  title: string; onClose: () => void; children: ReactNode;
}) {
  const { t } = useTranslation();
  return createPortal(
    <div id="print-badges-root" className="fixed inset-0 bg-white z-[9999] overflow-auto">
      <style>
        {`
          @media print {
            html, body { margin: 0 !important; padding: 0 !important; height: auto !important; }
            body > *:not(#print-badges-root) { display: none !important; }
            #print-badges-root { position: static !important; overflow: visible !important; }
            #print-badges { background: #fff !important; padding: 0 !important; min-height: 0 !important; }
            #print-badges .print-sheets { margin: 0 !important; width: auto !important; }
            #print-badges * { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
            .no-print { display: none !important; }
          }
        `}
      </style>
      <div id="print-badges" className="p-8 bg-slate-100 min-h-screen">
        <div className="text-center mb-6 no-print bg-white p-4 rounded-lg shadow-sm max-w-2xl mx-auto border">
          <h2 className="text-xl font-bold mb-2">{title}</h2>
          <p className="text-muted-foreground mb-4">{t("badges.print.hint")}</p>
          <div className="flex justify-center gap-4">
            <Button variant="outline" onClick={onClose}>{t("common.close")}</Button>
            <Button onClick={() => window.print()} size="lg">
              <Printer className="h-4 w-4 mr-2" />
              {t("badges.people.print")}
            </Button>
          </div>
        </div>
        <div className="print-sheets mx-auto w-fit">{children}</div>
      </div>
    </div>,
    document.body,
  );
}
