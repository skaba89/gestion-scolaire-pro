import { Fragment } from "react";
import { QRCodeSVG } from "qrcode.react";
import { useTranslation } from "react-i18next";
import { resolveUploadUrl } from "@/utils/url";
import {
  a4SheetLayout,
  cardSize,
  cutLines,
  paginate,
  rectoCells,
  versoCells,
  type CardOrientation,
  type CardSize,
  type PrintFormat,
} from "./cr80Layout";

/** Carte prête à imprimer : le QR porte uniquement le code de carte révocable (jamais le matricule). */
export interface PrintableCard {
  id: string;
  firstName: string;
  lastName: string;
  registrationNumber?: string | null;
  classroomName?: string | null;
  photoUrl?: string | null;
  cardUid: string;
  /** Personnel et visiteurs (P15-L5) : fonction imprimée, lignes libres et couleur du type de titulaire. */
  roleLabel?: string;
  details?: string[];
  accent?: string;
}

interface CR80PrintSheetProps {
  cards: PrintableCard[];
  format: PrintFormat;
  orientation: CardOrientation;
  duplex: boolean;
  tenantName: string;
  logoUrl?: string | null;
  academicYear?: string | null;
  validUntil?: string | null;
}

const CUT_MARK_MM = 4;
const CUT_GAP_MM = 1;

const DEFAULT_ACCENT = "#1e3a8a";

function CardRecto({ card, size, tenantName, logoUrl, academicYear, validUntil }: {
  card: PrintableCard; size: CardSize; tenantName: string; logoUrl?: string | null; academicYear?: string | null;
  validUntil?: string | null;
}) {
  const { t } = useTranslation();
  const landscape = size.widthMm > size.heightMm;
  const accent = card.accent ?? DEFAULT_ACCENT;
  const photo = card.photoUrl ? resolveUploadUrl(card.photoUrl) : null;
  const photoBox = landscape ? { width: "20mm", height: "25mm" } : { width: "22mm", height: "27mm" };
  return (
    <div
      data-testid="cr80-recto"
      style={{ width: `${size.widthMm}mm`, height: `${size.heightMm}mm`, boxSizing: "border-box",
        padding: "2.5mm", display: "flex", flexDirection: "column", overflow: "hidden",
        background: "#fff", color: "#111", fontFamily: "Arial, sans-serif" }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "1.5mm", borderBottom: `0.3mm solid ${accent}`,
        paddingBottom: "1mm", marginBottom: "1.5mm" }}>
        {logoUrl ? <img src={resolveUploadUrl(logoUrl)} alt="" style={{ height: "6mm", width: "auto" }} /> : null}
        <div style={{ fontSize: "2.6mm", fontWeight: 700, lineHeight: 1.1, color: accent }}>{tenantName}</div>
      </div>
      <div style={{ display: "flex", flexDirection: landscape ? "row" : "column", alignItems: "center",
        gap: "2mm", flex: 1, minHeight: 0 }}>
        {photo ? (
          <img src={photo} alt="" style={{ ...photoBox, objectFit: "cover", borderRadius: "1mm" }} />
        ) : (
          <div data-testid="cr80-initials" style={{ ...photoBox, borderRadius: "1mm", background: "#e5e7eb",
            display: "flex", alignItems: "center", justifyContent: "center", fontSize: "6mm", fontWeight: 700 }}>
            {card.firstName.charAt(0)}{card.lastName.charAt(0)}
          </div>
        )}
        <div style={{ flex: 1, minWidth: 0, textAlign: landscape ? "left" : "center", fontSize: "2.4mm", lineHeight: 1.25 }}>
          <div style={{ fontSize: "3.2mm", fontWeight: 700 }}>{card.lastName.toUpperCase()}</div>
          <div style={{ fontSize: "3mm" }}>{card.firstName}</div>
          {card.roleLabel ? (
            <div data-testid="cr80-role" style={{ color: accent, fontWeight: 700, textTransform: "uppercase" }}>{card.roleLabel}</div>
          ) : null}
          {card.details?.map((line, i) => <div key={i}>{line}</div>)}
          {card.classroomName ? <div>{t("badges.print.classLabel")} {card.classroomName}</div> : null}
          {card.registrationNumber ? <div>{t("badges.print.registrationLabel")} {card.registrationNumber}</div> : null}
          {academicYear ? <div>{academicYear}</div> : null}
          {card.roleLabel && validUntil ? <div>{t("badges.print.validUntil", { date: validUntil })}</div> : null}
        </div>
        <QRCodeSVG value={card.cardUid} level="M" size={128} style={{ width: "16mm", height: "16mm", flex: "none" }} />
      </div>
    </div>
  );
}

function CardVerso({ size, tenantName, validUntil }: { size: CardSize; tenantName: string; validUntil?: string | null }) {
  const { t } = useTranslation();
  return (
    <div
      data-testid="cr80-verso"
      style={{ width: `${size.widthMm}mm`, height: `${size.heightMm}mm`, boxSizing: "border-box", padding: "3mm",
        display: "flex", flexDirection: "column", justifyContent: "space-between", background: "#fff", color: "#111",
        fontFamily: "Arial, sans-serif", fontSize: "2.3mm", lineHeight: 1.35, overflow: "hidden" }}
    >
      <div style={{ fontWeight: 700, color: "#1e3a8a", fontSize: "2.6mm" }}>{tenantName}</div>
      <div>
        <p style={{ margin: 0 }}>{t("badges.print.versoPersonal")}</p>
        <p style={{ margin: "1mm 0 0" }}>{t("badges.print.versoLost")}</p>
      </div>
      {validUntil ? <div style={{ fontWeight: 700 }}>{t("badges.print.validUntil", { date: validUntil })}</div> : <div />}
    </div>
  );
}

function CutMarks({ xs, ys }: { xs: number[]; ys: number[] }) {
  const top = ys[0];
  const bottom = ys[ys.length - 1];
  const left = xs[0];
  const right = xs[xs.length - 1];
  const line = { position: "absolute" as const, background: "#000" };
  return (
    <>
      {xs.map((x) => (
        <Fragment key={`x${x}`}>
          <div data-testid="cut-mark" style={{ ...line, left: `${x}mm`, top: `${top - CUT_GAP_MM - CUT_MARK_MM}mm`, width: "0.15mm", height: `${CUT_MARK_MM}mm` }} />
          <div data-testid="cut-mark" style={{ ...line, left: `${x}mm`, top: `${bottom + CUT_GAP_MM}mm`, width: "0.15mm", height: `${CUT_MARK_MM}mm` }} />
        </Fragment>
      ))}
      {ys.map((y) => (
        <Fragment key={`y${y}`}>
          <div data-testid="cut-mark" style={{ ...line, top: `${y}mm`, left: `${left - CUT_GAP_MM - CUT_MARK_MM}mm`, height: "0.15mm", width: `${CUT_MARK_MM}mm` }} />
          <div data-testid="cut-mark" style={{ ...line, top: `${y}mm`, left: `${right + CUT_GAP_MM}mm`, height: "0.15mm", width: `${CUT_MARK_MM}mm` }} />
        </Fragment>
      ))}
    </>
  );
}

/** Planches imprimables : le navigateur produit le PDF (« Enregistrer au format PDF ») aux cotes exactes. */
export default function CR80PrintSheet({
  cards, format, orientation, duplex, tenantName, logoUrl, academicYear, validUntil,
}: CR80PrintSheetProps) {
  const size = cardSize(orientation);
  const recto = (card: PrintableCard) => (
    <CardRecto card={card} size={size} tenantName={tenantName} logoUrl={logoUrl} academicYear={academicYear}
      validUntil={validUntil} />
  );
  const verso = <CardVerso size={size} tenantName={tenantName} validUntil={validUntil} />;
  const pageStyle = (w: number, h: number) => ({
    width: `${w}mm`, height: `${h}mm`, position: "relative" as const, overflow: "hidden",
    background: "#fff", breakAfter: "page" as const, pageBreakAfter: "always" as const,
  });

  if (format === "pvc") {
    return (
      <div data-testid="cr80-sheet" data-format="pvc">
        <style>{`@page { size: ${size.widthMm}mm ${size.heightMm}mm; margin: 0; }`}</style>
        {cards.map((card) => (
          <Fragment key={card.id}>
            <div data-testid="cr80-page" style={pageStyle(size.widthMm, size.heightMm)}>{recto(card)}</div>
            {duplex ? <div data-testid="cr80-page" style={pageStyle(size.widthMm, size.heightMm)}>{verso}</div> : null}
          </Fragment>
        ))}
      </div>
    );
  }

  const layout = a4SheetLayout(orientation);
  const { xs, ys } = cutLines(layout);
  const grid = (cells: (PrintableCard | null)[], face: "recto" | "verso", pageIndex: number) => (
    <div data-testid="cr80-page" data-face={face} key={`${face}-${pageIndex}`} style={pageStyle(210, 297)}>
      {cells.map((card, i) => {
        if (!card) return null;
        const col = i % layout.cols;
        const row = Math.floor(i / layout.cols);
        return (
          <div key={card.id} style={{ position: "absolute", left: `${layout.offsetXMm + col * size.widthMm}mm`,
            top: `${layout.offsetYMm + row * size.heightMm}mm`, outline: "0.1mm dashed #bbb" }}>
            {face === "recto" ? recto(card) : verso}
          </div>
        );
      })}
      <CutMarks xs={xs} ys={ys} />
    </div>
  );

  return (
    <div data-testid="cr80-sheet" data-format="a4">
      <style>{"@page { size: A4 portrait; margin: 0; }"}</style>
      {paginate(cards, layout.perPage).map((page, p) => (
        <Fragment key={p}>
          {grid(rectoCells(page, layout.cols, layout.rows), "recto", p)}
          {duplex ? grid(versoCells(page, layout.cols, layout.rows), "verso", p) : null}
        </Fragment>
      ))}
    </div>
  );
}
