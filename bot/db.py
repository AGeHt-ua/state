"""База даних SQLite. Один файл data/sova.db — його бот і бекапить у Discord."""
import json
import time
import aiosqlite

from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  sid        INTEGER PRIMARY KEY,          -- Static ID = номер жетона
  name       TEXT NOT NULL,
  discord_id TEXT UNIQUE,
  pw_hash    TEXT,
  pw_set     INTEGER,
  rank       INTEGER DEFAULT 1,
  dept       TEXT DEFAULT 'academy',
  since      INTEGER,                      -- коли отримав поточне звання (мс)
  status     TEXT DEFAULT 'active',        -- active | vacation | dismissed
  created    INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  sid        INTEGER NOT NULL,
  created    INTEGER,
  expires    INTEGER
);
CREATE TABLE IF NOT EXISTS acts (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  by_sid     INTEGER NOT NULL,
  dept       TEXT,
  type       TEXT NOT NULL,
  qty        INTEGER DEFAULT 1,
  t          INTEGER,
  arts       TEXT DEFAULT '[]',
  subj       TEXT DEFAULT '',
  evidence   TEXT DEFAULT '',
  files      TEXT DEFAULT '[]',
  note       TEXT DEFAULT '',
  status     TEXT DEFAULT 'wait',          -- wait | ok | rej
  reviewer   INTEGER,
  reviewed   INTEGER,
  ch_id      TEXT,
  msg_id     TEXT
);
CREATE TABLE IF NOT EXISTS raps (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  by_sid     INTEGER NOT NULL,
  dept       TEXT,
  type       TEXT NOT NULL,                -- promo | vac | dismiss | transfer
  data       TEXT DEFAULT '{}',
  t          INTEGER,
  status     TEXT DEFAULT 'wait',
  reviewer   INTEGER,
  reviewed   INTEGER,
  ch_id      TEXT,
  msg_id     TEXT
);
CREATE TABLE IF NOT EXISTS files (
  id         TEXT PRIMARY KEY,
  ch_id      TEXT,
  msg_id     TEXT,
  filename   TEXT,
  ctype      TEXT,
  size       INTEGER,
  uploader   INTEGER,
  t          INTEGER
);
CREATE TABLE IF NOT EXISTS audit (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  t          INTEGER,
  actor      INTEGER,                      -- 0 = бот
  action     TEXT,
  target     INTEGER,
  details    TEXT
);
CREATE TABLE IF NOT EXISTS settings (
  k TEXT PRIMARY KEY,
  v TEXT
);
CREATE TABLE IF NOT EXISTS access_requests (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  discord_id TEXT NOT NULL,
  sid        INTEGER NOT NULL,
  name       TEXT NOT NULL,
  t          INTEGER,
  status     TEXT DEFAULT 'wait',          -- wait | ok | rej
  reviewer   TEXT,                         -- Discord ID того, хто розглянув
  reviewed   INTEGER,
  ch_id      TEXT,
  msg_id     TEXT
);
CREATE TABLE IF NOT EXISTS candidates (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  discord_id TEXT NOT NULL,
  sid        INTEGER NOT NULL,
  name       TEXT NOT NULL,
  age        TEXT,
  exp        TEXT,
  motive     TEXT,
  t          INTEGER,
  status     TEXT DEFAULT 'vvb',           -- vvb (перевірка ВВБ) | vkpp (рішення ВКПП) | ok | rej
  vvb_by     TEXT, vvb_t INTEGER,          -- Discord ID і час рішення ВВБ
  vkpp_by    TEXT, vkpp_t INTEGER,
  note       TEXT,
  vvb_ch TEXT, vvb_msg TEXT, vkpp_ch TEXT, vkpp_msg TEXT
);
CREATE TABLE IF NOT EXISTS doc_msgs (         -- повідомлення документа в Discord (картка + картинка А4)
  kind TEXT NOT NULL, id INTEGER NOT NULL,     -- вид документа (np, ng, …) і номер
  ch TEXT, msg TEXT, img TEXT, tag TEXT,       -- канал, повідомлення, ім'я картинки, обрана роль/відділ
  who TEXT, extra TEXT,                        -- кого стосується (Discord ID), копії в інших каналах (JSON)
  PRIMARY KEY (kind, id)
);
CREATE TABLE IF NOT EXISTS cases (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  dept     TEXT NOT NULL,                -- orv | deb | atc | alpha | vvb
  author   INTEGER NOT NULL,             -- Static ID виконавця
  status   TEXT DEFAULT 'draft',         -- draft | head | chief | prosecutor | approved | rejected
  reached  INTEGER DEFAULT 0,            -- найдальший етап (3 = дійшло до прокурора)
  data     TEXT,                         -- зміст справи (JSON)
  history  TEXT,                         -- рух документа й візи (JSON)
  created  INTEGER, updated INTEGER, approved INTEGER
);
CREATE TABLE IF NOT EXISTS bonuses (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  week       INTEGER UNIQUE,               -- початок тижня (мс)
  status     TEXT DEFAULT 'draft',         -- draft | sent | approved | paid
  rows       TEXT,                         -- рядки відомості (JSON)
  cfg        TEXT,                         -- ліміти на момент формування (JSON)
  history    TEXT,
  created_by INTEGER, created INTEGER, updated INTEGER
);
CREATE TABLE IF NOT EXISTS holds (           -- службове розслідування: статус фігуранта (роль у Discord, заборона звільнення)
  id INTEGER PRIMARY KEY AUTOINCREMENT, sid INTEGER NOT NULL, reason TEXT, inspection INTEGER,
  by_sid INTEGER, since INTEGER, ended INTEGER, ended_by INTEGER, end_note TEXT
);
CREATE INDEX IF NOT EXISTS holds_sid ON holds(sid, ended);
CREATE TABLE IF NOT EXISTS discipline (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  sid        INTEGER NOT NULL,             -- на кого накладено
  dept       TEXT,
  kind       TEXT NOT NULL,                -- remark | reprimand | severe | fine | demote | dismiss | blacklist
  violation  TEXT,                         -- код порушення з каталогу
  reason     TEXT,
  fine       INTEGER DEFAULT 0,
  status     TEXT DEFAULT 'active',        -- active | lifted | cancelled | deleted
  issued_by  INTEGER, issued INTEGER, expires INTEGER,
  appeal     TEXT,                         -- скарга й рішення (JSON)
  history    TEXT,
  inspection INTEGER
);
CREATE TABLE IF NOT EXISTS inspections (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  sid        INTEGER NOT NULL,             -- щодо кого перевірка
  title      TEXT, materials TEXT, conclusion TEXT, recommend TEXT, files TEXT,
  status     TEXT DEFAULT 'open',          -- open | sent | closed | deleted
  author     INTEGER, created INTEGER, updated INTEGER, order_id INTEGER
);
CREATE TABLE IF NOT EXISTS orders (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  sid        INTEGER NOT NULL,
  kind       TEXT DEFAULT 'appoint',       -- наказ про призначення на посаду
  from_rank  INTEGER, to_rank INTEGER, from_dept TEXT, to_dept TEXT,
  extra      TEXT,                         -- другий відділ начальника відділу
  reason     TEXT,
  by_sid     INTEGER, t INTEGER,
  status     TEXT DEFAULT 'active',        -- active | deleted
  cancelled_by INTEGER, cancelled INTEGER
);
CREATE TABLE IF NOT EXISTS kb_docs (
  slug TEXT PRIMARY KEY, title TEXT, section TEXT, grp TEXT, grp_title TEXT, faction TEXT, faction_abbr TEXT,
  html TEXT, text TEXT, hash TEXT, toc TEXT, sbu INTEGER DEFAULT 0, short TEXT, updated INTEGER, checked INTEGER
);
CREATE TABLE IF NOT EXISTS kb_changes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER, slug TEXT, title TEXT, kind TEXT,  -- new | changed | removed
  added INTEGER, removed INTEGER, diff TEXT, summary TEXT, by_sid INTEGER
);
CREATE TABLE IF NOT EXISTS kb_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, cat TEXT, title TEXT, body TEXT, files TEXT,
  author INTEGER, t INTEGER, updated INTEGER, status TEXT DEFAULT 'active'
);
CREATE TABLE IF NOT EXISTS exams (
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, descr TEXT, questions TEXT, pass_pct INTEGER DEFAULT 70, minutes INTEGER DEFAULT 0,
  status TEXT DEFAULT 'draft', author INTEGER, t INTEGER, updated INTEGER       -- draft | published | deleted
);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, exam_id INTEGER, sid INTEGER, answers TEXT, auto REAL, total REAL, score REAL,
  status TEXT,                                                                  -- progress | submitted | graded | deleted
  started INTEGER, finished INTEGER, late INTEGER DEFAULT 0, grader INTEGER, graded INTEGER, note TEXT
);
CREATE TABLE IF NOT EXISTS callsigns (
  id INTEGER PRIMARY KEY AUTOINCREMENT, sid INTEGER NOT NULL, dept TEXT, callsign TEXT NOT NULL,
  status TEXT DEFAULT 'wait',                                                   -- wait | ok | rej | cancel
  t INTEGER, reviewer INTEGER, reviewed INTEGER, note TEXT
);
CREATE TABLE IF NOT EXISTS fin_docs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,                       -- petition (клопотання) | report (звіт про використання)
  parent INTEGER, author INTEGER, status TEXT DEFAULT 'draft', data TEXT, history TEXT,
  approver INTEGER, approved INTEGER, forum_url TEXT, funded_amount INTEGER, funded_at INTEGER, created INTEGER, updated INTEGER
);
CREATE TABLE IF NOT EXISTS protocols (
  id INTEGER PRIMARY KEY AUTOINCREMENT, author INTEGER, dept TEXT, status TEXT DEFAULT 'draft',   -- draft | signed | void | deleted
  data TEXT, history TEXT, act_id INTEGER, signed INTEGER, created INTEGER, updated INTEGER
);
CREATE TABLE IF NOT EXISTS cars (                -- реєстр особистого транспорту (ОТ-0001)
  id INTEGER PRIMARY KEY AUTOINCREMENT, owner INTEGER, status TEXT DEFAULT 'wait',  -- wait | ok | rej | revoked | deleted
  data TEXT, history TEXT, approver INTEGER, decided INTEGER, msg TEXT, created INTEGER, updated INTEGER
);
CREATE TABLE IF NOT EXISTS tasks (               -- завдання тижня для відділів (ставить Куратор / Голова / Заступник)
  id INTEGER PRIMARY KEY AUTOINCREMENT, week INTEGER, dept TEXT, kind TEXT DEFAULT 'auto',   -- auto (за звітами) | manual
  status TEXT DEFAULT 'open',                     -- open | review | done | cancel | deleted
  data TEXT, proof TEXT, history TEXT, by_sid INTEGER, done_by INTEGER, done_at INTEGER,
  repeat INTEGER DEFAULT 0, parent INTEGER, msg TEXT, created INTEGER, updated INTEGER
);
CREATE INDEX IF NOT EXISTS tasks_week ON tasks(week, dept);
CREATE TABLE IF NOT EXISTS wtasks (              -- завдання тижня для всієї СБУ (wtasks.py): Легкі / Середні / Важкі
  id INTEGER PRIMARY KEY AUTOINCREMENT, week INTEGER, cat TEXT, title TEXT, descr TEXT,
  mode TEXT,                                      -- act (пункт звітів) | custom (власне: пункт звітів «wt<id>»)
  act TEXT, pts INTEGER, target INTEGER,
  status TEXT DEFAULT 'open',                     -- open | done | fail | cancel | deleted
  repeat INTEGER DEFAULT 0, parent INTEGER, by_sid INTEGER, created INTEGER, updated INTEGER, done_at INTEGER
);
CREATE INDEX IF NOT EXISTS wtasks_week ON wtasks(week);
CREATE TABLE IF NOT EXISTS game_scores (
  id INTEGER PRIMARY KEY AUTOINCREMENT, sid INTEGER, game TEXT, level INTEGER, score INTEGER, ms INTEGER, data TEXT, t INTEGER
);
CREATE TABLE IF NOT EXISTS news (               -- новини на головній (і в каналі Discord «news»)
  id INTEGER PRIMARY KEY AUTOINCREMENT, author INTEGER, title TEXT, body TEXT, img TEXT, t INTEGER,
  ch TEXT, msg TEXT, deleted INTEGER
);
CREATE INDEX IF NOT EXISTS game_sid ON game_scores(game, sid);
CREATE INDEX IF NOT EXISTS disc_sid ON discipline(sid);
CREATE INDEX IF NOT EXISTS acts_by ON acts(by_sid);
CREATE INDEX IF NOT EXISTS acts_status ON acts(status);
CREATE INDEX IF NOT EXISTS raps_status ON raps(status);
CREATE INDEX IF NOT EXISTS raps_by ON raps(by_sid, type, status);
CREATE INDEX IF NOT EXISTS acts_week ON acts(status, t);
CREATE INDEX IF NOT EXISTS sessions_sid ON sessions(sid);
CREATE INDEX IF NOT EXISTS cand_status ON candidates(status);
CREATE INDEX IF NOT EXISTS access_status ON access_requests(status, discord_id);
CREATE INDEX IF NOT EXISTS callsigns_sid ON callsigns(sid, status);
CREATE INDEX IF NOT EXISTS attempts_status ON attempts(status);
CREATE INDEX IF NOT EXISTS orders_sid ON orders(sid, status);
CREATE TABLE IF NOT EXISTS petitions (     -- клопотання КЛП-… (petitions.py)
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  by_sid    INTEGER NOT NULL,
  dept      TEXT,
  kind      TEXT NOT NULL,
  data      TEXT,
  status    TEXT DEFAULT 'wait',           -- wait | rejected | approved | posted | granted | denied | deleted
  stage     TEXT,                          -- mgmt | chief
  route     TEXT,
  visas     TEXT,
  history   TEXT,
  note      TEXT,
  result_url TEXT,
  t INTEGER, updated INTEGER, approved INTEGER
);
CREATE INDEX IF NOT EXISTS petitions_status ON petitions(status);
CREATE TABLE IF NOT EXISTS voice_rooms (   -- приватні войс-кімнати (voice.py)
  channel_id TEXT PRIMARY KEY,
  owner      TEXT NOT NULL,                 -- Discord ID власника
  locked     INTEGER DEFAULT 0,
  hidden     INTEGER DEFAULT 0,
  created    INTEGER
);
CREATE INDEX IF NOT EXISTS voice_owner ON voice_rooms(owner);
CREATE TABLE IF NOT EXISTS review_log (    -- бали за перевірку документів (review.py)
  id INTEGER PRIMARY KEY AUTOINCREMENT, sid INTEGER, pts INTEGER, t INTEGER, no TEXT, what TEXT
);
CREATE INDEX IF NOT EXISTS review_log_t ON review_log(t);
CREATE INDEX IF NOT EXISTS acts_reviewed ON acts(reviewed);
CREATE INDEX IF NOT EXISTS raps_reviewed ON raps(reviewed);
CREATE INDEX IF NOT EXISTS cases_updated ON cases(updated);
"""


def now_ms() -> int:
    return int(time.time() * 1000)


class DB:
    def __init__(self):
        self.conn: aiosqlite.Connection | None = None
        self.maintenance = False  # відновлення з бекапу: база на кілька секунд закрита

    async def open(self):
        self.conn = await aiosqlite.connect(DB_PATH)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.execute("PRAGMA foreign_keys=ON")
        await self.conn.execute("PRAGMA synchronous=NORMAL")  # з WAL це надійно й помітно швидше на запис
        await self.conn.executescript(SCHEMA)
        for sql in ("ALTER TABLE candidates ADD COLUMN discord_name TEXT", "ALTER TABLE candidates ADD COLUMN extra TEXT",
                    "ALTER TABLE candidates ADD COLUMN photo TEXT",
                    "ALTER TABLE orders ADD COLUMN signed_by INTEGER", "ALTER TABLE orders ADD COLUMN signed INTEGER", "ALTER TABLE orders ADD COLUMN note TEXT",
                    "ALTER TABLE orders ADD COLUMN signed_rank INTEGER",
                    "ALTER TABLE raps ADD COLUMN copies TEXT",
                    "ALTER TABLE orders ADD COLUMN title TEXT", "ALTER TABLE orders ADD COLUMN body TEXT",
                    "ALTER TABLE candidates ADD COLUMN claim_by TEXT", "ALTER TABLE candidates ADD COLUMN claim_name TEXT",
                    "ALTER TABLE candidates ADD COLUMN claim_stage TEXT", "ALTER TABLE candidates ADD COLUMN claim_until INTEGER",
                    "ALTER TABLE inspections ADD COLUMN kind TEXT", "ALTER TABLE inspections ADD COLUMN data TEXT",
                    "ALTER TABLE inspections ADD COLUMN visas TEXT", "ALTER TABLE inspections ADD COLUMN history TEXT",
                    "ALTER TABLE inspections ADD COLUMN regno TEXT", "ALTER TABLE inspections ADD COLUMN resolution TEXT",
                    "ALTER TABLE inspections ADD COLUMN completed INTEGER",
                    "ALTER TABLE orders ADD COLUMN otype TEXT", "ALTER TABLE orders ADD COLUMN stage TEXT",
                    "ALTER TABLE orders ADD COLUMN route TEXT", "ALTER TABLE orders ADD COLUMN visas TEXT",
                    "ALTER TABLE kb_items ADD COLUMN fmt TEXT DEFAULT 'text'", "ALTER TABLE users ADD COLUMN blocked INTEGER DEFAULT 0",
                    "ALTER TABLE attempts ADD COLUMN cd_reset INTEGER", "ALTER TABLE cars ADD COLUMN pub_msg TEXT", "ALTER TABLE discipline ADD COLUMN files TEXT", "ALTER TABLE discipline ADD COLUMN evidence TEXT", "ALTER TABLE attempts ADD COLUMN cd_by INTEGER",
                    "ALTER TABLE users ADD COLUMN callsign TEXT", "ALTER TABLE users ADD COLUMN promo_spent INTEGER",
                    "ALTER TABLE cases ADD COLUMN arch_ch TEXT", "ALTER TABLE cases ADD COLUMN arch_msg TEXT",
                    "ALTER TABLE doc_msgs ADD COLUMN who TEXT", "ALTER TABLE doc_msgs ADD COLUMN extra TEXT",
                    "ALTER TABLE users ADD COLUMN vac_until INTEGER",
                    "ALTER TABLE files ADD COLUMN url TEXT", "ALTER TABLE files ADD COLUMN url_exp INTEGER",
                    "ALTER TABLE acts ADD COLUMN custom TEXT",
                    "ALTER TABLE acts ADD COLUMN rej_note TEXT", "ALTER TABLE raps ADD COLUMN rej_note TEXT",  # причина відмови — бачить автор
                    "ALTER TABLE acts ADD COLUMN parent INTEGER"):  # звіт автора протоколу, за яким зараховано участь напарника
            try:
                await self.conn.execute(sql)
            except Exception:
                pass  # колонка вже є
        await self.conn.execute("DELETE FROM sessions WHERE expires < ?", (now_ms(),))  # прострочені входи не накопичуються
        await self.conn.commit()

    async def close(self):
        if self.conn:
            await self.conn.close()
            self.conn = None

    async def one(self, sql: str, *args) -> dict | None:
        async with self.conn.execute(sql, args) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def all(self, sql: str, *args) -> list[dict]:
        async with self.conn.execute(sql, args) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def run(self, sql: str, *args) -> int:
        cur = await self.conn.execute(sql, args)
        await self.conn.commit()
        return cur.lastrowid

    async def get_setting(self, key: str, default=None):
        row = await self.one("SELECT v FROM settings WHERE k=?", key)
        return json.loads(row["v"]) if row else default

    async def set_setting(self, key: str, value):
        await self.run("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", key, json.dumps(value, ensure_ascii=False))

    async def audit(self, actor: int, action: str, target: int, details: str):
        await self.run("INSERT INTO audit(t,actor,action,target,details) VALUES(?,?,?,?,?)", now_ms(), actor, action, target, details)

    async def snapshot(self, path: str):
        """Цілісна копія бази в окремий файл (для бекапу)."""
        await self.conn.execute("VACUUM INTO ?", (path,))


db = DB()
