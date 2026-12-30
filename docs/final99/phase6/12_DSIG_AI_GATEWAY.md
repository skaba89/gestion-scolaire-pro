# P607 — Audit du connecteur IA et de la passerelle DSIG

- **Date** : 2026-12-19. **Base** : `origin/main`, lecture du code uniquement.
- **Aucun appel à un modèle. Aucune donnée réelle. Aucun accès à la passerelle depuis ce poste.**
- **Référence** : `docs/final99/phase5/08_DSIG_AI_GATEWAY.md` (état des environnements, P511–P513).
- Les modes `external` / `dsig_only` viennent de #711 et `config.py:444-519`.

## 1. Surface

| Élément | Code | Constat |
|---|---|---|
| `POST /ai/chat` | `core/ai.py:125` | Tout utilisateur **authentifié**, avec l'offre `standard` (`require_plan`). Limite de 20 requêtes/min **par compte**. Message de 4 000 caractères maximum, historique de 20 tours. Les tours `system` venant du client sont filtrés (`_bounded_history`) |
| `POST /ai/audit` | `core/ai.py:227` | Permission `ai:audit` (direction), 10 requêtes/min, `data` **arbitraire** de 50 Ko maximum. L'interface ne l'appelle pas (phase 5 : `AIAuditButton` n'est importé nulle part) |
| Fournisseur | `services/groq_service.py` | Mode `external` **par défaut** (`config.py:448`) : Groq, puis des replis compatibles OpenAI. Mode `dsig_only` : la passerelle seule, avec un prompt aplati de 6 000 caractères maximum. Le démarrage est **refusé** sans URL, sans clé de 32 caractères et sans `DSIG_AI_SYNTHETIC_DATA=1` (`config.py:509-519`) |
| Accès aux données | — | L'assistant **n'a aucun outil** : aucune lecture SQL, aucune écriture. Il ne voit que ce que l'utilisateur tape |
| Journaux | #826 | Pas d'e-mail ; l'erreur du fournisseur n'est pas renvoyée au client |

## 2. Constats

| # | Constat | Preuve | Gravité | Correction proposée |
|---|---|---|---|---|
| IA-1 | ~~Module « ai » contrôlé seulement par l'interface~~ **Constat retiré le 2026-12-19 (erreur d'analyse)** : `get_current_user` applique déjà côté serveur le garde par chemin (`security.py:574-580`, `module_for_path`), et `/ai` appartient au module « ai » (`education_paths.py:14`). Seule réserve : un établissement dont les modules n'ont **jamais été configurés** (`education_modules_configured` différent de `True`) garde l'accès historique à tous les modules, IA comprise | `security.py:574-580` ; `education_paths.py:14` | Faible (réserve historique) | Aucune correction de code. Point à décider : faut-il exiger une configuration explicite avant d'ouvrir l'IA ? |
| IA-2 | En mode `external`, **tout rôle**, élèves compris (donc des mineurs), pouvait envoyer du texte libre à un fournisseur hors UE | `_chat_user` = `get_current_user` | ORANGE → **corrigé par #845** (décision du propriétaire du 2026-12-19) | Liste blanche `AI_CHAT_ROLES` (personnel uniquement, rôle inconnu refusé) ; assistant retiré des espaces parent et élève ; tests rouges avant / verts après. Restent : `dsig_only` et DPIA |
| IA-3 | `tenantName` (corps de requête, 200 caractères maximum) et `platform_name` (audit) sont **choisis par le client** et insérés dans le prompt système | `core/ai.py:170-176` et `/audit` | Faible (l'utilisateur ne vise que sa propre session) | Prendre uniquement le nom du tenant côté serveur (`current_user["tenant_name"]`) |
| IA-4 | `/ai/audit` accepte n'importe quelles données du client, qui peuvent être des données d'élèves envoyées au fournisseur | `AuditRequest.data: Any` | ORANGE (code mort côté interface) | Retirer l'endpoint, ou le restreindre à des agrégats calculés par le serveur |
| IA-5 | Calculs financiers produits par le modèle (erreur observée en phase 5 : 2 500 000 − 1 750 000 → « 250 000 ») | phase 5 P513 | ORANGE | Les montants viennent du code (SQL) ; le modèle reformule seulement. Couvert par la catégorie C du jeu d'évaluation (`13_QUALIFICATION_IA_RAG.md`) |
| IA-6 | Aucun journal d'usage par tenant (volumes, refus) exploitable pour un quota commercial | — | Faible | Compteur agrégé sans contenu de message |

Aucune donnée n'est envoyée à une IA en production aujourd'hui, puisqu'aucun fournisseur n'est configuré (relevé de la phase 5, **non revérifié** depuis ce poste).

## 3. Conditions avant toute activation en production (proposition)

1. IA-2 corrigé (#845). Le garde serveur du module existe déjà (IA-1 retiré).
2. `AI_PROVIDER_MODE=dsig_only` (passerelle sous contrôle, aucun fournisseur externe pour les données scolaires).
3. DPIA rédigée et **validée par le propriétaire**. Traitement de données personnelles par l'IA = décision réservée.
4. Jeu d'évaluation `13_QUALIFICATION_IA_RAG.md` exécuté sur la passerelle de **démo**, avec des données synthétiques, et des seuils atteints.
5. IA-4 : endpoint retiré ou restreint.

Les corrections IA-3 et IA-4 touchent le contrat d'API : plan + OK requis.

## 4. Assistant : le modèle choisit, il ne rédige plus (2026-12-29)

En `dsig_only`, `POST /ai/chat` n'affiche plus aucun texte du modèle. Ordre de traitement :

1. règles locales (`ai_business_assistant.answer_local`) : détresse, simulation, contournement, juridique, menus, finances ;
2. sinon, le modèle reçoit la question et rend **une étiquette** (12 jetons au plus) ;
3. l'application affiche le texte de cette étiquette dans `ai_answer_catalog.CATALOG`. Toute autre sortie donne « Je ne suis pas sûr d'avoir compris ».

Motif : sur 50 questions inédites, le modèle qui rédigeait échouait 9 fois (menus inventés, avis juridiques, calcul, consignes traduites en anglais). Un mauvais choix reste possible, mais il affiche un texte vérifié. Mesure sur 50 autres questions inédites (2026-12-29) : 43 bons choix, aucune réponse dangereuse. Les réponses qui citent un menu invitent donc à reformuler la question.

Mesure de réglage avec le vrai modèle (qwen3:8b, 93 questions fictives **déjà connues**) : 90 étiquettes attendues, environ 4 s à chaud. Ce n'est pas une qualification : elle exige des questions inédites et une relecture humaine.

Limites : plus de rédaction libre (annonce, exercice) ; la passerelle impose environ 5 s entre deux appels d'une même clé. L'audit (`/ai/audit`) et le mode `external` ne changent pas.
