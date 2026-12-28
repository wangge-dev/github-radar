"""Business operations shared by CLI and the threaded web server."""
import re
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta
import sys

import config
import db
import exporter
import github_fetcher
import peer_scanner
import queries
import scorer

DEAD_REASON = '仓库已失效或转为私有（HTTP 404）'


def sync_own_published(c, cfg):
    if not cfg.get('local_library_enabled'):
        return 0
    return c.execute("""UPDATE repos SET status='published', decided_at=?
        WHERE status='new' AND full_name IN
        (SELECT repo_full_name FROM peer_mentions WHERE is_own_account=1)""",(db.now(),)).rowcount


def enrichment_queue(c, candidates, created, limit):
    # Recheck decisions after collecting the remote lists, before consuming any slots.
    if not limit:
        return []
    cutoff = (datetime.fromisoformat(db.now()) - timedelta(days=7)).isoformat()
    known, skip = set(), set()
    for name, excluded, recent in c.execute(f"""SELECT full_name,
            NOT ({queries.ACTIVE}) OR (? AND EXISTS(SELECT 1 FROM peer_mentions
                WHERE repo_full_name=repos.full_name AND is_own_account=1)),
            julianday(enriched_at)>=julianday(?) FROM repos""",(c.library_enabled,cutoff)):
        known.add(name)
        if excluded or (recent and name not in created):
            skip.add(name)
    blocked = {r[0] for r in c.execute('SELECT owner_lower FROM blocked_owners')}
    fresh, older = [], []
    for name in dict.fromkeys(candidates):
        if name in skip or name.split('/')[0] in blocked or scorer.is_profile({'full_name':name}):
            continue
        if name in created or name not in known:
            fresh.append(name)
        else:
            older.append(name)
    return (fresh + older)[:limit]


@contextmanager
def scan_lock(root):
    # CLI scheduled scans and a browser scan share the same API quota.
    with (root/'data/scan.lock').open('a+b') as fh:
        fh.seek(0)
        try:
            if sys.platform=='win32':
                import msvcrt
                msvcrt.locking(fh.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(fh,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise ValueError('另一轮扫描还在运行') from None
        yield


def upsert(c, name, cfg, patch=None, sources=()):
    name = name.lower()
    created = db.ensure(c,name)
    previous = db.get(c,name)
    fields = dict(patch or {})
    # Only an explicit, successful link check can reopen a missing repository.
    if previous['penalty_reason']==DEAD_REASON and 'MANUAL' not in sources:
        return None
    if fields.get('stars_total') is not None:
        db.snapshot(c,name,fields,sources)
    elif previous['observed_date']!=db.day():
        fields.update(stars_1d=None,stars_7d=None,trending_rank=None)
    if patch:
        fields['last_seen_at'] = db.now()
    fields.update(scorer.score_repo(previous|fields,db.history(c,name),cfg,previous))
    fields['scored_date'] = db.day()
    db.save(c,name,fields)
    return created


class Radar:
    def __init__(self,root=config.ROOT,client=github_fetcher.GitHub):
        self.root = root
        self.client = client
        cfg = config.load(root)
        db.init(root)
        if self.rescore(cfg):
            exporter.export(root)

    def rescore(self, cfg):
        # Upgrade cached scores even when the last scan ran earlier today.
        changed = False
        with db.session(self.root,True) as c:
            for row in c.execute('SELECT * FROM repos WHERE penalty_reason IS NOT ?', (DEAD_REASON,)):
                repo = dict(row)
                if repo['observed_date'] != db.day():
                    repo.update(stars_1d=None,stars_7d=None,trending_rank=None)
                fields = scorer.score_repo(repo, db.history(c,repo['full_name']),cfg,repo)
                fields.update({k:repo[k] for k in ('stars_1d','stars_7d','trending_rank')})
                if any(row[k]!=v for k,v in fields.items()):
                    db.save(c,repo['full_name'],fields)
                    changed = True
        return changed

    def configure(self, changes):
        with scan_lock(self.root):
            result = config.update(self.root, changes)
            self.rescore(config.load(self.root))
            exporter.export(self.root)
            return result

    def read(self,func,*args,**kwargs):
        with db.session(self.root) as c:
            return func(c,*args,**kwargs)

    def add(self,url):
        name = peer_scanner.slug(url)
        cfg = config.load(self.root)
        gh = self.client(config.token(cfg))
        patch = gh.enrich_repo(name)
        if patch and patch.get('_not_found'):
            raise ValueError('GitHub 返回 404，仓库不存在或为私有')
        if not patch:
            raise ValueError('未入库。'+('，'.join(gh.warnings) or '未获取到公开仓库信息'))
        name = patch['full_name']
        with db.session(self.root,True) as c:
            upsert(c,name,cfg,patch|{'manual':1},['MANUAL'])
            result = queries.detail(c,name)
        exporter.export(self.root)
        return result | {'warnings':gh.warnings}

    def decide(self,name,status,note=None):
        name = peer_scanner.slug(name)
        if status not in db.STATUSES or (note is not None and not isinstance(note,str)):
            raise ValueError('无效的状态或备注')
        with db.session(self.root,True) as c:
            db.get(c,name)
            c.execute("""UPDATE repos SET status=?,user_note=coalesce(?,user_note),decided_at=?
                         WHERE full_name=?""",(status,note,db.now(),name))
        exporter.export(self.root)
        return dict(full_name=name,status=status)

    def decide_batch(self,names,status):
        if status!='seen' or not isinstance(names,list) or not names:
            raise ValueError('请选择本页要标为已阅的仓库')
        names = list(dict.fromkeys(peer_scanner.slug(name) for name in names))
        with db.session(self.root,True) as c:
            stamp = db.now()
            count = c.executemany(f"""UPDATE repos SET status='seen',decided_at=?
                WHERE full_name=? AND status='new' AND {queries.VISIBLE}""",
                [(stamp,name) for name in names]).rowcount
        exporter.export(self.root)
        return dict(updated=count,status=status)

    def sync_published(self):
        with db.session(self.root,True) as c:
            count = sync_own_published(c,config.load(self.root))
        exporter.export(self.root)
        return count

    def block(self,owner,reason='',undo=False):
        if not re.fullmatch(config.OWNER,owner) or not isinstance(reason,str):
            raise ValueError('作者名或原因格式错误')
        with db.session(self.root,True) as c:
            if undo:
                c.execute('DELETE FROM blocked_owners WHERE owner_lower=?',(owner.lower(),))
            else:
                c.execute('INSERT OR REPLACE INTO blocked_owners VALUES(?,?,?)',(owner.lower(),reason,db.now()))
        exporter.export(self.root)
        return dict(owner=owner,blocked=not undo)

    def scan(self,mode='quick',limit_enrich=20,progress=lambda msg:None):
        if mode not in db.MODES or type(limit_enrich) is not int or limit_enrich<0:
            raise ValueError('扫描模式或数量不正确')
        if mode=='peers-only' and not config.load(self.root)['local_library_enabled']:
            raise ValueError('请先在设置中启用本地文章库')
        with scan_lock(self.root):
            return self._scan(mode,limit_enrich,progress)

    def _scan(self,mode,limit,progress):
        cfg = config.load(self.root)
        token = config.token(cfg)
        gh = self.client(token)
        with db.session(self.root,True) as c:
            c.execute("""UPDATE scan_runs SET status='failed',finished_at=?,error_text='扫描意外中断'
                         WHERE status='running'""",(db.now(),))
            run_id = c.execute("INSERT INTO scan_runs(started_at,mode,status) VALUES(?,?,'running')",
                               (db.now(),mode)).lastrowid
        warnings = []
        created, refreshed, dead = set(), set(), set()
        trending, search = set(),set()
        added = read = 0
        status = 'success'
        try:
            with db.session(self.root,True) as c:
                changed = set()
                if cfg['local_library_enabled']:
                    progress('核对文章索引与原文')
                    try:
                        with savepoint(c):
                            peer = peer_scanner.scan_peers(c,cfg)
                    except (OSError,db.sqlite3.Error,ValueError) as err:
                        warnings.append('文章库读取失败。'+str(err))
                    else:
                        warnings.extend(peer['warnings'])
                        read, added = peer['read'],peer['added']
                        changed = peer['changed']
                        created.update(peer['created'])
                    sync_own_published(c,cfg)
                pending = {r[0] for r in c.execute("""SELECT full_name FROM repos
                    WHERE scored_date IS NOT ? AND penalty_reason IS NOT ?""",(db.day(),DEAD_REASON))}
                for name in pending|changed:
                    upsert(c,name,cfg)
                missing = peer_scanner.candidates(c,limit) if c.library_enabled else []
                blocked = {r[0] for r in c.execute('SELECT owner_lower FROM blocked_owners')}
                watched = [r[0] for r in c.execute(f"""SELECT full_name FROM repos
                    WHERE {queries.ACTIVE} AND (status IN ('shortlist','testing','watching') OR manual=1)
                    ORDER BY enriched_at,decided_at DESC,full_name""")]
            if mode!='peers-only':
                rich = mode=='full' and bool(token)
                if mode=='full' and not rich:
                    warnings.append('未配置令牌，已降级为日周榜和重点关键词扫描')
                patches,tags = defaultdict(dict),defaultdict(set)

                def collect(rows,source,seen):
                    for row in rows:
                        name = row['full_name'].lower()
                        if name.split('/')[0] in blocked:
                            continue
                        seen.add(name)
                        tags[name].add(source)
                        item = patches[name]
                        rank = item.get('trending_rank')
                        item.update(row)
                        if rank:
                            item['trending_rank'] = min(rank,item['trending_rank'])

                for period in ('daily','weekly'):
                    progress('读取 GitHub '+('日榜' if period=='daily' else '周榜'))
                    collect(gh.trending(period),'TRENDING_'+period.upper(),trending)
                business, authors = [],[]
                for category,group in cfg['keyword_groups'].items():
                    if not rich and group['priority']!='S':
                        continue
                    progress('搜索 '+category)
                    results = gh.search(group['keywords'])
                    collect(results,'SEARCH',search)
                    # Include one fresh result per track before filling with chart leaders.
                    business.extend([x['full_name'] for x in results if x['full_name'] in patches][:1])
                if rich:
                    for owner in cfg['watch_owners']:
                        if gh.stopped:
                            break
                        if owner.lower() not in blocked:
                            progress('检查关注作者 '+owner)
                            results = gh.owner_repos(owner)
                            collect(results,'OWNER',search)
                            authors.extend([x['full_name'] for x in results if x['full_name'] in patches][:1])
                queue = missing[:]
                if rich:
                    # Rotate author checks daily. An untouched historical repo gets its first check too.
                    if authors:
                        i = db.date.today().toordinal() % len(authors)
                        authors = authors[i:]+authors[:i]
                    queue.extend(watched[:max(1,limit//5)])
                    queue.extend(authors[:max(1,limit//6)])
                queue.extend(list(patches)[:3])
                queue.extend(business)
                queue.extend(patches)
                queue.extend(watched)
                with db.session(self.root) as c:
                    queue = enrichment_queue(c,queue,created,limit)
                for i,name in enumerate(queue,1):
                    if gh.stopped:
                        break
                    progress(f'体检 {i}/{len(queue)} · {name}')
                    item = gh.enrich_repo(name)
                    if item and item.get('_not_found'):
                        patches[name] = item
                    elif item:
                        # Keep the article identity even when the API follows a rename.
                        patches[name].update(item)
                        tags[name].add('DETAIL')
                progress('保存快照并核算九项得分')
                with db.session(self.root,True) as c:
                    for name,patch in patches.items():
                        try:
                            with savepoint(c):
                                if patch.get('_not_found'):
                                    inserted = db.ensure(c,name)
                                    c.execute("""UPDATE repos SET enriched_at=?,is_blocked=1,
                                        status='ignored',score_total=0,penalty_reason=?,caveats=?
                                        WHERE full_name=?""",(db.now(),DEAD_REASON,
                                        'GitHub 返回 404，仓库可能已删除、更名或转为私有',name))
                                else:
                                    inserted = upsert(c,name,cfg,patch,tags[name])
                            if inserted:
                                created.add(name)
                            if patch.get('_not_found'):
                                dead.add(name)
                            elif inserted is False and name not in created:
                                refreshed.add(name)
                        except (ValueError,TypeError,db.sqlite3.Error,OverflowError) as err:
                            warnings.append(f'{name} 入库失败 {type(err).__name__}')
            warnings.extend(gh.warnings)
            if warnings:
                status = 'partial'
        except Exception as err:
            status = 'failed'
            warnings.append(f'扫描中断 {type(err).__name__} {err}')
        message = f'新发现 {len(created):,} 个仓库，同步刷新 {len(refreshed):,} 个已有仓库'
        if dead:
            message += f'，归档失效仓 {len(dead):,} 个'
        if cfg['local_library_enabled']:
            message += f'，重读文章 {read:,} 篇，新增提及 {added:,} 条'
        error = '\n'.join(dict.fromkeys(warnings))
        if token:
            error = error.replace(token,'[已隐藏]')
        with db.session(self.root,True) as c:
            c.execute("""UPDATE scan_runs SET finished_at=?,status=?,trending_count=?,search_count=?,
                peer_new_count=?,repos_updated=?,rate_limit_remaining=?,summary_text=?,error_text=?,
                new_found=?,refreshed=?,dead_archived=? WHERE id=?""",
                (db.now(),status,len(trending),len(search),added,len(created|refreshed|dead),gh.remaining,message,error,
                 len(created),len(refreshed),len(dead),run_id))
            result = dict(c.execute('SELECT * FROM scan_runs WHERE id=?',(run_id,)).fetchone())
        progress('刷新 AI 导出')
        exporter.export(self.root)
        return result


@contextmanager
def savepoint(c):
    c.execute('SAVEPOINT repo')
    try:
        yield
    except Exception:
        c.execute('ROLLBACK TO repo')
        raise
    finally:
        c.execute('RELEASE repo')
