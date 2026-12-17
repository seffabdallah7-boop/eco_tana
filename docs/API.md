# Documentation API — EcoTanà

API JSON commune permettant aux briques **Algorithmique** (cerveau) et **Robotique** (robot virtuel) de dialoguer avec la plateforme EcoTanà.

---

## 1. Principes généraux

| Élément | Valeur |
|---|---|
| Base URL | `http://localhost:5000/api/v1` |
| Authentification | En-tête `X-API-Key: <clé>` (défaut `ecotana-robot-key-2026`, configurable via `ECOTANA_API_KEY`) |
| Format | JSON, UTF-8, réponses `application/json` |
| CSRF | Non applicable à l'API (authentification par clé ; le blueprint `api` est exempté de `verify_csrf`) |
| Journalisation | Chaque refus d'accès et chaque écriture (mission, statut, télémétrie) est journalisé dans `journal` |

### Format d'erreur

```json
{"erreur": "Clé API invalide ou absente."}
```

| Code | Signification |
|---|---|
| `400` | Corps JSON invalide ou champ requis manquant |
| `401` | Clé API absente ou incorrecte |
| `404` | Ressource introuvable |
| `409` | Conflit (`mission_id` déjà utilisé) |

### Obtenir la clé

- Par défaut : `ecotana-robot-key-2026`.
- Surcharge : `ECOTANA_API_KEY=ma-cle docker compose up`.
- En mode vulnérable uniquement, la clé fuite aussi via `/debug` et `/backup/ecotana_backup.sql`.

---

## 2. Endpoints

### 2.1 `GET /api/v1/bacs`

Liste les 40 bacs avec tous leurs champs.

Paramètre optionnel : `seuil` (entier) — ne retourne que les bacs dont `niveau_pct >= seuil`.

```bash
curl -H "X-API-Key: ecotana-robot-key-2026" \
  "http://localhost:5000/api/v1/bacs?seuil=80"
```

Réponse `200` :

```json
{
  "mode": "vulnerable",
  "count": 9,
  "bacs": [
    {
      "id": 7,
      "code": "BAC-007",
      "nom": "Bac Behoririka 3",
      "quartier": "Behoririka",
      "latitude": -18.896921,
      "longitude": 47.518412,
      "capacite_l": 240,
      "niveau_pct": 96,
      "niveau_prevu_24h": 88,
      "derniere_collecte": "2026-12-09",
      "canal_proche": 0,
      "ecole_proche": 1,
      "statut": "actif"
    }
  ]
}
```

### 2.2 `GET /api/v1/tournees`

Liste les tournées (avec l'agent, la distance, le statut) et, pour chacune, ses bacs ordonnés.

```bash
curl -H "X-API-Key: ecotana-robot-key-2026" \
  http://localhost:5000/api/v1/tournees
```

Réponse `200` :

```json
{
  "count": 6,
  "tournees": [
    {
      "id": 4,
      "code": "T-2026-004",
      "agent_id": 6,
      "date_tournee": "2026-12-17",
      "heure_debut": "06:30",
      "zone": "Ankorondrano",
      "camion": "CAM-04",
      "statut": "planifiee",
      "distance_km": 5.4,
      "created_at": "2026-12-17 06:59:07",
      "updated_at": null,
      "bacs": [
        {"id": 19, "code": "BAC-019", "latitude": -18.88, "longitude": 47.52, "niveau_pct": 87, "ordre": 1, "collecte": 0}
      ]
    }
  ]
}
```

### 2.3 `GET /api/v1/missions`

Liste les missions. Paramètre optionnel : `statut` ∈ `planifiee`, `en_cours`, `terminee`, `annulee`.

```bash
curl -H "X-API-Key: ecotana-robot-key-2026" \
  "http://localhost:5000/api/v1/missions?statut=planifiee"
```

Réponse `200` :

```json
{
  "count": 1,
  "missions": [
    {
      "id": 2,
      "mission_uid": "msn-a1b2c3d4",
      "tournee_id": 4,
      "robot_id": "robot-01",
      "statut": "planifiee",
      "payload": { "mission_id": "msn-a1b2c3d4", "points": [] },
      "created_at": "2026-12-17 06:59:07",
      "updated_at": "2026-12-17 06:59:07"
    }
  ]
}
```

> **Note mode vulnérable** : le paramètre `statut` est concaténé dans la requête SQL (`api.api_missions`), ce qui permet une injection SQL de démonstration :
> `GET /api/v1/missions?statut=' OR '1'='1` retourne toutes les missions. En mode sécurisé, la même requête retourne `count: 0`.

### 2.4 `GET /api/v1/missions/<mission_uid>`

Retourne une mission par son identifiant `mission_uid` (le `payload` est désérialisé en objet JSON).

```bash
curl -H "X-API-Key: ecotana-robot-key-2026" \
  http://localhost:5000/api/v1/missions/msn-a1b2c3d4
```

`404` si introuvable.

### 2.5 `POST /api/v1/missions`

Crée une mission (typiquement envoyée par la brique Algorithmique ou générée depuis une tournée dans l'interface).

Corps JSON :

| Champ | Requis | Description |
|---|---|---|
| `points` | **oui** | Liste non vide de points de collecte (structure libre, voir §3) |
| `mission_id` | non | Identifiant unique (≤ 64 car.) ; généré `msn-<8 hex>` si absent |
| `robot_id` | non | Défaut `robot-01` |
| `tournee_id` | non | ID de tournée existante ; ignoré (mis à `NULL`) sinon |
| autres champs | non | Conservés tels quels dans le `payload` |

```bash
curl -X POST -H "X-API-Key: ecotana-robot-key-2026" \
  -H "Content-Type: application/json" \
  -d '{
        "robot_id": "robot-01",
        "tournee_id": 4,
        "points": [
          {"ordre": 1, "bac_id": 19, "code": "BAC-019", "latitude": -18.8802, "longitude": 47.5201, "niveau_pct": 87}
        ]
      }' \
  http://localhost:5000/api/v1/missions
```

Réponse `201` :

```json
{"mission_id": "msn-a1b2c3d4", "statut": "planifiee"}
```

Erreurs : `400` (corps non objet, `points` absent/vide), `409` (`mission_id` déjà utilisé).

### 2.6 `POST /api/v1/missions/<mission_uid>/statut`

Met à jour le statut d'une mission (appelé par le robot pendant l'exécution).

Corps : `{"statut": "en_cours"}` — valeurs acceptées : `planifiee`, `en_cours`, `terminee`, `annulee`.

Effet de bord : si le nouveau statut est `terminee` et que la mission est liée à une tournée, la tournée passe aussi en `terminee`.

```bash
curl -X POST -H "X-API-Key: ecotana-robot-key-2026" \
  -H "Content-Type: application/json" \
  -d '{"statut": "terminee"}' \
  http://localhost:5000/api/v1/missions/msn-a1b2c3d4/statut
```

Réponse `200` : `{"mission_id": "msn-a1b2c3d4", "statut": "terminee"}`. Erreurs : `400` statut invalide, `404` mission inconnue.

> La mise à jour de statut via l'API ne remet pas les niveaux des bacs à zéro : c'est l'action « Valider et clôturer » de l'interface (`POST /tournees/<id>/valider`) qui marque les bacs collectés et les remet à 0 %. Une mission passée en `terminee` via l'API clôture la tournée liée mais laisse les niveaux inchangés.

### 2.7 `POST /api/v1/telemetrie`

Publie la position et l'état du robot (historique conservé ; la dernière ligne par `robot_id` est affichée sur la carte du tableau de bord).

Corps :

| Champ | Requis | Description |
|---|---|---|
| `robot_id` | non (défaut `robot-01`) | Identifiant du robot |
| `latitude` | **oui** | Flottant |
| `longitude` | **oui** | Flottant |
| `batterie` | non (défaut 100) | Entier (%) |
| `statut` | non (défaut `en_mission`) | Texte libre |

```bash
curl -X POST -H "X-API-Key: ecotana-robot-key-2026" \
  -H "Content-Type: application/json" \
  -d '{"robot_id":"robot-01","latitude":-18.8992,"longitude":47.5231,"batterie":74,"statut":"en_mission"}' \
  http://localhost:5000/api/v1/telemetrie
```

Réponse `201` : `{"ok": true}` ; `400` si latitude/longitude manquantes ou non numériques.

### 2.8 `GET /api/v1/telemetrie/<robot_id>`

Dernière télémétrie connue d'un robot.

```json
{
  "id": 3,
  "robot_id": "robot-01",
  "latitude": -18.8992,
  "longitude": 47.5231,
  "batterie": 74,
  "statut": "en_mission",
  "ts": "2026-12-17 10:15:00"
}
```

`404` si aucune télémétrie.

### 2.9 `GET /healthz` (hors `/api/v1`)

Sans clé. Retourne `{"status": "ok", "app": "EcoTana", "mode": "vulnerable" | "secure"}`.

---

## 3. Format d'échange : message de mission

Généré par `domain.build_mission_payload()` lorsqu'une mission est créée depuis une tournée (interface ou seed). Schéma :

```json
{
  "mission_id": "msn-a1b2c3d4",
  "type": "collecte",
  "robot_id": "robot-01",
  "tournee_id": 4,
  "tournee_code": "T-2026-004",
  "camion": "CAM-04",
  "date": "2026-12-17",
  "points": [
    {
      "ordre": 1,
      "bac_id": 19,
      "code": "BAC-019",
      "nom": "Bac Ankorondrano 3",
      "quartier": "Ankorondrano",
      "latitude": -18.880213,
      "longitude": 47.520144,
      "niveau_pct": 87,
      "priorite": 0.734,
      "collecte": false
    }
  ],
  "parametres": {
    "vitesse_max_m_s": 1.5,
    "rayon_collecte_m": 2.0,
    "retour_depot": true
  },
  "genere_le": "2026-12-17 10:00:00"
}
```

| Champ | Type | Rôle |
|---|---|---|
| `mission_id` | string | Clé unique de la mission (`msn-` + 8 hex) |
| `type` | string | `collecte` |
| `robot_id` | string | Robot cible |
| `tournee_id`, `tournee_code`, `camion`, `date` | — | Références tournée |
| `points[]` | liste | Points ordonnés à visiter |
| `points[].ordre` | int | Ordre de passage (1-based) |
| `points[].bac_id`, `code`, `nom`, `quartier` | — | Identification du bac |
| `points[].latitude`, `longitude` | float | Position GPS |
| `points[].niveau_pct` | int | Remplissage au moment de la génération |
| `points[].priorite` | float | Score de priorité (0–1) |
| `points[].collecte` | bool | Déjà collecté ou non |
| `parametres` | objet | Vitesse max, rayon de collecte, retour au dépôt |
| `genere_le` | string | Horodatage UTC |

### Message de télémétrie

```json
{"robot_id": "robot-01", "latitude": -18.8992, "longitude": 47.5231, "batterie": 74, "statut": "en_mission"}
```

### Message de statut

```json
{"statut": "en_cours"}
```

---

## 4. Flux d'intégration type

### 4.1 Robot (brique 2) — boucle complète

> **Simulateur prêt à l'emploi** : `robot_sim.py` (à la racine du dépôt, stdlib uniquement) exécute exactement cette boucle.
>
> ```bash
> python robot_sim.py                                   # première mission planifiée, http://localhost:5000
> python robot_sim.py --base-url http://localhost:5056  # instance Docker sécurisée
> python robot_sim.py --mission msn-a1b2c3d4 --speed 300 --interval 0.2
> ```
>
> Il part de la dernière télémétrie connue du robot (`GET /api/v1/telemetrie/<robot_id>`, sinon dépôt `-18.8992, 47.5231`), interpole la position le long de chaque segment en ligne droite, publie `POST /api/v1/telemetrie` à chaque pas (batterie décroissante, `--drain` par télémesure), puis passe la mission en `terminee`. `--speed` (défaut 80 m/s) et `--interval` (défaut 0,5 s) sont accélérés pour la démonstration ; `--interval 0` exécute la boucle sans attente. En cas d'interruption (`Ctrl+C`), la mission reste `en_cours` et peut être reprise en relançant le script.

```bash
KEY="ecotana-robot-key-2026"
BASE="http://localhost:5000/api/v1"

# 1. récupérer les missions à exécuter
curl -s -H "X-API-Key: $KEY" "$BASE/missions?statut=planifiee"

# 2. lire une mission
curl -s -H "X-API-Key: $KEY" "$BASE/missions/msn-a1b2c3d4"

# 3. démarrer
curl -s -X POST -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"statut":"en_cours"}' "$BASE/missions/msn-a1b2c3d4/statut"

# 4. publier la position (à répéter pendant le trajet)
curl -s -X POST -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"robot_id":"robot-01","latitude":-18.8992,"longitude":47.5231,"batterie":74}' \
  "$BASE/telemetrie"

# 5. terminer
curl -s -X POST -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"statut":"terminee"}' "$BASE/missions/msn-a1b2c3d4/statut"
```

Le robot apparaît ensuite sur la carte (`/dashboard`, `/`) comme un carré bleu ; sa mission et son statut sont visibles dans `/missions`.

### 4.2 Algorithme (brique 1) — pousser une mission optimisée

```bash
curl -s -H "X-API-Key: ecotana-robot-key-2026" "$BASE/bacs?seuil=60" > bacs.json
# ... calcul des tournées (OR-Tools, NetworkX, etc.) ...
curl -s -X POST -H "X-API-Key: ecotana-robot-key-2026" -H "Content-Type: application/json" \
  -d @mission_optimisee.json "$BASE/missions"
```

Le corps doit contenir au minimum `points` (liste non vide) ; `mission_id` est généré s'il manque.

### 4.3 Commande depuis l'interface

Sur `/tournees/<id>` : bouton **« Générer la mission robot »** → crée une mission `planifiee` avec les bacs ordonnés de la tournée (`POST /tournees/<id>/mission`, protégé par CSRF et par les droits en mode sécurisé). Le bouton **« Valider et clôturer »** passe la tournée en `terminee`, marque les bacs collectés et les remet à 0 %.

---

## 5. Limites connues de l'API

- La création libre de mission (`POST /api/v1/missions`) ne valide que la présence d'une liste `points` non vide ; les champs des points ne sont pas typés strictement (souplesse pour l'équipe Algorithmique). Les missions générées par l'interface suivent le schéma §3.
- Les transitions de statut ne forment pas une machine à états stricte : tout statut autorisé est accepté à tout moment.
- `robot_sim.py` est un simulateur cinématique simple (ligne droite, sans obstacles ni physique) destiné à tester l'intégration ; un robot PyBullet/Webots remplace le déplacement par sa propre simulation tout en gardant les mêmes appels API.
- Pas de pagination sur les listes (volumes du quartier pilote : 40 bacs, 6 tournées).
- L'API est en HTTP en local ; activer `ECOTANA_HTTPS=1` en mode sécurisé pour TLS auto-signé.
- En mode vulnérable, le filtre `statut` de `GET /api/v1/missions` est injectable (démonstration SQLi) ; la clé API y est également exposée via `/debug` et `/backup/`.
