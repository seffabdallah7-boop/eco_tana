# Guide de démonstration — EcoTanà

Scénario prêt à jouer pour la soutenance : **7 minutes de pitch + démonstration**, du lancement de la plateforme à la bascule vulnérable → sécurisé, avec les commandes exactes et les résultats attendus.

---

## 1. Avant de commencer (J-1 et 15 min avant)

### Matériel

- Docker + Docker Compose (ou Python 3.12+ et le venv du projet).
- Un navigateur avec **deux profils** : un profil « admin/responsable », un profil « agent1 » (ou fenêtre privée) pour montrer l'IDOR et le CSRF sans se déconnecter sans cesse.
- Un terminal avec `curl` (optionnel : `sqlmap`, `python3 -m http.server`).
- Connexion Internet pour les tuiles OpenStreetMap de la carte (en cas d'échec, un schéma SVG de secours s'affiche automatiquement — les points restent visibles).
- Port `5000` libre ; pour le WAF optionnel, port `8080`.

### Reset propre

```bash
cd "/home/seff/Documents/ORION/Master II/Hakcaton"
docker compose down -v          # supprime la base et repart du seed
```

### Lancement

```bash
# Mode VULNÉRABLE (cible)
ECOTANA_MODE=vulnerable docker compose up --build
# -> http://localhost:5000

# Mode SÉCURISÉ (défense)
docker compose down -v
ECOTANA_MODE=secure docker compose up --build
# -> http://localhost:5000
```

Sans Docker (plus rapide en local) :

```bash
source .venv/bin/activate
ECOTANA_MODE=vulnerable python run.py      # terminal 1
ECOTANA_MODE=secure python run.py          # après avoir arrêté le précédent
```

Vérification : `curl -s http://localhost:5000/healthz` → `{"status":"ok","app":"EcoTana","mode":"..."}`. Le badge en haut à droite affiche `VULNÉRABLE` (rouge) ou `SÉCURISÉ` (vert).

### Données du seed (base neuve)

| Élément | Volume |
|---|---|
| Quartiers | 10 (Antananarivo) : Analakely, Tsaralalàna, Behoririka, Andravoahangy, Isotry, 67 Ha, Mahamasina, Ankorondrano, Ambohipo, Antanimena |
| Bacs | 40 (`BAC-001` à `BAC-040`, 4 par quartier, niveaux 0–100 %, prévision 24 h) |
| Agents | 6 (1 admin, 1 responsable, 4 agents) |
| Tournées | 6 — id 1 : agent1/Analakely (terminée), 2 : agent2/Isotry (terminée), 3 : agent3/Mahamasina (en cours), 4 : agent4/Ankorondrano (planifiée), 5 : agent1/Behoririka (planifiée), 6 : agent2/Tsaralalàna (planifiée) |
| Signalements | 5 (statuts `nouveau`, `en_cours`, `traite`) |
| Missions | 2 (`planifiee` pour la tournée 4, `terminee` pour la tournée 1) |
| Télémétrie | 1 position `robot-01` (affichée sur la carte) |

### Comptes de démonstration

| Identifiant | Mot de passe | Rôle | ID |
|---|---|---|---|
| `admin` | `admin123` | admin | 1 |
| `responsable` | `tanana2024` | responsable | 2 |
| `agent1` | `123456` | agent | 3 |
| `agent2` | `azerty` | agent | 4 |
| `agent3` | `password` | agent | 5 |
| `agent4` | `0000` | agent | 6 |

Les mots de passe restent les mêmes dans les deux modes ; seul le stockage change (clair/MD5 en vulnérable, bcrypt en sécurisé).

---

## 2. Scénario minuté (7 min)

| Temps | Séquence | Message à faire passer |
|---|---|---|
| 0:00–0:45 | **Pitch** | Antananarivo : déchets mal collectés, bacs débordent, canaux bouchés. EcoTanà = plateforme unique : jumeau numérique + tournées optimisées + robot + cybersécurité dès la conception. |
| 0:45–1:45 | **Découverte** (`/`, `/dashboard`, `/bacs`, `/tournees`) | 40 bacs sur carte interactive OpenStreetMap (zoom, popups, bouton plein écran), score de priorité, prévisions 24 h, tournées, mission et robot visibles. |
| 1:45–2:15 | **Usage métier** (signalement + mission + simulateur `robot_sim.py`) | La boucle complète fonctionne : signalement terrain → mission robot → le robot simulé roule sur la carte et clôture sa mission. |
| 2:15–4:15 | **Attaques en mode vulnérable** | 6 failles réelles exploitées en direct : configuration exposée, SQLi, XSS stocké, IDOR, CSRF, force brute. |
| 4:15–4:35 | **Bascule sécurisée** | `docker compose down -v`, `ECOTANA_MODE=secure docker compose up --build`. |
| 4:35–6:15 | **Re-test des défenses** | Les mêmes attaques échouent : 401, 403, 404, CSP, verrouillage, journal d'audit, 2FA. |
| 6:15–7:00 | **API, perspectives, conclusion** | Intégration briques 1/2 par API JSON, chiffres, limites assumées, équipe. |

---

## 3. Démonstration détaillée

### Scène A — Découverte (1 min)

1. Ouvrir `http://localhost:5000/` : présentation publique, carte interactive OpenStreetMap des 40 bacs (marqueurs verts < 50 %, oranges 50–79 %, rouges ≥ 80 % ; zoomer, cliquer un marqueur pour voir code, nom, niveau et lien vers la fiche ; bouton **plein écran** en haut à droite de la carte, `Échap` pour en sortir), derniers signalements.
2. Se connecter en `admin / admin123` → `/dashboard` : statistiques, priorités, tournées à venir, carte avec le robot (carré bleu).
3. `/bacs` : carte des bacs (filtrée par la recherche) puis liste triée par niveau ; cliquer un bac → priorité calculée, prévision 24 h, tournées liées.
4. `/tournees` : les 6 tournées ; ouvrir la tournée 4 (planifiée, Ankorondrano) → bacs ordonnés, mission existante, boutons « Générer la mission robot », « Valider et clôturer », suppression avec confirmation (en sécurisé).

### Scène B — Usage métier (30 s)

1. `/signalements` : créer un signalement (« Bac débordant près du marché », type `bac_deborde`, quartier `Analakely`, GPS -18.9031 / 47.5262) → il apparaît dans la liste et sur l'accueil.
2. Sur `/tournees/5` (agent1, Behoririka), cliquer **« Générer la mission robot »** → redirection `/missions`, nouvelle mission `planifiee` avec payload JSON complet.
3. Lancer le simulateur de robot (terminal, venv activé ou `python3` système — stdlib uniquement) :

```bash
python robot_sim.py --base-url http://localhost:5000 --speed 400 --interval 0.2
```

Le script récupère la première mission `planifiee` du robot-01 (celle de la tournée 4 existe déjà dans le seed, ou celle générée à l'étape 2), la passe en `en_cours`, se déplace de point en point, publie la télémétrie (batterie décroissante) et la termine. Basculer la carte en **plein écran** sur `/dashboard` (ou rafraîchir toutes les 1–2 s) pour voir le carré bleu avancer ; `/missions` montre le statut passer de `planifiee` à `en_cours` puis `terminee`.

> Sans simulateur (ou pour montrer l'API brute) :
> ```bash
> KEY="ecotana-robot-key-2026"
> curl -s -H "X-API-Key: $KEY" http://localhost:5000/api/v1/missions?statut=planifiee
> curl -s -X POST -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
>   -d '{"robot_id":"robot-01","latitude":-18.8985,"longitude":47.5198,"batterie":74,"statut":"en_mission"}' \
>   http://localhost:5000/api/v1/telemetrie
> curl -s -H "X-API-Key: $KEY" http://localhost:5000/api/v1/telemetrie/robot-01
> ```

→ le robot avance sur la carte ; le niveau des bacs n'est remis à 0 % qu'après « Valider et clôturer » la tournée dans l'interface. Montrer `/api/v1/bacs?seuil=80` pour la brique Algorithmique.

### Scène C — Attaques en mode vulnérable (2 min)

> Rester dans le laboratoire local. Toutes les données sont simulées.

#### C1. Mauvaise configuration (15 s)

```bash
curl -s http://localhost:5000/debug | grep -iE "api_key|secret_key|db_path"
curl -s http://localhost:5000/backup/
curl -s http://localhost:5000/backup/ecotana_backup.sql | grep "INSERT INTO agents" | head -2
curl -sI http://localhost:5000/login | grep -ci "content-security-policy"   # 0
```

À dire : `/debug` expose `SECRET_KEY` et `API_KEY` ; `/backup/ecotana_backup.sql` contient les mots de passe en clair ; aucun en-tête de sécurité.

#### C2. Injection SQL — contournement de connexion (30 s)

Dans le navigateur (profil admin) : se déconnecter, puis identifiant `admin' -- ` (espace après `--`), mot de passe `x` → **connecté en admin** sans connaître le mot de passe.

Ou en terminal :

```bash
curl -s -i -c /tmp/jar --data-urlencode "username=admin' -- " --data-urlencode "password=x" \
  http://localhost:5000/login | head -5
# HTTP/1.0 302 FOUND ... Location: /dashboard

curl -s -b /tmp/jar -o /dev/null -w "%{http_code}\n" http://localhost:5000/dashboard
# 200
```

Enchaîner : `agent1` + mauvais mot de passe → « Mot de passe incorrect. » ; `inconnu` → « Utilisateur inconnu. » (énumération). Recherche injectable : `/bacs?q=%25` ou sqlmap :

```bash
sqlmap -u "http://localhost:5000/bacs?q=test" --cookie="session=<COOKIE>" --batch --dbs
```

#### C3. XSS stocké (20 s)

Connecté en `agent1 / 123456` : `/signalements` → description `<script>alert(document.cookie)</script>` (type `autre`, quartier `Analakely`) → enregistrer → ouvrir `/` : **alerte avec le cookie de session** dans le navigateur. Expliquer : cookie sans HttpOnly, sortie brute en vulnérable.

#### C4. IDOR — contrôle d'accès cassé (15 s)

Toujours connecté en `agent1` (id 3) : ouvrir `/agents/1` → fiche de l'admin avec `admin@ecotana.mg`. `/agents` liste tout le monde. `/tournees` montre les 6 tournées ; `/tournees/2` (tournée d'agent2) accessible et modifiable.

#### C5. CSRF (30 s)

Créer `csrf.html` sur la machine d'attaque (hors plateforme) :

```html
<form action="http://localhost:5000/tournees/1/supprimer" method="post">
  <button>Cliquez pour gagner un bon d'achat</button>
</form>
```

Le servir : `python3 -m http.server 8000` depuis le dossier du fichier. Connecté en `agent1` (propriétaire de la tournée 1) ou `admin`, ouvrir `http://localhost:8000/csrf.html` et cliquer → la tournée 1 est **supprimée** sans jeton ni confirmation.

Équivalent rapide :

```bash
curl -s -b /tmp/jar -X POST http://localhost:5000/tournees/1/supprimer -o /dev/null -w "%{http_code}\n"
# 302 (supprimée)
```

#### C6. Authentification faible (20 s)

```bash
for p in 123456 azerty password 0000 admin123; do
  curl -s -o /dev/null -w "%{http_code} $p\n" \
    --data-urlencode "username=admin" --data-urlencode "password=$p" \
    http://localhost:5000/login
done
```

→ `200` pour les mauvais, `302` pour `admin123` : aucune limite de tentatives. En base : `SELECT password_plain, password_hash FROM agents LIMIT 1` montre clair + MD5.

### Scène D — Bascule en mode sécurisé (20 s)

```bash
docker compose down -v
ECOTANA_MODE=secure docker compose up --build
# attendre "healthy" puis ouvrir http://localhost:5000
```

En local : arrêter `python run.py`, relancer `ECOTANA_MODE=secure python run.py`. Au démarrage, `sync_security_mode()` hache les mots de passe (bcrypt, coût 12), efface `password_plain` et supprime la sauvegarde. Badge : **SÉCURISÉ**. Comptes et mots de passe inchangés.

### Scène E — Re-test des défenses (1 min 40)

> En mode sécurisé, tous les POST exigent le jeton CSRF de session. **Les démos navigateur fonctionnent normalement** (jetons cachés dans les formulaires). Pour `curl`, récupérer le jeton (voir §4 en bas).

#### E1. Configuration et en-têtes (15 s)

```bash
curl -s -o /dev/null -w "/debug -> %{http_code}\n" http://localhost:5000/debug            # 404
curl -s -o /dev/null -w "/backup/ -> %{http_code}\n" http://localhost:5000/backup/        # 404
curl -sI http://localhost:5000/login | grep -iE "content-security|x-content|x-frame|referrer|permissions"
```

→ 404 partout, CSP `script-src 'self'`, nosniff, `X-Frame-Options: DENY`, Referrer-Policy, Permissions-Policy.

#### E2. SQLi (20 s)

Dans le navigateur : identifiant `admin' -- `, mot de passe `x` → **« Identifiants invalides. »** (401), pas de session. Utilisateur inconnu vs mauvais mot de passe : même message, même code. `/bacs?q=' OR '1'='1` renvoie la liste normale (aucune erreur SQL). API :

```bash
curl -s -H "X-API-Key: ecotana-robot-key-2026" \
  "http://localhost:5000/api/v1/missions?statut=' OR '1'='1"
# {"count": 0, ...} (1 seule mission en base, aucune ne correspond littéralement)
```

#### E3. XSS stocké (15 s)

Créer le même signalement `<script>alert(document.cookie)</script>` : après enregistrement, le texte affiché est `alert(document.cookie)` (balises retirées par `strip_tags`, sortie échappée). Ouvrir `/` : **aucune alerte**. Page source : pas de `<script>` injecté ; cookie de session marqué `HttpOnly; SameSite=Lax`.

#### E4. IDOR (15 s)

Connecté en `agent1` : `/agents/1` → **403 Accès refusé** ; `/agents/3` → 200 (sa fiche). `/tournees` ne montre que les tournées 1 et 5 (agent1) ; `/tournees/2` → 403. `/signalements/<id>/statut` réservé admin/responsable.

#### E5. CSRF (15 s)

- Rejouer la page piégée ou `curl -b jar -X POST http://localhost:5000/tournees/1/supprimer` → **403 « Jeton CSRF invalide ou absent. »**.
- Via formulaire avec jeton mais sans cocher la confirmation → la tournée **n'est pas supprimée** (message de confirmation requis).

#### E6. Authentification (20 s)

5 mauvais mots de passe sur `agent2` puis le bon → **429 « Compte temporairement verrouillé »** (15 min). Plus de 10 tentatives/min depuis la même IP → 429 « Trop de tentatives ». En base : `password_hash` commence par `$2b$`, `password_plain` NULL.

#### E7. Journal d'audit (10 s)

Se connecter en `admin / admin123` → **Journal** (visible admin seulement) : `auth.failure`, `auth.locked`, `auth.rate_limit`, `access.denied`, `api.unauthorized`, `auth.login`, `tournee.create`… Horodatés avec IP.

#### E8. 2FA TOTP (optionnel, 15 s)

`Mon profil` → **Activer la 2FA** → secret + URI `otpauth://…` affichés ; ajouter dans une application d'authentification (ou calculer le code avec `python -c "import pyotp; print(pyotp.TOTP('SECRET').now())"`), confirmer → se déconnecter, se reconnecter en `admin123` → étape `/login/2fa` → code à 6 chiffres → tableau de bord.

### Scène F — API et conclusion (45 s)

```bash
KEY="ecotana-robot-key-2026"
curl -s -o /dev/null -w "sans clé -> %{http_code}\n" http://localhost:5000/api/v1/bacs        # 401
curl -s -H "X-API-Key: $KEY" "http://localhost:5000/api/v1/bacs?seuil=80"               # bacs rouges
curl -s -H "X-API-Key: $KEY" http://localhost:5000/api/v1/tournees                      # tournées
curl -s -X POST -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"robot_id":"robot-01","latitude":-18.895,"longitude":47.523,"batterie":70}' \
  http://localhost:5000/api/v1/telemetrie                                               # 201
```

Conclusion : « Même plateforme, même API, même base : en changeant un seul commutateur (`ECOTANA_MODE`), les 6 failles disparaissent sans casser le service ; les 21 tests automatisés le prouvent dans les deux modes. »

---

## 4. Astuces pour les commandes `curl` en mode sécurisé

En sécurisé, le formulaire de connexion est lui-même protégé par CSRF. Récupérer le jeton et le cookie de session :

```bash
# 1. GET /login : récupère le cookie de session et le jeton CSRF du formulaire
curl -s -c /tmp/jar http://localhost:5000/login \
  | grep -o 'name="csrf_token" value="[^"]*"' | sed 's/.*value="//;s/"//' > /tmp/csrf
TOKEN=$(cat /tmp/csrf)

# 2. POST /login avec le jeton
curl -s -i -b /tmp/jar -c /tmp/jar \
  --data-urlencode "csrf_token=$TOKEN" \
  --data-urlencode "username=agent1" \
  --data-urlencode "password=123456" \
  http://localhost:5000/login | head -5
# HTTP/1.0 302 FOUND ... Location: /dashboard
```

Le jeton de session est ensuite le même pour tous les formulaires (`_csrf` en session) ; on le retrouve dans n'importe quelle page authentifiée :

```bash
curl -s -b /tmp/jar http://localhost:5000/profil \
  | grep -o 'name="csrf_token" value="[^"]*"' | head -1 | sed 's/.*value="//;s/"//' > /tmp/csrf
```

Exemples de re-test :

```bash
# CSRF : suppression sans jeton -> 403
curl -s -o /dev/null -w "%{http_code}\n" -b /tmp/jar -X POST http://localhost:5000/tournees/1/supprimer

# CSRF avec jeton mais sans confirmation -> 302, tournée conservée
curl -s -o /dev/null -w "%{http_code}\n" -b /tmp/jar \
  --data-urlencode "csrf_token=$(cat /tmp/csrf)" \
  http://localhost:5000/tournees/1/supprimer

# IDOR : agent1 lit la fiche admin -> 403
curl -s -o /dev/null -w "%{http_code}\n" -b /tmp/jar http://localhost:5000/agents/1

# En-têtes : 401 sans clé API
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:5000/api/v1/bacs
```

### Réinitialiser entre deux répétitions

- **Verrouillage de compte** (15 min en base) : utiliser un autre compte de démo, ou `docker compose down -v` (ou supprimer `instance/ecotana.db` en local).
- **Limiteur de débit en mémoire** : `docker compose restart` suffit (le verrouillage en base persiste) ; en local, relancer `python run.py`.
- **2FA activée** : la désactiver dans `/profil` (mot de passe requis) ou reset base.

---

## 5. Répartition des rôles pour le jour J

| Rôle | Responsabilité pendant la démo |
|---|---|
| Leader / chef de projet | Introduction, plan de démo, gestion du temps (chrono 7 min) |
| Communication | Pitch, captures, support visuel |
| Marketing & finance | Bénéficiaires, coûts du dispositif (bacs, tournées, robot), modèle économique |
| Tech Lead | Architecture : `docker-compose`, `create_app(mode)`, bascule des modes |
| Développeur / Red Team | Scènes C1 à C6 (attaques) |
| Simulation & intégration / Blue Team | Scènes B, D, E, F (usage, bascule, défenses, API) |
| Qualité & documentation | `pytest tests/ -q` (21 passed), `docs/SECURITE.md`, ce guide |

### Checklist avant de passer devant le jury

- [ ] `docker compose down -v` exécuté, base neuve.
- [ ] Mode vulnérable lancé et `http://localhost:5000` ouvert dans les deux profils navigateur.
- [ ] `curl -s http://localhost:5000/healthz` répond `ok` + `mode`.
- [ ] Terminal prêt avec la clé API, `curl` testé, `robot_sim.py` testé (mission planifiée disponible), dossier du `csrf.html` prêt (serveur HTTP lancé si besoin).
- [ ] Bouton plein écran de la carte vérifié (accès Internet OK pour les tuiles OSM, sinon repli SVG).
- [ ] `pytest tests/ -q` déjà exécuté une fois (preuve : 21 passed).
- [ ] Captures d'écran de secours si le réseau/Docker défaille.
- [ ] Chrono 7 min répété au moins une fois en équipe.
- [ ] Phrase éthique prête : attaques uniquement sur le laboratoire local, données simulées.

---

## 6. Questions fréquentes du jury

| Question | Réponse courte |
|---|---|
| « Pourquoi des mots de passe de démo faibles en mode sécurisé ? » | Ce sont des comptes de démonstration à des fins de re-test ; changer un mot de passe ou créer un agent en mode sécurisé impose la politique 12+ caractères. En production, le seed serait remplacé par une création de comptes initiale. |
| « La bascule de mode modifie-t-elle le code ? » | Non : même code, même routes, même templates ; seuls des contrôles conditionnels (`is_secure()`) activent les requêtes préparées, le CSRF, bcrypt, les en-têtes, les contrôles d'accès. |
| « Où sont les preuves que les défenses marchent ? » | `tests/test_security.py` : 21 tests couvrant chaque faille dans les deux modes, exécutés à chaque build (`pytest tests/ -q`). |
| « Comment le robot et l'algorithme s'intègrent-ils ? » | Par l'API JSON `/api/v1` à clé : le robot lit les missions, publie statut et télémétrie ; l'algorithme lit les bacs/priorités et pousse des missions optimisées (voir `docs/API.md`). |
| « Comment tester le robot sans robot physique ? » | `robot_sim.py` (fourni, stdlib uniquement) joue le client robot : il prend une mission planifiée, la passe en `en_cours`, roule vers chaque point en publiant sa télémétrie et la termine en `terminee` — le carré bleu se déplace sur la carte. `pytest` couvre aussi les endpoints API correspondants. |
| « Et en production ? » | Serveur WSGI + reverse proxy TLS, PostgreSQL, rate limiting Redis, secrets externes, supervision des journaux. Limites listées dans `docs/SECURITE.md` §12. |
| « Que couvre le WAF fourni ? » | `docker-compose.waf.yml` place ModSecurity + OWASP CRS devant l'application (port 8080) comme défense en profondeur ; profil optionnel à valider selon l'environnement. |
