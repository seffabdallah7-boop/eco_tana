# Architecture et démarche de création

Ce document décrit comment EcoTanà est construit : choix techniques, modules, modèle de données, cycle d'une requête, mécanique de bascule entre modes et démarche de création du projet.

---

## 1. Vue d'ensemble

EcoTanà est une application web **monolithe Flask** accompagnée d'une base **SQLite**. Elle sert trois publics :

1. **Agents et responsables de la commune** — interface HTML : tableau de bord, bacs, tournées, signalements, missions.
2. **La brique Algorithmique (cerveau)** — consomme les données des bacs (`GET /api/v1/bacs`) et pousse des missions optimisées (`POST /api/v1/missions`).
3. **La brique Robotique (robot virtuel)** — lit les missions (`GET /api/v1/missions`), publie sa position (`POST /api/v1/telemetrie`) et le statut des missions.

La **brique Cybersécurité** utilise la même application dans deux modes :

- `vulnerable` : cible d'attaque volontairement faillible (Red Team).
- `secure` : version durcie pour la défense (Blue Team).

```
                        +------------------------------+
                        |  Brique 1 — Algorithmique    |
                        |  NumPy/pandas/OR-Tools       |
                        +--------------+---------------+
                                       |
                     POST /api/v1/missions (X-API-Key)
                                       v
+---------------------+     +---------------------+     +----------------------+
|  Navigateur agents  |---->|      EcoTanà        |<----| Brique 2 — Robot     |
|  HTML/CSS (Jinja2)  |     | Flask 3 + SQLite    |     | PyBullet/Webots...   |
|  ou outils (curl,   |     | Docker / venv       |     | GET /missions        |
|  sqlmap, ZAP...)    |     |                     |     | POST /telemetrie     |
+---------------------+     +----------+----------+     +----------------------+
                                       |
                                 SQLite volume
                         (bacs, agents, tournées, missions,
                          signalements, télémétrie, journal)
```

---

## 2. Choix technologiques

| Choix | Justification |
|---|---|
| **Flask 3** | Léger, lisible, démarre en une commande, facile à auditer et à modifier pendant un hackathon. Les failles intentionnelles (SQL concaténé, `|safe`, absence de CSRF) sont explicites et démontrables. |
| **SQLite** | Zéro service externe, un seul fichier dans un volume Docker, sauvegarde facile à exposer (vulnérabilité de misconfiguration). |
| **Jinja2** | Auto-échappement par défaut : la défense XSS consiste à l'utiliser correctement (`rich` filter) + CSP ; la faille consiste à forcer `Markup`. |
| **bcrypt** | Recommandé par l'énoncé (« hachage fort ») ; coût configurable (`ECOTANA_BCRYPT_ROUNDS`). |
| **pyotp** | Double authentification TOTP standard (RFC 6238), sans dépendance lourde. |
| **Docker / Compose** | Livraison reproductible en une commande, cohérent avec l'énoncé ; healthcheck intégré ; WAF optionnel. |
| **Leaflet 1.9.4 embarqué + tuiles OpenStreetMap** | Carte interactive réelle (zoom, marqueurs, popups) sans CDN ni clé API : Leaflet est copié dans `static/vendor/leaflet/` (BSD-2) et chargé en `defer` ; la CSP `script-src 'self'` et `style-src 'self'` reste respectée, seules les tuiles OSM sont autorisées dans `img-src`. Un schéma SVG côté serveur sert de repli automatique si les tuiles échouent. |
| **pytest** | 21 tests automatisés vérifient que chaque faille existe en vulnérable et échoue en sécurisé. |

---

## 3. Démarche de création

Le projet a été construit dans cet ordre :

1. **Cadrage** — lecture de l'énoncé « Tanà Propre & Sûre », choix du périmètre : la plateforme web EcoTanà (brique 3) puisqu'elle relie les trois thèmes. Trois décisions validées : Flask + SQLite, Docker, modes vulnérable/sécurisé commutables via variable d'environnement.
2. **Modèle de données** — `schema.sql` : 9 tables (`meta`, `agents`, `bacs`, `tournees`, `tournee_bacs`, `signalements`, `missions`, `robot_telemetrie`, `journal`), contraintes de clés étrangères, index.
3. **Jeu de données** — `seed.py` génère 40 bacs déterministes (graine 2026) répartis dans 10 quartiers d'Antananarivo, 6 agents, 6 tournées, 5 signalements, 2 missions, 1 télémétrie. La sauvegarde SQL est générée en mode vulnérable.
4. **Moteur de sécurité commutable** — `security.py` : `is_secure()`, CSRF, en-têtes, hachage, politique de mot de passe, `strip_tags`, `rich_text`, journal, limitation de débit. `seed.py::sync_security_mode()` réconcilie la base avec le mode courant (conversion des mots de passe, suppression/création de la sauvegarde).
5. **Backend** — `auth.py` (connexion vulnérable par SQL concaténé vs sécurisée par requête préparée + bcrypt + verrouillage + TOTP), `views.py` (pages et actions), `api.py` (API JSON à clé).
6. **Frontend** — 22 templates Jinja2, feuille de style `static/app.css`, carte interactive Leaflet/OpenStreetMap (`static/map.js` + `static/vendor/leaflet/`, bouton plein écran). Aucun JavaScript inline (compatibilité CSP).
7. **Conteneurisation** — `Dockerfile` (python:3.12-slim, utilisateur non-root `ecotana`, volume `/data`), `docker-compose.yml` (healthcheck, volume nommé), `docker-compose.waf.yml` (profil WAF).
8. **Tests** — `tests/test_security.py` : fixtures recréant une base neuve par mode, helpers CSRF/login, 21 tests couvrant les 6 attaques, l'API, la 2FA et le rendu des pages.
9. **Vérification** — `pytest` (21 passed), build Docker, smoke tests `curl` en vulnérable et en sécurisé (SQLi 302/200 vs 401/403, `/debug` 200 vs 404, `/backup` 200 vs 404, CSP absente vs présente, IDOR 200 vs 403, CSRF supprimé vs 403).

---

## 4. Modules Python

### `ecotana/__init__.py` — fabrique d'application

- `create_app(mode=None, db_path=None, backup_dir=None, testing=False, bcrypt_rounds=None)`.
- Détermine le mode (`vulnerable` par défaut), la base, la clé secrète (faible en vulnérable, aléatoire en sécurisé si `SECRET_KEY` vide), la clé API, HTTPS, les options de cookies.
- Enregistre les blueprints `auth`, `views`, `api`.
- Hooks : `before_request(load_user)`, `before_request(verify_csrf)`, `after_request(secure_headers)`.
- Filtres Jinja : `rich` (sortie brute en vulnérable, échappée en sécurisé), `niveau_classe`.
- Gestionnaires d'erreurs : JSON pour `/api/*`, page `erreur.html` sinon ; les exceptions non gérées sont relayées en mode test.
- Initialise la base, le seed et la synchronisation du mode au démarrage.

### `ecotana/db.py` — accès SQLite

- `get_db()` : connexion par requête (`g.db`), `row_factory=sqlite3.Row`, pragmas `foreign_keys=ON`, `busy_timeout=5000`.
- `query(sql, params=(), one=False)`, `execute(sql, params=())`, `init_db()`, `close_db()`.

### `ecotana/domain.py` — logique métier partagée

- `priorite_bac(bac)` : score pondéré (voir README §8).
- `haversine_km(...)` : distance entre deux coordonnées.
- `jours_depuis(date)` : ancienneté de la dernière collecte.
- `niveau_classe(niveau)` : `ok` (<50), `moyen` (50–79), `critique` (≥80).
- `build_mission_payload(tournee, bacs, robot_id)` : construit le JSON de mission (voir `docs/API.md`).
- `now_iso()`, `md5_hex()`.

### `ecotana/security.py` — bouclier

| Fonction | Rôle |
|---|---|
| `is_secure()` | Lit `current_app.config["SECURE"]` |
| `hash_password`, `verify_password` | bcrypt (coût configurable) |
| `password_policy_errors` | 12+ caractères, maj/min/chiffre/spécial |
| `strip_tags` | Nettoyage HTML par `HTMLParser` (mode sécurisé) |
| `rich_text` | Filtre Jinja : `Markup` en vulnérable, `escape` en sécurisé |
| `csrf_token`, `verify_csrf` | Jeton de session + vérification sur tout POST/PUT/PATCH/DELETE hors `/api/*` |
| `load_user` | Charge `g.user` depuis la session |
| `secure_headers` | CSP, nosniff, X-Frame-Options, Referrer-Policy, Permissions-Policy, HSTS si HTTPS (sécurisé seulement) |
| `log_action` | Insertion dans `journal` |
| `rate_limited` | Compteur en mémoire par clé (`app.extensions["ecotana_rate"]`) |
| `login_required`, `admin_required` | Contrôle d'accès |

Note : `load_user` ne doit **rien retourner** (un retour non `None` d'un `before_request` court-circuiterait la vue).

### `ecotana/auth.py` — authentification

- `GET/POST /login` — branche sécurisée : limite 10 tentatives/min/IP, recherche paramétrée, verrouillage 15 min après 5 échecs, bcrypt (avec hash factice pour égaliser le temps), message générique, TOTP si activé. Branche vulnérable : requête concaténée, messages distincts « Utilisateur inconnu » / « Mot de passe incorrect », aucun verrouillage.
- `GET/POST /login/2fa` — vérification TOTP (`valid_window=1`).
- `POST /logout` — journal + `session.clear()`.
- `GET /profil`, `POST /profil/mot-de-passe` — changement (bcrypt + politique en sécurisé).
- `POST /profil/2fa/activer|confirmer|desactiver` — enrôlement TOTP (sécurisé uniquement, 404 en vulnérable). Le secret en attente est stocké en session, puis validé par un code avant enregistrement en base.

### `ecotana/views.py` — pages et actions

Blueprints de routes HTML décrits dans le README §6. Points notables :

- `_carte(bacs, robots)` prépare les données de la carte : pour chaque bac et robot, coordonnées GPS (`latitude`, `longitude`) pour Leaflet + projection SVG (640×400) de repli, classe de couleur et métadonnées. Utilisée par `index()`, `dashboard()` et `bacs()` (carte des résultats filtrés).
- `_priorites(limit)` trie les bacs par score de priorité.
- `bacs()` : recherche concaténée (vulnérable) ou `LIKE` paramétré (sécurisé).
- `tournee_valider()` : passe la tournée en `terminee`, marque `collecte=1`, remet les bacs à 0 % et date la collecte.
- `tournee_supprimer()` : en sécurisé, exige `confirmation=oui` en plus du jeton CSRF.
- `tournee_mission()` : génère une mission JSON depuis les bacs ordonnés de la tournée.
- `signalements()` : stocke la description brute en vulnérable ; `strip_tags` + type whitelist en sécurisé ; rendue via le filtre `rich` sur l'accueil et la page signalements (faille XSS stockée en vulnérable).
- `agent_detail()` : IDOR en vulnérable ; en sécurisé, seul l'agent lui-même ou un admin passe (journalisation `access.denied`).
- `debug()` / `backup()` : 404 en sécurisé ; en vulnérable, exposent configuration, environnement et sauvegarde SQL.
- `healthz()` : état + mode.

### `ecotana/api.py` — API JSON

Blueprint `api` préfixé `/api/v1`. Décorateur `require_api_key` (comparaison `hmac.compare_digest` avec `API_KEY`, journalisation des refus). CSRF exempté pour ce blueprint (authentification par clé). Voir `docs/API.md`.

### `ecotana/seed.py` — données et bascule de mode

- `seed_database(force=False)` : insère agents, bacs, tournées, signalements, missions, télémétrie ; idempotent (ne fait rien si `agents` non vide sauf `force=True`).
- `write_backup()` / `remove_backup()` : génère/supprime `ecotana_backup.sql` dans `BACKUP_DIR`.
- `sync_security_mode()` :
  - sécurisé : pour chaque agent avec un clair, calcule bcrypt et met `password_plain=NULL` ; supprime la sauvegarde ;
  - vulnérable : restaure le clair des comptes de démonstration (dictionnaire `DEMO_PASSWORDS`), stocke un MD5 non salé, régénère la sauvegarde.

---

## 5. Modèle de données

```
agents 1---* tournees 1---* tournee_bacs *---1 bacs
   |                                             |
   | 1---* signalements                          | 1---* tournee_bacs
   |                                             |
   +---* journal                                (missions.tournee_id -> tournees.id)
missions *---1 tournees (SET NULL)
robot_telemetrie (indépendante, historique par robot_id)
meta (clé/valeur)
```

### Tables

| Table | Colonnes principales |
|---|---|
| `meta` | `key` PK, `value` |
| `agents` | `id`, `username` UNIQUE, `password_plain`, `password_hash`, `nom`, `role` (`agent`/`responsable`/`admin`), `zone`, `email`, `telephone`, `totp_secret`, `failed_attempts`, `locked_until`, `derniere_connexion`, `created_at` |
| `bacs` | `id`, `code` UNIQUE, `nom`, `quartier`, `latitude`, `longitude`, `capacite_l`, `niveau_pct`, `niveau_prevu_24h`, `derniere_collecte`, `canal_proche`, `ecole_proche`, `statut` |
| `tournees` | `id`, `code` UNIQUE (`T-AAAA-NNN`), `agent_id`, `date_tournee`, `heure_debut`, `zone`, `camion`, `statut` (`planifiee`/`en_cours`/`terminee`/`annulee`), `distance_km`, `created_at`, `updated_at` |
| `tournee_bacs` | `tournee_id`, `bac_id` (PK composite), `ordre`, `collecte` |
| `signalements` | `id`, `agent_id`, `type` (`depot_sauvage`/`bac_deborde`/`canal_bouche`/`autre`), `description`, `quartier`, `latitude`, `longitude`, `statut` (`nouveau`/`en_cours`/`traite`), `created_at` |
| `missions` | `id`, `mission_uid` UNIQUE, `tournee_id`, `robot_id`, `statut` (`planifiee`/`en_cours`/`terminee`/`annulee`), `payload` (JSON texte), `created_at`, `updated_at` |
| `robot_telemetrie` | `id`, `robot_id`, `latitude`, `longitude`, `batterie`, `statut`, `ts` |
| `journal` | `id`, `ts`, `agent_id`, `action`, `cible`, `ip`, `details` |

---

## 6. Cycle d'une requête

1. `load_user()` — lit `session["user_id"]` et remplit `g.user` (dict de la ligne `agents`).
2. `verify_csrf()` — en mode sécurisé, pour toute méthode mutante hors blueprint `api`, compare le champ `csrf_token` (ou en-tête `X-CSRF-Token`) au jeton de session ; sinon `403`.
3. Vue — accède à `g.user`, `query()`, `execute()` ; les contrôles d'accès utilisent `is_secure()` et le rôle.
4. `secure_headers()` — ajoute les en-têtes de sécurité en sécurisé, ou le simple marqueur `X-EcoTana-Mode: vulnerable`.
5. `close_db()` (teardown) — ferme la connexion SQLite.

### Sessions et cookies

| Attribut | Vulnérable | Sécurisé |
|---|---|---|
| `SESSION_COOKIE_HTTPONLY` | `False` | `True` |
| `SESSION_COOKIE_SAMESITE` | non défini | `Lax` |
| `SESSION_COOKIE_SECURE` | `False` | `True` si `ECOTANA_HTTPS=1` |
| Secret de session | `ecotana-secret-faible` (ou `SECRET_KEY`) | `SECRET_KEY` ou aléatoire 256 bits |
| Rotation à la connexion | non | `session.clear()` puis nouveau jeton CSRF |

---

## 7. Bascule entre modes

Le mode est porté par `ECOTANA_MODE`. Au démarrage, après `init_db()` et `seed_database()` :

- **vulnérable → sécurisé** : chaque `password_plain` non nul est haché bcrypt puis effacé ; les hash non bcrypt sont neutralisés ; `backup/` est vidé ; `/debug` et `/backup*` renvoient 404 ; cookies et en-têtes durcis.
- **sécurisé → vulnérable** : pour les comptes de démonstration (mêmes identifiants), le mot de passe connu est restauré en clair + MD5 ; la sauvegarde SQL est régénérée. Les comptes créés en sécurisé n'ont pas de clair (connexion directe impossible, mais l'injection SQL reste exploitable).
- **Recommandation pour une démo propre** : `docker compose down -v` (ou supprimer `instance/`) avant de changer de mode.

---

## 8. Frontend

- `base.html` : barre de navigation, badge de mode, messages flash, formulaire de déconnexion avec jeton CSRF, chargement du CSS Leaflet local avant `app.css`.
- `_map.html` : carte interactive Leaflet — conteneur `.leaflet-map` portant les données en attributs `data-map-points` / `data-map-robots` (JSON échappé par `tojson`), légende, et repli `.map-fallback` (même schéma SVG qu'auparavant : `<circle>` colorés par classe, `<rect>` robot) affiché automatiquement si les tuiles OSM échouent. Charge `vendor/leaflet/leaflet.js` puis `map.js` en `defer`. Utilisée sur l'accueil, le tableau de bord et la page bacs.
- `static/map.js` : initialise chaque carte (`L.map`, fond OSM `https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png`, `fitBounds` sur les points), place les bacs en `L.circleMarker` colorés (vert < 50 %, orange 50–79 %, rouge ≥ 80 %) avec tooltip et popup (nom, niveau, lien fiche), les robots en marqueur carré bleu, construit les contenus de popup en DOM (`textContent`, pas d'injection HTML), détecte les erreurs de tuiles et bascule sur le repli SVG.
- **Plein écran** : contrôle Leaflet personnalisé ajouté en haut à droite de la carte (`addFullscreenControl`). Le bouton (`button.map-fullscreen-btn`, icône SVG en `data:` URI dans `app.css`) appelle l'API Fullscreen du navigateur sur `.map-wrap` (carte + légende), bascule l'icône via l'événement `fullscreenchange` et relance `map.invalidateSize()` ; la règle `.map-wrap:fullscreen` étend la carte sur tout l'écran. Aucun plugin externe, aucun script inline.
- Pages : `index`, `dashboard`, `login`, `login_2fa`, `bacs`, `bac_detail`, `tournees`, `tournee_form`, `tournee_detail`, `signalements`, `agents`, `agent_detail`, `agent_form`, `profil`, `missions`, `journal`, `guide`, `debug`, `backup_listing`, `erreur`.
- **Contrainte CSP** : pas de `style="..."`, pas de `<script>` inline, pas de CDN. Toute la mise en forme est dans `app.css` ; les attributs SVG utilisent des classes. Leaflet est servi localement et piloté par `map.js` (fichier externe) : la CSP `script-src 'self'; style-src 'self'` s'applique sans exception ; `img-src` autorise `'self'`, `data:` et les tuiles `https://*.tile.openstreetmap.org` / `https://tile.openstreetmap.org`.
- Le filtre `rich` n'est utilisé que pour les descriptions de signalements — c'est le seul puits volontairement non échappé en mode vulnérable.

---

## 9. Conteneurisation

- **Dockerfile** : `python:3.12-slim`, installation des dépendances, copie du code, utilisateur non-root `ecotana` (uid 1000), volume `/data`, `CMD ["python", "run.py"]`.
- **docker-compose.yml** : port `${ECOTANA_PORT:-5000}:5000`, variables d'environnement, volume nommé `ecotana_data` monté sur `/data`, healthcheck Python sur `/healthz`, `restart: unless-stopped`.
- **docker-compose.waf.yml** : ajoute `owasp/modsecurity-crs:nginx-alpine` devant l'application (`BACKEND=http://ecotana:5000`, port publié `8080`). Profil optionnel à valider dans votre environnement.
- **TLS** : `ECOTANA_HTTPS=1` + mode sécurisé déclenche `ssl_context="adhoc"` dans `run.py` (certificat auto-signé, `cryptography` requis).

---

## 10. Tests

- `tests/conftest.py` : fixtures `vuln_app` et `secure_app` (base temporaire, `bcrypt_rounds=4`), helpers `csrf_from`, `login`, `logged_in`, `tournee_count`.
- `tests/test_security.py` : 21 tests (voir README §11).
- Lancer : `pytest tests/ -q`.

Stratégie : chaque faille est testée **dans les deux modes** avec la même requête — succès attendu en vulnérable, refus attendu en sécurisé.

---

## 11. Perspectives d'intégration

- **Brique 1** : remplacer `priorite_bac` par le modèle de prévision (scikit-learn) et les tournées par OR-Tools/NetworkX ; pousser le résultat via `POST /api/v1/missions` avec `points` ordonnés.
- **Brique 2** : le simulateur lit `GET /api/v1/missions?statut=planifiee`, passe la mission en `en_cours`, publie `POST /api/v1/telemetrie` à chaque pas, puis `terminee` (ce qui clôture la tournée liée). Le dépôt fournit `robot_sim.py` (stdlib uniquement) qui implémente cette boucle avec interpolation en ligne droite entre les points, batterie décroissante et reprise après interruption ; la brique robot (PyBullet/Webots) peut le remplacer en conservant les mêmes appels API.
- **Brique 3** : ajouter un WAF, un reverse proxy TLS, des tests d'intrusion automatisés (ZAP baseline) et un rapport CVSS final.
