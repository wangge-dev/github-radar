"""Resolve account metadata in the index. Only Markdown supplies links."""
from contextlib import closing
import html
import json
from pathlib import Path
import re
import sqlite3
import stat

from config import OWNER
import db

SLUG = rf'({OWNER})/([a-zA-Z0-9_.-]{{1,104}})'
LINK = re.compile(rf'(?<![a-z0-9_.-])(?:https?://)?(?:www\.)?github\.com/\s*{SLUG}', re.I)
RESERVED = set('orgs users features collections about topics settings marketplace sponsors login search explore trending events notifications apps enterprise organizations site pricing security discussions issues pulls actions codespaces new'.split())


def normalize(owner, repo):
    repo = re.sub(r'\.git(?:cd|cp|conda|npm|pip|python|bash)?$', '', repo.rstrip('.'), flags=re.I).rstrip('.')
    if not repo or len(repo)>100 or owner.lower() in RESERVED or repo.lower() in ('.git','..'):
        raise ValueError('仓库名无效')
    return (owner+'/'+repo).lower()


def slug(value):
    match = re.fullmatch(rf'(?:(?:https?://)?(?:www\.)?github\.com/)?{SLUG}(?:[/?#]\S*)?',
                         value.strip(), re.I)
    if not match:
        raise ValueError('请输入 GitHub 仓库链接或 owner/repo')
    return normalize(*match.groups())


def extract_repos(text):
    if 'github' not in text.lower():
        return set()
    # Exclude archive metadata, WeChat UI and reader comments. Only the author's text counts.
    text = text.partition('## 正文阅读副本')[2] if '## 正文阅读副本' in text else text
    text = re.split(r'(?m)^(?:精选留言|预览时标签不可点|分享\s+留言\s+收藏\s+听过)[ \t]*\r?$',text,maxsplit=1)[0]
    text = re.sub(r'(?i)(github\.com/[\w-]+/)\s*\n[ \t>]*(?=[a-z0-9_.-])',r'\1',text)
    text = re.sub(r'(?<=[/_-])[ \t]*\r?\n[ \t>]*(?=[a-zA-Z0-9_.-])','',html.unescape(text))
    # A Markdown link followed by a pasted URL may have no separating space.
    text = re.sub(r'(?i)https?://',r' \g<0>',text)
    text = re.sub(r'(?i)(?:hugging\s*face|modelscope)(?=(?:地址)?[:：])',' ',text)
    text = re.sub(r'(?i)(?<=\w)\d\.\s+(?=clawhub[:：])',' ',text)
    text = re.sub(r'Apple(?=\s+Skill\s+原文)',' ',text)
    found = set()
    for m in LINK.finditer(text):
        try:
            owner, repo = m.groups()
            # A flattened code block can turn "git clone .../Name\ncd Name" into ".../Namecd Name".
            if re.search(r'\bclone\s*$',text[max(0,m.start()-20):m.start()],re.I):
                tail = text[m.end():m.end()+140].lstrip()
                if repo.endswith('cd') and tail.lower().startswith(repo[:-2].lower()):
                    repo = repo[:-2]
                elif repo.endswith('cp') and tail.startswith('.env'):
                    repo = repo[:-2]
            name = normalize(owner,repo)
            if name not in {'username/repo','user/repo','your-username/your-repo'}:
                found.add(name)
        except ValueError:
            continue
    return found


def articles(cfg):
    path = Path(cfg['wechat_library_db']).resolve(strict=True)
    accounts = list(dict.fromkeys([cfg['own_account'],*cfg['peer_accounts']]))
    params = ','.join('?' for _ in accounts)
    # immutable prevents creation of journal or shared-memory sidecars in the library.
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as src:
        src.execute('PRAGMA query_only=ON')
        src.execute('PRAGMA temp_store=MEMORY')
        multi = src.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone()
        account = 'b.name' if multi else 'a.account'
        join = 'JOIN accounts b ON b.article=a.id' if multi else ''
        data = src.execute(f"""SELECT a.path,a.day,a.title,{account} FROM articles a {join}
                                WHERE {account} IN ({params})""",accounts)
        grouped = {}
        for path, day, title, name in data:
            grouped.setdefault(path,[]).append((name,day or '',title or '',int(name==cfg['own_account'])))
    return grouped


def scan_peers(c, cfg):
    if not cfg.get('local_library_enabled'):
        return dict(paths=0, read=0, added=0, changed=set(), created=set(), warnings=[])
    if not cfg['wechat_library_articles_dir'] or not cfg['wechat_library_db']:
        raise ValueError('文章库路径为空')
    root = Path(cfg['wechat_library_articles_dir']).resolve(strict=True)
    state = {r['path']:r for r in c.execute('SELECT * FROM peer_scan_state')}
    stamp = db.now()
    changed, created, warnings = set(), set(), []
    read = added = 0
    index = articles(cfg)
    for raw, records in index.items():
        try:
            # The real index stores 全部文章/file.md relative to library root.
            p = Path(raw.replace('\\','/'))
            if not p.is_absolute():
                p = (root.parent if p.parts[0]==root.name else root)/p
            if p.parent != root or p.suffix.lower()!='.md':
                raise ValueError('索引路径越界')
            path = str(p)
            info = p.lstat()
            if not stat.S_ISREG(info.st_mode) or getattr(info,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError('跳过链接文件')
            meta = json.dumps(sorted(records),ensure_ascii=False)
            old = state.get(path)
            if old and old['mtime']==info.st_mtime_ns and old['metadata']==meta:
                continue
            found = extract_repos(p.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError, IndexError) as exc:
            warnings.append(f'文章读取失败 {raw} {exc}')
            continue
        read += 1
        prior = {(r[0],r[1],r[2]) for r in c.execute(
            'SELECT repo_full_name,account,article_title FROM peer_mentions WHERE local_md_path=?',(path,))}
        changed.update(x[0] for x in prior)
        c.execute('DELETE FROM peer_mentions WHERE local_md_path=?',(path,))
        for name in sorted(found):
            if db.ensure(c,name):
                created.add(name)
            changed.add(name)
            for account,day,title,own in records:
                result = c.execute("""INSERT INTO peer_mentions VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(repo_full_name,account,article_title) DO UPDATE SET
                   article_date=excluded.article_date,local_md_path=excluded.local_md_path,
                   is_own_account=excluded.is_own_account,extracted_at=excluded.extracted_at
                   WHERE excluded.article_date >= peer_mentions.article_date""",
                   (name,account,title,day,path,own,stamp))
                if result.rowcount and not own and (name,account,title) not in prior:
                    added += 1
        c.execute('INSERT OR REPLACE INTO peer_scan_state VALUES(?,?,?)',(path,info.st_mtime_ns,meta))
    # A removed account must stop participating even when no article changed.
    selected = {cfg['own_account'],*cfg['peer_accounts']}
    for row in c.execute('SELECT DISTINCT account FROM peer_mentions').fetchall():
        if row[0] not in selected:
            changed.update(x[0] for x in c.execute('SELECT repo_full_name FROM peer_mentions WHERE account=?',(row[0],)))
            c.execute('DELETE FROM peer_scan_state WHERE path IN (SELECT local_md_path FROM peer_mentions WHERE account=?)',(row[0],))
            c.execute('DELETE FROM peer_mentions WHERE account=?',(row[0],))
    return dict(paths=len(index), read=read, added=added, changed=changed, created=created, warnings=warnings)


def candidates(c, limit=10):
    if not c.library_enabled:
        return []
    return [r[0] for r in c.execute("""SELECT m.repo_full_name FROM peer_mentions m
        JOIN repos r ON r.full_name=m.repo_full_name
        WHERE m.article_date BETWEEN ? AND ? AND m.is_own_account=0 AND r.enriched_at IS NULL
        AND r.is_blocked=0 AND r.status NOT IN ('ignored','published','seen')
        AND NOT EXISTS(SELECT 1 FROM peer_mentions own WHERE own.repo_full_name=r.full_name AND own.is_own_account=1)
        AND lower(r.owner) NOT IN (SELECT owner_lower FROM blocked_owners)
        GROUP BY m.repo_full_name ORDER BY max(m.article_date) DESC,count(distinct account) DESC,
        m.repo_full_name LIMIT ?""",(db.day(6),db.day(),limit))]
