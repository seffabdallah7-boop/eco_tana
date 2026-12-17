# EcoTanà — Tanà Propre & Sûre

Plateforme web du jumeau numérique d'un quartier d'Antananarivo pour l'Orion Hackathon.
Elle relie les **bacs connectés**, les **tournées de collecte**, les **signalements terrain**, le **robot virtuel** (via une API JSON) et la **sécurité** de la plateforme, avec deux modes commutables : **vulnérable** (laboratoire d'attaque) et **sécurisé** (version durcie).

| | |
|---|---|
| **Stack** | Python 3.12+, Flask 3, SQLite, Jinja2, bcrypt, pyotp, Docker |
| **Modes** | `vulnerable` (défaut) ou `secure` via `ECOTANA_MODE` |
| **Port** | `5000` (Docker et local) |
| **Tests** | 21 tests pytest — `pytest tests/ -q` |
| **Comptes de démo** | `admin/admin123`, `agent1/123456`, … (voir plus bas) |
| **Documentation** | [Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Sécurité](docs/SECURITE.md) · [Guide de démo](docs/GUIDE_DEMO.md) |

---

## 1. Contexte et objectif

À Antananarivo, la gestion des déchets souffre de bacs débordants, de dépôts sauvages et de canaux bouchés qui aggravent les inondations. Les tournées suivent l'habitude plutôt que les données. Le défi **« Tanà Propre & Sûre »** demande de construire en 48 h le jumeau numérique d'un quartier :

1. **Cerveau (Algorithmique)** — prévoir les volumes, optimiser les tournées, prioriser les points noirs.
2. **Robot virtuel (Robotique)** — exécuter les missions JSON dans un monde simulé et publier sa position.
3. **Bouclier (Cybersécurité)** — attaquer puis durcir la plateforme web **EcoTanà** qui relie le tout.

Ce dépôt livre la brique **EcoTanà** : l'application web commune, volontairement vulnérable pour le labo Red Team, et sa version corrigée pour la phase Blue Team. Elle expose aussi l'API JSON qui permet aux briques 1 et 2 de s'y connecter.

---

## 2. Fonctionnalités

- **Tableau de bord** : indicateurs clés (bacs suivis, bacs critiques, tournées actives, signalements ouverts), carte interactive **Leaflet + OpenStreetMap** du quartier (40 bacs + position des robots, popups, zoom et **bouton plein écran** ; repli schématique SVG si le fond de carte est indisponible), classement des points noirs prioritaires.
- **Bacs connectés** : liste filtrable, fiche détaillée (niveau, prévision 24 h, proximité canal/école, dernière collecte), mise à jour manuelle du niveau (simule un capteur ultrason/poids), score de priorité.
- **Tournées** : création avec sélection des bacs, distance estimée automatiquement (Haversine × 1,25), validation (clôture + remise à zéro des bacs collectés), suppression, génération d'une **mission JSON** pour le robot.
- **Signalements terrain** : dépôts sauvages, bacs débordants, canaux bouchés, autres ; suivi de statut (`nouveau`, `en_cours`, `traite`).
- **Agents** : annuaire, fiches, création/modification/suppression (admin), rôles `agent`, `responsable`, `admin`.
- **Missions & API robot** : API REST JSON authentifiée par clé (`X-API-Key`) pour lire les bacs, les tournées, les missions, mettre à jour le statut d'une mission et publier la télémétrie du robot.
- **Simulateur de robot** : `robot_sim.py` (Python, sans dépendance) joue le rôle du robot : il récupère une mission planifiée via l'API, passe son statut en `en_cours`, se déplace en ligne droite entre les points en publiant sa télémétrie (position, batterie), puis la clôture en `terminee` — on voit le carré bleu bouger sur la carte.
- **Journal d'audit** : connexions, actions sensibles, accès refusés, appels API.
- **Mon profil** : changement de mot de passe, activation de la double authentification TOTP (mode sécurisé).
- **Guide intégré** : `/guide` — commandes de lancement, scénarios d'attaque/défense, schéma d'API.
- **Modes commutables** : la même base de code sert de cible d'attaque (mode vulnérable) ou de plateforme durcie (mode sécurisé).

---

## 3. Architecture en un coup d'œil

```
                 +-----------------------------+
                 |   Cerveau (Algorithmique)   |
                 |  prévisions + tournées      |
                 +--------------+--------------+
                                | missions JSON (POST /api/v1/missions)
                                v
+----------------+     +------------------+     +---------------------+
|  Navigateur    |---->|     EcoTanà      |<----|  Robot virtuel      |
|  agents /      |     |  Flask + SQLite  |     |  GET /missions      |
|  commune       |     |  (Docker)        |     |  POST /telemetrie   |
+----------------+     +------------------+     +---------------------+
                                |
                                | API JSON, journal, sauvegardes, debug
                                v
                      Mode VULNERABLE <---> Mode SÉCURISÉ
                      (Red Team / labo)     (Blue Team / défense)
```

Détail complet : [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## 4. Démarrage rapide

### 4.1 Avec Docker (recommandé)

```bash
# Mode vulnérable (défaut) — http://localhost:5000
docker compose up --build

# Mode sécurisé — http://localhost:5000
ECOTANA_MODE=secure docker compose up --build

# Repartir d'une base neuve
docker compose down -v

# Port différent
ECOTANA_PORT=8080 docker compose up --build

# Pare-feu applicatif optionnel (ModSecurity + OWASP CRS) sur le port 8080
docker compose -f docker-compose.yml -f docker-compose.waf.yml up --build

# Vérifier l'état
curl http://localhost:5000/healthz
```

La base SQLite est stockée dans le volume `ecotana_data` (fichier `/data/ecotana.db` dans le conteneur).

### 4.2 En local (sans Docker)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt pytest

# Mode vulnérable (défaut)
python run.py                       # http://localhost:5000

# Mode sécurisé
ECOTANA_MODE=secure python run.py

# Base locale par défaut : ./instance/ecotana.db
# Changer de base : ECOTANA_DB=/chemin/ecotana.db python run.py
```

### 4.3 Variables d'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `ECOTANA_MODE` | `vulnerable` | `vulnerable` ou `secure` |
| `PORT` | `5000` | Port d'écoute interne |
| `ECOTANA_DB` | `instance/ecotana.db` (local) / `/data/ecotana.db` (Docker) | Chemin SQLite |
| `SECRET_KEY` | faible en vulnérable, aléatoire généré en sécurisé | Clé de signature des sessions |
| `ECOTANA_API_KEY` | `ecotana-robot-key-2026` | Clé API robot (`X-API-Key`) |
| `ECOTANA_HTTPS` | `0` | `1` active TLS auto-signé (mode sécurisé, Flask `adhoc`) |
| `ECOTANA_BCRYPT_ROUNDS` | `12` | Coût bcrypt (les tests utilisent 4) |
| `ECOTANA_PORT` | `5000` | Port publié par Docker Compose (hôte) |
| `ECOTANA_WAF_PORT` | `8080` | Port publié par le WAF optionnel |

Exemple de fichier : `.env.example`.

---

## 5. Comptes de démonstration

| Id | Identifiant | Mot de passe | Rôle | Zone |
|---|---|---|---|---|
| 1 | `admin` | `admin123` | admin | Centrale |
| 2 | `responsable` | `tanana2024` | responsable | Commune urbaine |
| 3 | `agent1` | `123456` | agent | Analakely |
| 4 | `agent2` | `azerty` | agent | Isotry |
| 5 | `agent3` | `password` | agent | Mahamasina |
| 6 | `agent4` | `0000` | agent | Ankorondrano |

- En mode **vulnérable**, ces comptes (et leurs mots de passe faibles) sont affichés sur la page de connexion.
- En mode **sécurisé**, les mots de passe sont hachés en bcrypt et la politique impose 12 caractères minimum, majuscule, minuscule, chiffre et caractère spécial pour toute création/changement.
- Les identifiants `1..6` sont utiles pour les démonstrations IDOR (`/agents/1` depuis `agent1`).

---

## 6. Pages et points d'entrée

| URL | Accès | Description |
|---|---|---|
| `/` | public | Accueil : indicateurs, carte, derniers signalements |
| `/login`, `/logout` | public | Connexion / déconnexion |
| `/login/2fa` | public | Vérification TOTP (si activée) |
| `/dashboard` | connecté | Tableau de bord, priorités, carte, tournées |
| `/bacs`, `/bacs/<id>` | connecté | Liste/filtre et fiche d'un bac |
| `/tournees`, `/tournees/<id>`, `/tournees/nouvelle` | connecté | Tournées, détail, création |
| `/signalements` | connecté | Liste et nouveau signalement |
| `/agents`, `/agents/<id>` | connecté (admin en sécurisé) | Agents ; la fiche est la cible IDOR |
| `/missions` | connecté | Missions JSON et exemples API |
| `/journal` | admin | Journal d'audit (200 derniers événements) |
| `/profil` | connecté | Profil, mot de passe, 2FA (sécurisé) |
| `/guide` | public | Guide du hackathon intégré |
| `/debug` | public **en vulnérable uniquement** | Configuration exposée (vulnérabilité) |
| `/backup/`, `/backup/ecotana_backup.sql` | public **en vulnérable uniquement** | Répertoire de sauvegarde exposé (vulnérabilité) |
| `/healthz` | public | `{"status":"ok","app":"EcoTana","mode":"..."}` |
| `/api/v1/...` | clé API | API JSON (voir [docs/API.md](docs/API.md)) |

---

## 7. Structure du projet

```text
.
├── README.md                     Ce document
├── docs/
│   ├── ARCHITECTURE.md           Architecture, modèle de données, démarche de création
│   ├── API.md                    API JSON, schémas de messages, intégration robot/algo
│   ├── SECURITE.md               Les 6 failles : exploitation, défense, OWASP, CVSS, re-test
│   └── GUIDE_DEMO.md             Scénario de démonstration et répartition des rôles
├── requirements.txt              Flask, bcrypt, pyotp, cryptography
├── run.py                        Point d'entrée local (TLS adhoc si ECOTANA_HTTPS=1 en sécurisé)
├── robot_sim.py                  Simulateur de robot (client API : missions, statut, télémétrie)
├── Dockerfile                    Image python:3.12-slim, utilisateur non-root, volume /data
├── docker-compose.yml            Service ecotana + volume + healthcheck
├── docker-compose.waf.yml        Profil optionnel WAF ModSecurity/OWASP CRS
├── .env.example                  Modèle de variables d'environnement
├── ecotana/
│   ├── __init__.py               Fabrique d'application, configuration, hooks, erreurs
│   ├── config (dans __init__)    Sélection du mode, cookies, bcrypt, API key
│   ├── db.py                     Connexion SQLite, requêtes, schéma
│   ├── schema.sql                Tables, index
│   ├── domain.py                 Scores de priorité, Haversine, payload de mission
│   ├── security.py               CSRF, en-têtes, hachage, sanitisation, audit, rate limit
│   ├── seed.py                   Jeu de données simulé (40 bacs…), sauvegarde, bascule de mode
│   ├── auth.py                   Connexion, 2FA, profil, mot de passe, déconnexion
│   ├── views.py                  Pages HTML et actions métier
│   ├── api.py                    API JSON /api/v1 (clé API)
│   ├── templates/                22 templates Jinja2
│   └── static/
│       ├── app.css               Feuille de style (aucun CDN, aucune ressource externe)
│       ├── map.js                Initialisation Leaflet (bacs, robots, popups, repli hors-ligne)
│       └── vendor/leaflet/       Leaflet 1.9.4 embarqué (JS, CSS, images, licence BSD-2)
└── tests/
    ├── conftest.py               Fixtures des deux modes, helpers CSRF/login
    └── test_security.py          21 tests (attaques, défenses, API, 2FA, pages)
```

---

## 8. Jeu de données simulé

Généré de façon **déterministe** (`random.Random(2026)`) au premier démarrage, stocké dans SQLite :

- **40 bacs** `BAC-001` à `BAC-040`, répartis dans **10 quartiers** d'Antananarivo (Analakely, Tsaralalàna, Behoririka, Andravoahangy, Isotry, 67 Ha, Mahamasina, Ankorondrano, Ambohipo, Antanimena), 4 bacs par quartier, coordonnées GPS autour du quartier.
- Chaque bac : capacité (120/240/360/660 L), niveau 4–100 %, prévision à 24 h, dernière collecte (0–9 jours), proximité canal (~30 %), proximité école (~25 %), statut (`actif`, un bac en `maintenance`).
- **6 agents** (admin, responsable, 4 agents).
- **6 tournées** : 2 terminées, 1 en cours, 3 planifiées, 6 bacs chacune, distance estimée.
- **5 signalements** initiaux.
- **2 missions robot** (une terminée, une planifiée) au format JSON commun.
- **1 télémétrie robot** (`robot-01`) pour afficher le robot sur la carte.
- **Sauvegarde SQL** `backup/ecotana_backup.sql` générée en mode vulnérable (mots de passe en clair, clés, INSERT).

### Score de priorité d'un point noir

Implémenté dans `ecotana/domain.py` (`priorite_bac`) :

```text
score = 0.60 × (niveau_pct / 100)
      + 0.15 × (canal_proche ? 1 : 0)
      + 0.15 × (ecole_proche ? 1 : 0)
      + 0.10 × min(1, jours_depuis_derniere_collecte / 14)
```

Ce score est affiché sur le tableau de bord, la fiche bac et inclus dans chaque point de mission (`"priorite"`). Il donne une base que l'équipe Algorithmique peut remplacer par son propre modèle.

---

## 9. API JSON (résumé)

Authentification : en-tête `X-API-Key: ecotana-robot-key-2026` (valeur configurable).

| Méthode | Endpoint | Rôle |
|---|---|---|
| GET | `/api/v1/bacs` | Liste des 40 bacs (`?seuil=80` pour filtrer) |
| GET | `/api/v1/tournees` | Tournées avec leurs bacs |
| GET | `/api/v1/missions` | Missions (`?statut=planifiee`) |
| GET | `/api/v1/missions/<mission_uid>` | Détail d'une mission |
| POST | `/api/v1/missions` | Créer une mission (algorithme) |
| POST | `/api/v1/missions/<mission_uid>/statut` | Mettre à jour le statut (robot) |
| POST | `/api/v1/telemetrie` | Publier la position du robot |
| GET | `/api/v1/telemetrie/<robot_id>` | Dernière position connue |

Exemple :

```bash
curl -H "X-API-Key: ecotana-robot-key-2026" http://localhost:5000/api/v1/bacs?seuil=80
curl -H "X-API-Key: ecotana-robot-key-2026" http://localhost:5000/api/v1/missions?statut=planifiee
```

### Tester le robot avec le simulateur fourni

Générer une mission depuis une tournée dans l'interface (`/tournees/<id>` → « Générer la mission robot »), puis lancer :

```bash
python robot_sim.py                                       # cible http://localhost:5000, robot-01
python robot_sim.py --base-url http://localhost:5056      # autre instance (Docker sécurisé)
python robot_sim.py --speed 300 --interval 0.2            # démo plus rapide
python robot_sim.py --mission msn-a1b2c3d4                # mission précise
```

Le simulateur se place à la dernière position connue du robot, roule vers chaque point de `payload.points`, publie la télémétrie (batterie décroissante) et clôt la mission (`terminee`, ce qui passe aussi la tournée liée en `terminee`). La remise à zéro des bacs reste l'action « Valider et clôturer » de l'interface. Options disponibles : `python robot_sim.py --help`. Aucune dépendance externe (stdlib uniquement).

Schémas complets, codes d'erreur et flux d'intégration : [docs/API.md](docs/API.md).

---

## 10. Les deux modes de sécurité

| | Mode vulnérable | Mode sécurisé |
|---|---|---|
| Badge d'interface | `VULNÉRABLE` (rouge) | `SÉCURISÉ` (vert) |
| Activation | défaut / `ECOTANA_MODE=vulnerable` | `ECOTANA_MODE=secure` |
| Mots de passe | clair + MD5 dans `agents` | bcrypt, `password_plain` NULL |
| Requêtes SQL | concaténation sur login, recherche bacs, filtre missions API | requêtes préparées partout |
| XSS | sortie brute (`rich` filter) | échappement Jinja + `strip_tags` + CSP |
| CSRF | aucun jeton | jeton en session sur tout POST + formulaire de confirmation |
| Cookies | sans HttpOnly, sans SameSite | `HttpOnly`, `SameSite=Lax`, `Secure` si HTTPS |
| Authentification | messages distincts, pas de limite | message générique, verrouillage 5 échecs/15 min, limite 10/min/IP, 2FA TOTP |
| Contrôle d'accès | tout agent voit/modifie tout | vérifications serveur (self/admin) |
| Configuration | `/debug`, `/backup/`, sauvegarde SQL exposés | 404, sauvegarde supprimée |
| En-têtes | aucun en-tête de sécurité | CSP, nosniff, X-Frame-Options, Referrer-Policy, Permissions-Policy, HSTS si HTTPS |
| Journal | journalisation basique | journalisation des tentatives, refus, actions |

Détail des failles, preuves d'exploitation, défenses et re-tests : [docs/SECURITE.md](docs/SECURITE.md).

---

## 11. Tests

```bash
source .venv/bin/activate
pytest tests/ -q
```

Résultat attendu : **21 passed**. Couverture :

- SQLi login (vulnérable contourné, sécurisé bloqué)
- XSS stocké (exécuté vs échappé + CSP)
- CSRF suppression de tournée (acceptée vs 403/confirmation)
- Authentification faible (messages, verrouillage, 429)
- IDOR fiche agent (200 vs 403)
- Mauvaise configuration (`/debug`, `/backup`, en-têtes, cookies)
- Stockage des mots de passe (clair/MD5 vs bcrypt)
- API : auth clé, création/lecture/statut de mission, télémétrie, filtrage, SQLi sur `?statut=`
- 2FA TOTP (connexion complète en deux étapes)
- Génération de mission depuis une tournée
- Chargement des 15 pages principales dans les deux modes

---

## 12. Limites assumées et perspectives

- **Serveur de développement Flask** : suffisant pour le labo et la démonstration ; en production, utiliser Gunicorn/Waitress derrière un reverse proxy TLS.
- **SQLite** : simple et portable pour 48 h ; pour un déploiement multi-communes, migrer vers PostgreSQL.
- **Rate limiting en mémoire** : réinitialisé au redémarrage du processus ; un stockage Redis serait plus robuste.
- **WAF optionnel** (`docker-compose.waf.yml`) : fourni comme profil séparé, à valider dans votre environnement (image OWASP ModSecurity CRS).
- **HTTPS** : désactivé par défaut en local ; `ECOTANA_HTTPS=1` en mode sécurisé active un certificat auto-signé (Flask `adhoc`, dépendance `cryptography`).
- **Briques 1 et 2** : la plateforme fournit les données (40 bacs, niveaux, prévisions) et l'API missions/télémétrie ; l'algorithme d'optimisation (OR-Tools, NetworkX…) et le simulateur robot (PyBullet, Webots…) restent à brancher par les équipes concernées via [docs/API.md](docs/API.md).
- **Fond de carte OpenStreetMap** : la carte interactive charge ses tuiles depuis `tile.openstreetmap.org` (domaine autorisé dans la CSP `img-src` en mode sécurisé) ; sans Internet, un schéma SVG de secours s'affiche automatiquement. Leaflet est embarqué localement (aucun CDN).
- **Bascule de mode sur une base existante** : en sécurisé, les mots de passe en clair sont hachés puis effacés ; en repassant en vulnérable, seuls les comptes de démonstration retrouvent leur mot de passe en clair (les comptes créés en sécurisé n'ont pas de clair). Pour un état propre : `docker compose down -v` ou supprimer `instance/`.

---

## 13. Règle éthique

Toutes les attaques décrites dans ce dépôt visent **uniquement EcoTanà**, dans le laboratoire local fourni. Toutes les données sont simulées. Toute attaque vers un autre réseau, un équipement ou un compte réel entraîne la disqualification immédiate.

---

## 14. Correspondance avec les rôles de l'équipe (7 personnes)

| # | Rôle | Utilisation du dépôt |
|---|---|---|
| 1 | Leader / chef de projet | Plan de sprint, roadmap, arbitrages (`docs/GUIDE_DEMO.md`) |
| 2 | Communication | Captures, pitch 7 min, identité visuelle (UI EcoTanà) |
| 3 | Marketing & finance | Bénéficiaires (commune, agents, habitants), coûts, modèle économique |
| 4 | Tech Lead | Architecture (`docs/ARCHITECTURE.md`), revue de code |
| 5 | Développeur principal | Selon thème : algorithme / robot / Red Team (attaques) |
| 6 | Simulation & intégration | Docker, données, API missions/télémétrie, Blue Team (défenses) |
| 7 | Qualité & documentation | `pytest`, `docs/SECURITE.md`, scénario de démo |

---

## 15. Licence et crédits

Projet réalisé pour l'Orion Hackathon — Orion University, défi **« Tanà Propre & Sûre »**.
Données simulées ; aucune donnée personnelle réelle.
