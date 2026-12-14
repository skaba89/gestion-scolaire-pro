import { useEffect, useRef, useState, useCallback } from "react";
import { Html5Qrcode } from "html5-qrcode";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Camera, CameraOff, AlertTriangle, CheckCircle2, SwitchCamera } from "lucide-react";
import { useTranslation } from "react-i18next";

interface QRScannerProps {
  onScan: (data: string) => void;
  onClose: () => void;
  continuous?: boolean;
  scanDelay?: number; // Delay between scans of the SAME code in ms
}

// Choix gardé sur l'appareil : une tablette fixée au mur utilise sa caméra avant.
const CAMERA_STORAGE_KEY = "qr-scanner-camera";

function readSavedCamera(): string | null {
  try {
    return localStorage.getItem(CAMERA_STORAGE_KEY);
  } catch {
    return null;
  }
}

function saveCamera(id: string) {
  try {
    localStorage.setItem(CAMERA_STORAGE_KEY, id);
  } catch {
    // Stockage indisponible : le choix vaut jusqu'au rechargement de la page.
  }
}

export default function QRScanner({ onScan, onClose, continuous = false, scanDelay = 3000 }: QRScannerProps) {
  const { t } = useTranslation();
  const [isScanning, setIsScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showSuccess, setShowSuccess] = useState(false);
  const [cameraIds, setCameraIds] = useState<string[]>([]);
  const [activeCamera, setActiveCamera] = useState<string | null>(null);
  const [isSwitching, setIsSwitching] = useState(false);
  const scannerRef = useRef<Html5Qrcode | null>(null);
  const lastScanRef = useRef<{ data: string; time: number } | null>(null);
  // La caméra garde la fonction reçue au démarrage : elle passe par cette
  // référence, sinon le délai et le sens (entrée/sortie) restent figés.
  const handleScanRef = useRef<(data: string) => void>(() => {});
  const containerRef = useRef<HTMLDivElement>(null);

  const startScanner = async (requestedId?: string) => {
    try {
      setError(null);

      if (!scannerRef.current) {
        scannerRef.current = new Html5Qrcode("qr-reader");
      }

      const cameras = await Html5Qrcode.getCameras();

      if (cameras.length === 0) {
        setError(t("qrScanner.noCamera"));
        return;
      }

      setCameraIds(cameras.map(c => c.id));

      const wantedId = requestedId ?? readSavedCamera();
      const preferredCamera = cameras.find(c => c.id === wantedId) || cameras.find(c =>
        c.label.toLowerCase().includes("back") ||
        c.label.toLowerCase().includes("arrière")
      ) || cameras[0];

      await scannerRef.current.start(
        preferredCamera.id,
        {
          fps: 15,
          qrbox: { width: 280, height: 280 },
          aspectRatio: 1,
        },
        (decodedText) => {
          handleScanRef.current(decodedText);
        },
        () => {
          // Scanning...
        }
      );

      setActiveCamera(preferredCamera.id);
      setIsScanning(true);
    } catch (err: any) {
      console.error("Error starting scanner:", err);
      if (err.message?.includes("Permission denied") || err.name === "NotAllowedError") {
        setError(t("qrScanner.denied"));
      } else {
        setError(t("qrScanner.startFailed"));
      }
    }
  };

  const handleScan = useCallback((data: string) => {
    const now = Date.now();

    // Le délai repart à chaque lecture du même code : un badge laissé devant
    // la caméra ne compte qu'une fois, tant qu'il n'a pas été retiré.
    const last = lastScanRef.current;
    lastScanRef.current = { data, time: now };
    if (last && last.data === data && now - last.time < scanDelay) {
      return;
    }

    setShowSuccess(true);
    onScan(data);

    // Visual feedback duration
    setTimeout(() => setShowSuccess(false), 800);

    if (!continuous) {
      stopScanner();
    }
  }, [continuous, onScan, scanDelay]);

  useEffect(() => {
    handleScanRef.current = handleScan;
  }, [handleScan]);

  const stopScanner = async () => {
    if (scannerRef.current && isScanning) {
      try {
        await scannerRef.current.stop();
        setIsScanning(false);
      } catch (err) {
        console.error("Error stopping scanner:", err);
      }
    }
  };

  const switchCamera = async () => {
    const next = cameraIds[(cameraIds.indexOf(activeCamera ?? "") + 1) % cameraIds.length];
    setIsSwitching(true);
    try {
      await stopScanner();
      saveCamera(next);
      await startScanner(next);
    } finally {
      setIsSwitching(false);
    }
  };

  useEffect(() => {
    return () => {
      if (scannerRef.current?.isScanning) {
        scannerRef.current.stop().catch(console.error);
      }
    };
  }, []);

  return (
    <div className="space-y-4 relative">
      {error && (
        <Alert variant="destructive">
          <AlertTriangle className="h-4 w-4" />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <div className="relative overflow-hidden rounded-lg border-2 border-primary/20 bg-muted">
        <div
          id="qr-reader"
          ref={containerRef}
          className="w-full aspect-square"
        />

        {/* Visual Feedback Overlay */}
        {showSuccess && (
          <div className="absolute inset-0 bg-green-500/20 flex items-center justify-center animate-in fade-in zoom-in duration-300">
            <div className="bg-white rounded-full p-4 shadow-xl ring-4 ring-green-500 animate-bounce">
              <CheckCircle2 className="h-12 w-12 text-green-500" />
            </div>
          </div>
        )}

        {/* Scan Area Indicators */}
        <div className="absolute inset-0 pointer-events-none border-[40px] border-black/40">
          <div className="w-full h-full border-2 border-primary/60 border-dashed" />
        </div>
      </div>

      <div className="flex gap-2">
        {!isScanning ? (
          <Button onClick={() => startScanner()} className="flex-1 h-12 text-lg">
            <Camera className="h-5 w-5 mr-2" />
            {t("qrScanner.start")}
          </Button>
        ) : (
          <Button onClick={stopScanner} variant="outline" className="flex-1 h-12 text-lg">
            <CameraOff className="h-5 w-5 mr-2" />
            {t("qrScanner.pause")}
          </Button>
        )}
        {isScanning && cameraIds.length > 1 && (
          <Button
            variant="outline"
            size="icon"
            className="h-12 w-12"
            aria-label={t("qrScanner.switchCamera")}
            title={t("qrScanner.switchCamera")}
            disabled={isSwitching}
            onClick={switchCamera}
          >
            <SwitchCamera className="h-5 w-5" />
          </Button>
        )}
        <Button variant="ghost" onClick={onClose} className="h-12">
          {t("qrScanner.close")}
        </Button>
      </div>

      <p className="text-sm text-center text-muted-foreground flex items-center justify-center gap-2">
        {continuous ? (
          <span className="flex items-center gap-1.5 text-emerald-600 font-medium">
            <span className="w-2 h-2 bg-emerald-500 rounded-full animate-ping" />
            {t("qrScanner.multiScan")}
          </span>
        ) : (
          t("qrScanner.placeCode")
        )}
      </p>
    </div>
  );
}
