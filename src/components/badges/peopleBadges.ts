/** Badges du personnel et des visiteurs (P15-L5) : appels API et mise en forme pour l'impression. */
import { apiClient } from "@/api/client";
import type { PrintableCard } from "./CR80PrintSheet";

export type StaffCategory = "TEACHER" | "ADMIN" | "SECURITY";
export const STAFF_CATEGORIES: StaffCategory[] = ["TEACHER", "ADMIN", "SECURITY"];

export interface StaffBadge {
  employee_id: string;
  first_name: string;
  last_name: string;
  employee_number: string;
  job_title: string | null;
  badge_id: string | null;
  card_uid: string | null;
  category: StaffCategory | null;
  expires_on: string | null;
  expired: boolean;
}

export interface VisitorBadge {
  badge_id: string;
  visitor_name: string;
  visitor_company: string | null;
  visitor_host: string | null;
  card_uid: string;
  status: "ACTIVE" | "LOST" | "REVOKED" | "REPLACED" | "EXPIRED";
  issued_at: string | null;
  expires_on: string;
}

const ACCENTS: Record<StaffCategory | "VISITOR", string> = {
  TEACHER: "#166534",
  ADMIN: "#1e3a8a",
  SECURITY: "#991b1b",
  VISITOR: "#b45309",
};

// Adresses littérales : le contrôle CI (scripts/audit/frontend-api-routes.mjs) les vérifie.

export async function listStaffBadges(): Promise<StaffBadge[]> {
  const { data } = await apiClient.get<StaffBadge[]>("/id-badges/staff/");
  return data ?? [];
}

export async function issueStaffBadges(employeeIds: string[], category: StaffCategory, reissue = false): Promise<void> {
  await apiClient.post("/id-badges/staff/issue/", { employee_ids: employeeIds, category, reissue });
}

export async function endStaffBadge(employeeId: string, status: "LOST" | "REVOKED"): Promise<void> {
  await apiClient.post(`/id-badges/staff/${employeeId}/end/`, { status });
}

export async function listVisitorBadges(): Promise<VisitorBadge[]> {
  const { data } = await apiClient.get<VisitorBadge[]>("/id-badges/visitors/");
  return data ?? [];
}

export async function createVisitorBadge(body: {
  visitor_name: string; visitor_company?: string; visitor_host?: string;
}): Promise<VisitorBadge> {
  const { data } = await apiClient.post<VisitorBadge>("/id-badges/visitors/", body);
  return data;
}

export async function endVisitorBadge(badgeId: string): Promise<void> {
  await apiClient.post(`/id-badges/visitors/${badgeId}/end/`, { status: "REVOKED" });
}

export interface VerifiedBadge {
  valid: boolean;
  status: "ACTIVE" | "LOST" | "REVOKED" | "REPLACED" | "EXPIRED" | "HOLDER_INACTIVE";
  holder_type: "STUDENT" | "STAFF" | "VISITOR";
  category: StaffCategory | null;
  name: string;
  detail: string | null;
  photo_url: string | null;
  expires_on: string | null;
}

export async function verifyBadge(code: string): Promise<VerifiedBadge> {
  const { data } = await apiClient.post<VerifiedBadge>("/id-badges/verify/", { code });
  return data;
}

/** Seul un badge en cours et non expiré s'imprime. */
export function staffToCard(b: StaffBadge, roleLabel: string): PrintableCard | null {
  if (!b.card_uid || b.expired) return null;
  return {
    id: b.employee_id,
    firstName: b.first_name,
    lastName: b.last_name,
    registrationNumber: b.employee_number,
    cardUid: b.card_uid,
    roleLabel,
    details: b.job_title ? [b.job_title] : [],
    accent: ACCENTS[b.category ?? "ADMIN"],
  };
}

export function visitorToCard(b: VisitorBadge, roleLabel: string): PrintableCard | null {
  if (b.status !== "ACTIVE") return null;
  return {
    id: b.badge_id,
    firstName: "",
    lastName: b.visitor_name,
    cardUid: b.card_uid,
    roleLabel,
    details: [b.visitor_company, b.visitor_host].filter((v): v is string => !!v),
    accent: ACCENTS.VISITOR,
  };
}

export function formatDay(iso: string | null, language: string): string | null {
  return iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(language) : null;
}
