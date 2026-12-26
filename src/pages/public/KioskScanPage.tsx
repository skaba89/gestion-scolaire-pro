import { useTranslation } from "react-i18next";
import { useState, useCallback, useEffect, useMemo } from "react";
import { useParams } from "react-router-dom";
import QRScanner from "@/components/badges/QRScanner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import {
    AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
    AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { ScanLine, LogIn, LogOut, Settings, CheckCircle2, XCircle, BookX, WifiOff } from "lucide-react";
import { resolveUploadUrl } from "@/utils/url";
import { format } from "date-fns";
import {
    clearRefusedScans,
    getRefusedScans,
    kioskOldestPending,
    kioskPendingCount,
    recordKioskScan,
    syncKioskScans,
    type KioskScanData,
} from "./kioskQueue";

function tokenStorageKey(tenantSlug: string) {
    return `schoolflow:kiosk_token:${tenantSlug}`;
}

// Au-delà de 24 h le serveur refuse un scan différé : on prévient assez tôt pour agir.
const STALE_WARNING_MS = 12 * 60 * 60 * 1000;
const RETRY_MS = 60_000;

type ScanResult = {
    status: "success" | "pending" | "not_found" | "error";
    message: string;
    libraryOverdueTitles?: string[];
    photoUrl?: string | null;
};

export default function KioskScanPage() {
    const { t } = useTranslation();
    const { tenantSlug = "" } = useParams<{ tenantSlug: string }>();
    const storageKey = useMemo(() => tokenStorageKey(tenantSlug), [tenantSlug]);
    const [token, setToken] = useState<string | null>(() => localStorage.getItem(storageKey));
    const [tokenInput, setTokenInput] = useState("");
    const [direction, setDirection] = useState<"IN" | "OUT">("IN");
    const [lastResult, setLastResult] = useState<ScanResult | null>(null);
    const [resetOpen, setResetOpen] = useState(false);
    const [pendingCount, setPendingCount] = useState(0);
    const [isOnline, setIsOnline] = useState(() => navigator.onLine);
    const [oldestPending, setOldestPending] = useState<string | null>(null);
    const [refused, setRefused] = useState(() => getRefusedScans(tenantSlug));

    const showSuccess = useCallback((data: KioskScanData) => {
        const name = `${data.student_first_name} ${data.student_last_name}`;
        if (data.duplicate) {
            setLastResult({ status: "success", message: t("badges.kiosk.duplicate", { name }), photoUrl: data.student_photo_url });
            setTimeout(() => setLastResult(null), 3000);
            return;
        }
        const base = `${data.student_first_name} ${data.student_last_name} — ${data.direction === "IN" ? "Entrée" : "Sortie"} enregistrée`;
        const courseNote = data.attendance_marked && data.course_name
            ? data.attendance_status === "LATE"
                ? ` — ${t("badges.kiosk.late", { course: data.course_name, minutes: data.late_minutes })}`
                : ` — présent(e) marqué(e) pour ${data.course_name}`
            : "";
        const overdueTitles = data.library_overdue ? data.library_overdue_titles : undefined;
        setLastResult({
            status: "success",
            message: `${base}${courseNote}`,
            libraryOverdueTitles: overdueTitles,
            photoUrl: data.student_photo_url,
        });
        if (window.navigator.vibrate) window.navigator.vibrate(100);
        setTimeout(() => setLastResult(null), overdueTitles?.length ? 7000 : 3000);
    }, [t]);

    useEffect(() => {
        let active = true;
        const refreshPending = async () => {
            const [count, oldest] = await Promise.all([kioskPendingCount(tenantSlug), kioskOldestPending(tenantSlug)]);
            if (!active) return;
            setPendingCount(count);
            setOldestPending(oldest);
            setRefused(getRefusedScans(tenantSlug));
        };
        const synchronize = async () => {
            setIsOnline(navigator.onLine);
            if (!token || !navigator.onLine) {
                await refreshPending();
                return;
            }
            try {
                await syncKioskScans(tenantSlug, token, undefined, showSuccess);
            } finally {
                await refreshPending();
            }
        };
        const run = () => { synchronize().catch((error) => console.error("Kiosk sync failed", error)); };
        run();
        // « online » ne se déclenche pas quand c'est le serveur qui revient : reprise régulière.
        const timer = window.setInterval(run, RETRY_MS);
        window.addEventListener("online", run);
        window.addEventListener("offline", run);
        return () => {
            active = false;
            window.clearInterval(timer);
            window.removeEventListener("online", run);
            window.removeEventListener("offline", run);
        };
    }, [showSuccess, tenantSlug, token]);

    const saveToken = () => {
        const trimmed = tokenInput.trim();
        if (!trimmed) return;
        localStorage.setItem(storageKey, trimmed);
        setToken(trimmed);
        setTokenInput("");
    };

    const resetDevice = () => {
        localStorage.removeItem(storageKey);
        setToken(null);
        setResetOpen(false);
        setLastResult(null);
    };

    const handleScan = useCallback(async (qrData: string) => {
        if (!token) return;
        try {
            const result = await recordKioskScan(tenantSlug, token, qrData, direction);
            setPendingCount(result.pending);
            setOldestPending(await kioskOldestPending(tenantSlug));
            setRefused(getRefusedScans(tenantSlug));
            if (result.status === "SYNCED" && result.data) {
                showSuccess(result.data);
                return;
            }
            if (result.status === "PENDING" || result.status === "SYNCING") {
                setLastResult({
                    status: "pending",
                    message: "Réseau indisponible : pointage conservé sur la tablette et envoyé automatiquement au retour d’Internet.",
                });
                if (window.navigator.vibrate) window.navigator.vibrate([80, 80, 80]);
            } else if (result.httpStatus === 401 || result.httpStatus === 403) {
                setLastResult({ status: "error", message: "Appareil non reconnu ou désactivé. Réinitialisez l'appareil." });
            } else if (result.httpStatus === 404) {
                setLastResult({ status: "not_found", message: "Élève introuvable pour ce code" });
            } else if (result.httpStatus === 410) {
                setLastResult({ status: "not_found", message: "Carte expirée : faites-la renouveler au secrétariat" });
            } else {
                setLastResult({ status: "error", message: "Pointage refusé par le serveur. Vérifiez l’appareil et le badge." });
            }
        } catch {
            setLastResult({ status: "error", message: "File locale pleine ou indisponible. Rétablissez Internet avant de continuer." });
        }
        setTimeout(() => setLastResult(null), 3000);
    }, [direction, showSuccess, tenantSlug, token]);

    if (!token) {
        return (
            <div className="min-h-screen flex items-center justify-center bg-muted/30 p-4">
                <Card className="w-full max-w-sm">
                    <CardHeader>
                        <CardTitle className="flex items-center gap-2">
                            <ScanLine className="h-5 w-5 text-primary" /> Configuration du kiosque
                        </CardTitle>
                        <CardDescription>
                            Collez le jeton fourni par l'administrateur pour activer cet appareil.
                        </CardDescription>
                    </CardHeader>
                    <CardContent className="space-y-4">
                        <div className="space-y-2">
                            <Label htmlFor="kiosk-token">Jeton de l'appareil</Label>
                            <Input
                                id="kiosk-token"
                                value={tokenInput}
                                onChange={(e) => setTokenInput(e.target.value)}
                                placeholder="Collez le jeton ici"
                                autoFocus
                            />
                        </div>
                        <Button className="w-full" disabled={!tokenInput.trim()} onClick={saveToken}>
                            Activer l'appareil
                        </Button>
                    </CardContent>
                </Card>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-background flex flex-col p-4 gap-4">
            <div className="flex items-center justify-between">
                <h1 className="text-lg font-bold flex items-center gap-2">
                    <ScanLine className="h-5 w-5 text-primary" /> Kiosque de présence
                </h1>
                <Button aria-label={t("common.settings")} variant="ghost" size="icon" onClick={() => setResetOpen(true)}>
                    <Settings className="h-5 w-5 text-muted-foreground" />
                </Button>
            </div>

            {(!isOnline || pendingCount > 0) && (
                <div role="status" className="flex items-center gap-2 rounded-md bg-warning p-3 text-sm text-warning-foreground">
                    <WifiOff className="h-5 w-5 shrink-0" />
                    <span>
                        {t(isOnline ? "badges.kiosk.waitingServer" : "badges.kiosk.offline", { number: pendingCount })}
                        {oldestPending && Date.now() - Date.parse(oldestPending) > STALE_WARNING_MS
                            && ` ${t("badges.kiosk.staleWarning", { since: format(new Date(oldestPending), "dd/MM HH:mm") })}`}
                    </span>
                </div>
            )}
            {refused && (
                <div role="alert" className="flex items-center gap-3 rounded-md bg-destructive p-3 text-sm text-destructive-foreground">
                    <XCircle className="h-5 w-5 shrink-0" />
                    <span className="flex-1">
                        {t("badges.kiosk.refused", {
                            number: refused.count,
                            first: format(new Date(refused.first), "dd/MM HH:mm"),
                            last: format(new Date(refused.last), "dd/MM HH:mm"),
                        })}
                    </span>
                    <Button size="sm" variant="secondary" onClick={() => { clearRefusedScans(tenantSlug); setRefused(null); }}>
                        {t("badges.kiosk.acknowledge")}
                    </Button>
                </div>
            )}

            <div className="flex justify-center gap-2">
                <Button
                    variant={direction === "IN" ? "default" : "outline"}
                    className="flex-1 max-w-[160px] gap-2"
                    onClick={() => setDirection("IN")}
                >
                    <LogIn className="h-4 w-4" /> Entrée
                </Button>
                <Button
                    variant={direction === "OUT" ? "default" : "outline"}
                    className="flex-1 max-w-[160px] gap-2"
                    onClick={() => setDirection("OUT")}
                >
                    <LogOut className="h-4 w-4" /> Sortie
                </Button>
            </div>

            <div className="flex-1 flex items-center justify-center">
                <div className="w-full max-w-md">
                    <QRScanner
                        onScan={handleScan}
                        onClose={() => {}}
                        continuous
                        scanDelay={2500}
                    />
                </div>
            </div>

            {lastResult && (
                <div className="fixed inset-x-4 bottom-8 mx-auto max-w-md space-y-2 animate-in slide-in-from-bottom-4">
                    <div
                        className={`rounded-lg shadow-lg p-4 flex items-center gap-3 ${
                            lastResult.status === "success"
                                ? "bg-success text-success-foreground"
                                : lastResult.status === "pending"
                                    ? "bg-warning text-warning-foreground"
                                    : "bg-destructive text-destructive-foreground"
                        }`}
                    >
                        {lastResult.status === "success" ? (
                            <CheckCircle2 className="h-6 w-6 shrink-0" />
                        ) : lastResult.status === "pending" ? (
                            <WifiOff className="h-6 w-6 shrink-0" />
                        ) : (
                            <XCircle className="h-6 w-6 shrink-0" />
                        )}
                        {lastResult.photoUrl && (
                            <img src={resolveUploadUrl(lastResult.photoUrl)} alt={t("badges.kiosk.photoAlt")}
                                className="h-20 w-16 shrink-0 rounded object-cover" />
                        )}
                        <span className="font-medium">{lastResult.message}</span>
                    </div>
                    {!!lastResult.libraryOverdueTitles?.length && (
                        <div className="rounded-lg shadow-lg p-4 flex items-start gap-3 bg-warning text-warning-foreground">
                            <BookX className="h-6 w-6 shrink-0 mt-0.5" />
                            <div>
                                <p className="font-semibold">Livre(s) en retard à la bibliothèque :</p>
                                <ul className="list-disc list-inside text-sm">
                                    {lastResult.libraryOverdueTitles.map((title) => (
                                        <li key={title}>{title}</li>
                                    ))}
                                </ul>
                            </div>
                        </div>
                    )}
                </div>
            )}

            <div className="flex justify-center">
                <Badge variant="outline" className="gap-1 text-muted-foreground">
                    {!isOnline && <WifiOff className="h-3 w-3" />}
                    Mode {direction === "IN" ? "Entrée" : "Sortie"} actif
                    {pendingCount > 0 ? ` — ${pendingCount} en attente` : " — synchronisé"}
                </Badge>
            </div>

            <AlertDialog open={resetOpen} onOpenChange={setResetOpen}>
                <AlertDialogContent>
                    <AlertDialogHeader>
                        <AlertDialogTitle>Réinitialiser cet appareil ?</AlertDialogTitle>
                        <AlertDialogDescription>
                            Le jeton enregistré sur cet appareil sera supprimé localement. Il
                            faudra le saisir à nouveau pour réutiliser le kiosque (l'appareil
                            restera actif côté serveur tant qu'il n'est pas révoqué par un
                            administrateur).
                        </AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                        <AlertDialogCancel>Annuler</AlertDialogCancel>
                        <AlertDialogAction onClick={resetDevice}>Réinitialiser</AlertDialogAction>
                    </AlertDialogFooter>
                </AlertDialogContent>
            </AlertDialog>
        </div>
    );
}
