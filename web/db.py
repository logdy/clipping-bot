"""SQLite (WAL): utilizatori, sesiuni, registrul de credite, lucrări, clipuri, plăți, noduri,
evenimentele pâlniei. Un singur fișier; scrierile care trebuie să fie atomice folosesc
`BEGIN IMMEDIATE` (o singură scriere odată, fără curse între cereri)."""
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS utilizatori(
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  creat REAL NOT NULL,
  stripe_client TEXT UNIQUE,
  plan TEXT,
  abonament_id TEXT,
  abonament_stare TEXT,
  abonament_pana REAL
);
CREATE TABLE IF NOT EXISTS coduri_login(
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL COLLATE NOCASE,
  cod_hash TEXT NOT NULL,
  expira REAL NOT NULL,
  incercari INTEGER NOT NULL DEFAULT 0,
  folosit INTEGER NOT NULL DEFAULT 0,
  ip TEXT,
  creat REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_coduri_email ON coduri_login(email, creat);
CREATE TABLE IF NOT EXISTS sesiuni(
  token_hash TEXT PRIMARY KEY,
  utilizator_id INTEGER NOT NULL REFERENCES utilizatori(id) ON DELETE CASCADE,
  creat REAL NOT NULL,
  expira REAL NOT NULL
);
-- Registrul: soldul = SUM(minute) pe tip. Rândurile nu se modifică și nu se șterg.
-- `cheie` unică = idempotență (aceeași plată / aceeași rezervare nu se poate scrie de două ori).
CREATE TABLE IF NOT EXISTS registru(
  id INTEGER PRIMARY KEY,
  utilizator_id INTEGER NOT NULL REFERENCES utilizatori(id) ON DELETE CASCADE,
  tip TEXT NOT NULL CHECK (tip IN ('abonament', 'pachet')),
  minute INTEGER NOT NULL,
  motiv TEXT NOT NULL,
  referinta TEXT,
  cheie TEXT NOT NULL UNIQUE,
  creat REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_registru_util ON registru(utilizator_id, tip);
CREATE TABLE IF NOT EXISTS lucrari(
  id TEXT PRIMARY KEY,
  utilizator_id INTEGER NOT NULL REFERENCES utilizatori(id) ON DELETE CASCADE,
  sursa_tip TEXT NOT NULL CHECK (sursa_tip IN ('link', 'fisier')),
  sursa TEXT NOT NULL,
  nume TEXT,
  clipuri INTEGER NOT NULL,
  durata_clip TEXT NOT NULL,
  cerinta TEXT NOT NULL DEFAULT '',
  stare TEXT NOT NULL,
  progres INTEGER NOT NULL DEFAULT 0,
  mesaj TEXT NOT NULL DEFAULT '',
  durata_sursa REAL,
  minute_necesare INTEGER,
  minute_rezervate INTEGER NOT NULL DEFAULT 0,
  filigran INTEGER NOT NULL DEFAULT 1,
  prioritate INTEGER NOT NULL DEFAULT 0,
  nod TEXT,
  lease REAL,
  incercari INTEGER NOT NULL DEFAULT 0,
  eroare TEXT,
  creat REAL NOT NULL,
  actualizat REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_lucrari_coada ON lucrari(stare, prioritate, creat);
CREATE INDEX IF NOT EXISTS ix_lucrari_util ON lucrari(utilizator_id, creat);
CREATE TABLE IF NOT EXISTS clipuri(
  id INTEGER PRIMARY KEY,
  lucrare_id TEXT NOT NULL REFERENCES lucrari(id) ON DELETE CASCADE,
  numar INTEGER NOT NULL,
  titlu TEXT NOT NULL DEFAULT '',
  descriere TEXT NOT NULL DEFAULT '',
  scor INTEGER,
  motiv TEXT NOT NULL DEFAULT '',
  durata REAL,
  fisier TEXT NOT NULL,
  marime INTEGER,
  creat REAL NOT NULL,
  UNIQUE(lucrare_id, numar)
);
CREATE TABLE IF NOT EXISTS plati(
  sesiune TEXT PRIMARY KEY,
  utilizator_id INTEGER REFERENCES utilizatori(id),
  produs TEXT NOT NULL,
  suma INTEGER,
  moneda TEXT,
  stare TEXT NOT NULL,
  plata_intent TEXT,
  acord_imediat REAL,
  creat REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_plati_intent ON plati(plata_intent);
CREATE TABLE IF NOT EXISTS stripe_evenimente(
  id TEXT PRIMARY KEY,
  tip TEXT NOT NULL,
  primit REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS noduri(
  id INTEGER PRIMARY KEY,
  nume TEXT NOT NULL UNIQUE,
  token_hash TEXT NOT NULL UNIQUE,
  vazut REAL
);
CREATE TABLE IF NOT EXISTS evenimente(
  id INTEGER PRIMARY KEY,
  ts REAL NOT NULL,
  nume TEXT NOT NULL,
  vizitator TEXT,
  utilizator_id INTEGER,
  detalii TEXT
);
CREATE INDEX IF NOT EXISTS ix_evenimente ON evenimente(nume, ts);
CREATE TABLE IF NOT EXISTS limite(
  cheie TEXT NOT NULL,
  ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_limite ON limite(cheie, ts);
"""


class Baza:
    def __init__(self, cale: Path):
        self.cale = Path(cale)
        self.cale.parent.mkdir(parents=True, exist_ok=True)
        with self.conexiune() as c:
            c.executescript(SCHEMA)

    def conexiune(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.cale, timeout=15, isolation_level=None, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=15000")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    @contextmanager
    def citire(self):
        c = self.conexiune()
        try:
            yield c
        finally:
            c.close()

    @contextmanager
    def tranzactie(self):
        """Scriere atomică: blochează scrierile altora de la început (BEGIN IMMEDIATE), deci o
        verificare de sold urmată de o cheltuială nu poate fi intercalată cu alta."""
        c = self.conexiune()
        try:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")
        finally:
            c.close()

    def copie(self, folder: Path, pastreaza: int = 14) -> Path:
        """Copie consistentă a bazei (API-ul de backup SQLite, merge cu site-ul pornit). Una pe zi,
        păstrează ultimele `pastreaza`."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"aura-{time.strftime('%Y-%m-%d')}.db"
        with self.citire() as c:
            d = sqlite3.connect(dest)
            try:
                c.backup(d)
            finally:
                d.close()
        for vechi in sorted(folder.glob("aura-*.db"))[:-pastreaza]:
            vechi.unlink()
        return dest


def acum() -> float:
    return time.time()
