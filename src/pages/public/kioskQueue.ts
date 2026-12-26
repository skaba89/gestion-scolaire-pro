import axios, { type AxiosInstance } from "axios";

import { apiClient } from "@/api/client";
import { type OfflineAction } from "@/offline/db";
import {
  enqueueAction,
  flushOfflineQueue,
  getQueuedActions,
  recoverInterruptedActions,
  type HttpClient,
  type HttpRequestConfig,
} from "@/offline/outbox";

export type KioskDirection = "IN" | "OUT";

export interface KioskScanData {
  student_first_name: string;
  student_last_name: string;
  direction: KioskDirection;
  attendance_marked: boolean;
  course_name?: string | null;
  library_overdue?: boolean;
  library_overdue_titles?: string[];
  replayed?: boolean;
  /** Second passage à quelques secondes d'écart : rien n'a été ajouté. */
  duplicate?: boolean;
  attendance_status?: "PRESENT" | "LATE" | null;
  late_minutes?: number;
  student_photo_url?: string | null;
}

export interface KioskQueueResult {
  status: OfflineAction["status"];
  data?: KioskScanData;
  httpStatus?: number;
  pending: number;
}

// Deliberately independent from apiClient's response interceptors: a 401
// means a revoked device token, not an expired staff session.
export const kioskTransport = axios.create({
  baseURL: apiClient.defaults.baseURL,
  timeout: 15_000,
});

function scope(tenantSlug: string): string {
  return `kiosk:${tenantSlug}`;
}

/**
 * Remplace l'heure locale du scan par la durée écoulée depuis (P15-L6). Une durée reste juste même si
 * l'horloge de la tablette est mal réglée ; les scans mis en file avant cette version partent sans délai.
 */
export function withDelay(body: unknown, now = Date.now()): unknown {
  if (!body || typeof body !== "object" || !("scanned_at" in body)) return body;
  const { scanned_at, ...rest } = body as { scanned_at: string };
  const elapsed = Math.floor((now - Date.parse(scanned_at)) / 1000);
  return { ...rest, delay_seconds: Number.isFinite(elapsed) ? Math.max(0, elapsed) : 0 };
}

function deviceClient(token: string, transport: AxiosInstance | HttpClient): HttpClient {
  const call = (method: "post" | "patch" | "put") =>
    (url: string, body?: unknown, config?: HttpRequestConfig) => {
      return transport[method](url, withDelay(body), {
        ...config,
        headers: {
          ...config?.headers,
          "X-Kiosk-Token": token,
        },
      });
    };
  return { post: call("post"), patch: call("patch"), put: call("put") };
}

function responseData(response: unknown): KioskScanData | undefined {
  if (!response || typeof response !== "object" || !("data" in response)) return undefined;
  return (response as { data?: KioskScanData }).data;
}

export async function kioskPendingCount(tenantSlug: string): Promise<number> {
  const tenantScope = scope(tenantSlug);
  return (await getQueuedActions()).filter(
    (action) => action.kind === "kiosk-scan"
      && action.tenantId === tenantScope
      && (action.status === "PENDING" || action.status === "SYNCING"),
  ).length;
}

export async function recordKioskScan(
  tenantSlug: string,
  token: string,
  qrPayload: string,
  direction: KioskDirection,
  transport: AxiosInstance | HttpClient = kioskTransport,
): Promise<KioskQueueResult> {
  const tenantScope = scope(tenantSlug);
  const entry = await enqueueAction({
    kind: "kiosk-scan",
    method: "POST",
    url: "/kiosk/scan/",
    body: { qr_payload: qrPayload, direction, scanned_at: new Date().toISOString() },
    tenantId: tenantScope,
    userId: null,
  });
  let receipt: KioskScanData | undefined;
  await flushOfflineQueue(
    tenantScope,
    deviceClient(token, transport),
    null,
    (action, response) => {
      if (action.id === entry.id) receipt = responseData(response);
    },
  );
  const stored = (await getQueuedActions()).find((action) => action.id === entry.id);
  return {
    status: stored?.status ?? "REJECTED",
    data: receipt,
    httpStatus: stored?.httpStatus,
    pending: await kioskPendingCount(tenantSlug),
  };
}

export async function syncKioskScans(
  tenantSlug: string,
  token: string,
  transport: AxiosInstance | HttpClient = kioskTransport,
  onSynced?: (data: KioskScanData) => void,
): Promise<number> {
  await recoverInterruptedActions();
  await flushOfflineQueue(
    scope(tenantSlug),
    deviceClient(token, transport),
    null,
    (_action, response) => {
      const data = responseData(response);
      if (data && onSynced) onSynced(data);
    },
  );
  return kioskPendingCount(tenantSlug);
}
