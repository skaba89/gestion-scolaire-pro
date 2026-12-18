import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * public/sw-killer.js est chargé par index.html à CHAQUE chargement de page.
 * Il désinscrivait tous les service workers et effaçait tous les caches : le
 * service worker hors ligne se réinstallait à chaque page (91 fois sur 65 pages)
 * et une navigation pouvait se figer (démo, 2026-12-18).
 */
const ROOT = path.resolve(__dirname, "../../..");
const script = fs.readFileSync(path.join(ROOT, "public/sw-killer.js"), "utf8");

type FakeReg = { scope: string; active: { scriptURL: string } | null; unregister: ReturnType<typeof vi.fn> };
const reg = (file: string): FakeReg => ({
  scope: "http://localhost/",
  active: { scriptURL: `http://localhost${file}` },
  unregister: vi.fn().mockResolvedValue(true),
});

async function run(regs: FakeReg[], cacheNames: string[]) {
  const deleted: string[] = [];
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: { getRegistrations: vi.fn().mockResolvedValue(regs) },
  });
  const caches = {
    keys: vi.fn().mockResolvedValue(cacheNames),
    delete: vi.fn(async (name: string) => { deleted.push(name); return true; }),
  };
  vi.stubGlobal("caches", caches);
  Object.defineProperty(window, "caches", { configurable: true, value: caches });
  new Function(script)();
  await new Promise((r) => setTimeout(r, 0));
  await new Promise((r) => setTimeout(r, 0));
  return deleted;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("sw-killer.js", () => {
  it("garde le service worker hors ligne et ses caches", async () => {
    const ours = reg("/sw-schoolflow.js");
    const deleted = await run([ours], ["schoolflow-offline-v5", "schoolflow-shell-v5"]);
    expect(ours.unregister).not.toHaveBeenCalled();
    expect(deleted).toEqual([]);
  });

  it("retire un ancien service worker et ses caches, sans toucher au cache hors ligne", async () => {
    const ours = reg("/sw-schoolflow.js");
    const legacy = reg("/sw.js");
    const deleted = await run([legacy, ours], ["workbox-precache-v2", "schoolflow-offline-v5", "schoolflow-shell-v5"]);
    expect(legacy.unregister).toHaveBeenCalledTimes(1);
    expect(ours.unregister).not.toHaveBeenCalled();
    expect(deleted).toEqual(["workbox-precache-v2"]);
  });
});

describe("image Docker du frontend", () => {
  it("ne force pas la remise à zéro des service workers à chaque chargement", () => {
    const dockerfile = fs.readFileSync(path.join(ROOT, "Dockerfile"), "utf8");
    expect(dockerfile).not.toMatch(/^\s*ENV\s+VITE_FORCE_SW_RESET\s*=\s*true/m);
  });
});
