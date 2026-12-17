CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_plain TEXT,
    password_hash TEXT,
    nom TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'agent',
    zone TEXT,
    email TEXT,
    telephone TEXT,
    totp_secret TEXT,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    derniere_connexion TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS bacs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    nom TEXT NOT NULL,
    quartier TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    capacite_l INTEGER NOT NULL DEFAULT 240,
    niveau_pct INTEGER NOT NULL DEFAULT 0,
    niveau_prevu_24h INTEGER NOT NULL DEFAULT 0,
    derniere_collecte TEXT,
    canal_proche INTEGER NOT NULL DEFAULT 0,
    ecole_proche INTEGER NOT NULL DEFAULT 0,
    statut TEXT NOT NULL DEFAULT 'actif'
);

CREATE TABLE IF NOT EXISTS tournees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    date_tournee TEXT NOT NULL,
    heure_debut TEXT,
    zone TEXT,
    camion TEXT,
    statut TEXT NOT NULL DEFAULT 'planifiee',
    distance_km REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS tournee_bacs (
    tournee_id INTEGER NOT NULL REFERENCES tournees(id) ON DELETE CASCADE,
    bac_id INTEGER NOT NULL REFERENCES bacs(id) ON DELETE CASCADE,
    ordre INTEGER NOT NULL DEFAULT 0,
    collecte INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tournee_id, bac_id)
);

CREATE TABLE IF NOT EXISTS signalements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id INTEGER REFERENCES agents(id) ON DELETE SET NULL,
    type TEXT NOT NULL,
    description TEXT NOT NULL,
    quartier TEXT,
    latitude REAL,
    longitude REAL,
    statut TEXT NOT NULL DEFAULT 'nouveau',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS missions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_uid TEXT UNIQUE NOT NULL,
    tournee_id INTEGER REFERENCES tournees(id) ON DELETE SET NULL,
    robot_id TEXT NOT NULL DEFAULT 'robot-01',
    statut TEXT NOT NULL DEFAULT 'planifiee',
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS robot_telemetrie (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    robot_id TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    batterie INTEGER,
    statut TEXT,
    ts TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT (datetime('now')),
    agent_id INTEGER,
    action TEXT NOT NULL,
    cible TEXT,
    ip TEXT,
    details TEXT
);

CREATE INDEX IF NOT EXISTS idx_bacs_quartier ON bacs(quartier);
CREATE INDEX IF NOT EXISTS idx_tournees_agent ON tournees(agent_id);
CREATE INDEX IF NOT EXISTS idx_tournee_bacs_bac ON tournee_bacs(bac_id);
CREATE INDEX IF NOT EXISTS idx_signalements_statut ON signalements(statut);
CREATE INDEX IF NOT EXISTS idx_missions_statut ON missions(statut);
CREATE INDEX IF NOT EXISTS idx_journal_ts ON journal(ts);
