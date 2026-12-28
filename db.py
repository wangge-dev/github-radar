"""SQLite persistence. A connection belongs to one request or scan thread."""
import json
import config
from scorer import PROFILE_REASON
import sqlite3
from datetime import datetime, date, timedelta
from contextlib import closing, contextmanager

STATUSES = ('new','shortlist','testing','published','watching','seen','ignored')
MODES = ('quick','full','peers-only')
REPO_COLUMNS = f"""(
 full_name TEXT PRIMARY KEY CHECK(full_name=lower(full_name)), display_name TEXT,
 html_url TEXT, owner TEXT, name TEXT, description TEXT, topics_json TEXT DEFAULT '[]',
 language TEXT, license_spdx TEXT, stars_total INTEGER, stars_1d INTEGER, stars_7d INTEGER,
 forks INTEGER, open_issues INTEGER, created_at TEXT, pushed_at TEXT, homepage TEXT,
 has_cn_hint INTEGER, has_win_installer INTEGER, has_skill_or_mcp INTEGER, has_mac_installer INTEGER,
 deploy_tier TEXT, deploy_reason TEXT, tracks_json TEXT DEFAULT '[]', primary_category TEXT,
 category_priority TEXT, score_total INTEGER DEFAULT 0 CHECK(score_total BETWEEN 0 AND 100),
 score_breakdown_json TEXT DEFAULT '[]', one_liner_zh TEXT, target_audience TEXT, input_output TEXT,
 caveats TEXT, test_material_hint TEXT, readme_excerpt TEXT, latest_release_tag TEXT,
 latest_release_at TEXT, latest_release_notes TEXT, first_seen_at TEXT, last_seen_at TEXT,
 status TEXT NOT NULL DEFAULT 'new' CHECK(status IN {STATUSES}),
 user_note TEXT DEFAULT '', decided_at TEXT, is_blocked INTEGER DEFAULT 0,
 penalty_reason TEXT, trending_rank INTEGER, archived INTEGER, size INTEGER, signals TEXT,
 enriched_at TEXT, manual INTEGER DEFAULT 0, wakeup_date TEXT, scored_date TEXT, observed_date TEXT
)
"""
SCHEMA = 'CREATE TABLE IF NOT EXISTS repos' + REPO_COLUMNS + """;
CREATE INDEX IF NOT EXISTS rank_idx ON repos(score_total DESC,last_seen_at DESC);
CREATE INDEX IF NOT EXISTS status_idx ON repos(status);
CREATE INDEX IF NOT EXISTS owner_idx ON repos(lower(owner));
CREATE INDEX IF NOT EXISTS category_idx ON repos(primary_category,deploy_tier);
CREATE TABLE IF NOT EXISTS daily_snapshots(
 repo_full_name TEXT REFERENCES repos(full_name), snap_date TEXT, stars_total INTEGER,
 stars_1d INTEGER, stars_7d INTEGER, trending_rank INTEGER, source_tags_json TEXT,
 PRIMARY KEY(repo_full_name,snap_date)
);
CREATE INDEX IF NOT EXISTS snap_idx ON daily_snapshots(snap_date);
CREATE TABLE IF NOT EXISTS peer_mentions(
 repo_full_name TEXT REFERENCES repos(full_name), account TEXT, article_title TEXT, article_date TEXT,
 local_md_path TEXT, is_own_account INTEGER NOT NULL, extracted_at TEXT,
 PRIMARY KEY(repo_full_name,account,article_title)
);
CREATE INDEX IF NOT EXISTS peer_idx ON peer_mentions(is_own_account,article_date DESC);
CREATE INDEX IF NOT EXISTS path_idx ON peer_mentions(local_md_path);
CREATE TABLE IF NOT EXISTS peer_scan_state(
 path TEXT PRIMARY KEY, mtime INTEGER, metadata TEXT
);
CREATE TABLE IF NOT EXISTS blocked_owners(owner_lower TEXT PRIMARY KEY, reason TEXT, blocked_at TEXT);
CREATE TABLE IF NOT EXISTS scan_runs(
 id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, mode TEXT, status TEXT,
 trending_count INTEGER DEFAULT 0, search_count INTEGER DEFAULT 0, peer_new_count INTEGER DEFAULT 0,
 repos_updated INTEGER DEFAULT 0, rate_limit_remaining INTEGER, summary_text TEXT, error_text TEXT,
 new_found INTEGER, refreshed INTEGER, dead_archived INTEGER
);
"""


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def day(ago=0):
    return (date.today()-timedelta(days=ago)).isoformat()


class Connection(sqlite3.Connection):
    library_enabled: bool


def connect(root):
    c = sqlite3.connect(root/'data/github_radar.sqlite3', timeout=30, factory=Connection)
    c.library_enabled = config.load(root)["local_library_enabled"]
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA temp_store=MEMORY')
    return c


def init(root):
    (root/'data').mkdir(parents=True, exist_ok=True)
    with closing(connect(root)) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript(SCHEMA)
        # SQLite cannot alter a CHECK in place. Keep child tables pointing at repos.
        c.execute('PRAGMA foreign_keys=OFF')
        with c:
            c.execute('BEGIN IMMEDIATE')
            sql = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='repos'").fetchone()[0]
            if "'seen'" not in sql:
                indexes = c.execute("""SELECT sql FROM sqlite_master WHERE tbl_name='repos'
                    AND type IN ('index','trigger') AND sql IS NOT NULL""").fetchall()
                c.execute('CREATE TABLE repos_v21' + REPO_COLUMNS)
                columns = ','.join(r[1] for r in c.execute('PRAGMA table_info(repos)'))
                c.execute(f'INSERT INTO repos_v21 ({columns}) SELECT {columns} FROM repos')
                c.execute('DROP TABLE repos')
                c.execute('ALTER TABLE repos_v21 RENAME TO repos')
                for statement, in indexes:
                    c.execute(statement)
                if c.execute('PRAGMA foreign_key_check').fetchone():
                    raise sqlite3.IntegrityError('升级失败，仓库关联记录不完整')
            fields = {r[1] for r in c.execute('PRAGMA table_info(scan_runs)')}
            for field in ('new_found','refreshed','dead_archived'):
                if field not in fields:
                    c.execute(f'ALTER TABLE scan_runs ADD COLUMN {field} INTEGER')
        c.execute('PRAGMA foreign_keys=ON')


@contextmanager
def session(root, write=False):
    with closing(connect(root)) as c, c:
        c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield c


def rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql,args)]


def ensure(c, name):
    owner, repo = name.split('/')
    stamp = now()
    result = c.execute("""INSERT OR IGNORE INTO repos
        (full_name,display_name,html_url,owner,name,first_seen_at,last_seen_at,is_blocked,penalty_reason)
        VALUES(?,?,?,?,?,?,?,?,?)""",(name.lower(),name,'https://github.com/'+name,owner,repo,stamp,stamp,
        int(owner.lower()==repo.lower()), PROFILE_REASON if owner.lower()==repo.lower() else None))
    return result.rowcount == 1


def history(c, name):
    if not c.library_enabled:
        return []
    return rows(c, """SELECT * FROM peer_mentions WHERE repo_full_name=?
                       ORDER BY article_date DESC,account""",(name,))


def get(c, name):
    row = c.execute('SELECT * FROM repos WHERE full_name=?',(name.lower(),)).fetchone()
    if row is None:
        raise KeyError('仓库尚未入库')
    return dict(row)


def snapshot(c, name, patch, tags, today=None):
    """Prefer calendar day differences. No interpolation across missing days."""
    d = today or date.today()
    stamp = d.isoformat()
    prev = {r['snap_date']:r for r in c.execute(
        'SELECT * FROM daily_snapshots WHERE repo_full_name=? AND snap_date BETWEEN ? AND ?',
        (name,(d-timedelta(days=7)).isoformat(),stamp))}
    current = dict(prev[stamp]) if stamp in prev else {}
    total = patch['stars_total']
    for n in (1,7):
        field = f'stars_{n}d'
        ref = prev.get((d-timedelta(days=n)).isoformat())
        patch[field] = total-ref['stars_total'] if ref else patch.get(field,current.get(field))
    patch['observed_date'] = stamp
    patch['trending_rank'] = patch.get('trending_rank',current.get('trending_rank'))
    sources = sorted(set(json.loads(current.get('source_tags_json','[]'))) | set(tags))
    c.execute("""INSERT OR REPLACE INTO daily_snapshots VALUES(?,?,?,?,?,?,?)""",
              (name,stamp,total,patch['stars_1d'],patch['stars_7d'],patch['trending_rank'],json.dumps(sources)))


def save(c, name, fields):
    # Only internal fetcher/scorer keys may be written here.
    valid = {r[1] for r in c.execute('PRAGMA table_info(repos)')}
    keys = sorted((fields.keys() & valid) - {'status','user_note','decided_at','full_name','first_seen_at'})
    sql = ','.join(f'{k}=?' for k in keys)
    c.execute(f'UPDATE repos SET {sql} WHERE full_name=?', [fields[k] for k in keys]+[name])
