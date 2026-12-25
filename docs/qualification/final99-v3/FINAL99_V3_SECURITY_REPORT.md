# FINAL99 V3 — rapport sécurité (25-12-2026)

## Ce qui a été vérifié

- **Dépendances au 25-12.** npm : aucune alerte HIGH ou CRITICAL, seulement une alerte MODERATE sur axios (GHSA-26pv-57r2-4g6r). pip-audit : seulement une alerte MODERATE sur Pillow (CVE-2026-137940), sans version corrigée publiée.
- **#878 (plist, parse5) et #883 (axios 1.21.0, pypdf 7.2).** Fusionnées avec 6/6. pypdf ne sert qu'aux tests : son extraction de texte est identique, à l'octet près, entre 6.21.4 et 7.2.0 sur trois attestations.
- **Authentification, MFA et sessions sur main `f93d1130`.** 133 tests réussis, 0 échec. Ils couvrent :
  - code TOTP valide ou invalide ;
  - rejeu du code (V2-013), avec le même jeton ou un nouveau ;
  - jeton MFA falsifié, ou jeton d'accès présenté à la place du jeton MFA ;
  - jeton expiré ou invalide ;
  - révocation par jti et par `token_version` ;
  - durée de vie et inactivité des sessions ;
  - verrouillage après échecs ;
  - codes de secours ;
  - MFA obligatoire pour les rôles privilégiés ;
  - isolation entre établissements et plateforme ;
  - désactivation de compte et d'établissement.
- **Isolation DEMO.** 13/13 à la campagne 7.
- **Limite de connexion.** 5 par minute et par adresse, constatée en DEMO (slowapi).

## Ce qui n'a pas été vérifié dans cette vague

- MFA sur la DEMO (désactivée) : V2-013 reste en attente.
- Nouveaux essais CSRF, XSS, CORS et téléversements, scan Trivy local, SBOM : P12 est reporté après le 26-12. Le Security Scan de la CI reste vert.
- Compatibilité de Capacitor avec plist sur iOS : **non exécutée**, faute d'environnement macOS ou iOS.
- main n'est pas protégée sur GitHub (R-07).
