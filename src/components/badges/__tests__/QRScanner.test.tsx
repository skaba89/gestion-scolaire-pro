import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const camera = vi.hoisted(() => ({ decode: null as null | ((text: string) => void) }));

vi.mock("html5-qrcode", () => ({
  Html5Qrcode: class {
    static getCameras = async () => [{ id: "cam", label: "back" }];
    isScanning = false;
    start = async (_id: string, _config: unknown, onDecode: (text: string) => void) => {
      camera.decode = onDecode;
    };
    stop = async () => {};
  },
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

import QRScanner from "../QRScanner";

async function startScanner(onScan: (data: string) => void) {
  const view = render(<QRScanner onScan={onScan} onClose={() => {}} continuous scanDelay={2500} />);
  fireEvent.click(screen.getByRole("button", { name: /qrScanner.start/ }));
  await waitFor(() => expect(camera.decode).not.toBeNull());
  return view;
}

describe("QRScanner", () => {
  let now = 1_000_000;
  beforeEach(() => {
    camera.decode = null;
    now = 1_000_000;
    vi.spyOn(Date, "now").mockImplementation(() => now);
  });
  afterEach(() => vi.restoreAllMocks());

  const decode = (text: string, at: number) => act(() => {
    now = 1_000_000 + at;
    camera.decode!(text);
  });

  it("un badge tenu devant la caméra n'est enregistré qu'une fois", async () => {
    const onScan = vi.fn();
    await startScanner(onScan);
    for (let at = 0; at <= 6000; at += 100) decode("REG-1", at);
    expect(onScan).toHaveBeenCalledTimes(1);
  });

  it("le même badge est relu après avoir été retiré, un autre badge l'est tout de suite", async () => {
    const onScan = vi.fn();
    await startScanner(onScan);
    decode("REG-1", 0);
    decode("REG-2", 100);
    decode("REG-2", 3000);
    expect(onScan.mock.calls.map(([code]) => code)).toEqual(["REG-1", "REG-2", "REG-2"]);
  });

  it("utilise le dernier onScan reçu (passage de Entrée à Sortie sans relancer la caméra)", async () => {
    const entree = vi.fn();
    const sortie = vi.fn();
    const { rerender } = await startScanner(entree);
    rerender(<QRScanner onScan={sortie} onClose={() => {}} continuous scanDelay={2500} />);
    decode("REG-1", 0);
    expect(entree).not.toHaveBeenCalled();
    expect(sortie).toHaveBeenCalledWith("REG-1");
  });
});
