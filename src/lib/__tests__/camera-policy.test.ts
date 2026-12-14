import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// La borne de présence et les pages de scan lisent les badges avec la caméra :
// « camera=() » la bloque pour tout le site, sans erreur visible au déploiement.
describe("Permissions-Policy", () => {
  it("autorise la caméra au seul site, et ni le micro ni la position", () => {
    const headers = readFileSync("docker/nginx-security-headers.conf", "utf-8");
    expect(headers).toContain('Permissions-Policy "camera=(self), microphone=(), geolocation=()" always;');
  });
});
