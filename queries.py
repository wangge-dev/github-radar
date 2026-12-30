"""Shared filters for HTTP, CLI and exports."""
import json
import db
from scorer import TIERS, TRACKS, age, recent

WEEKLY_LOGIC = '从近 7 天活跃或更新的项目中，按综合分选出前 5 名。已阅、已忽略和已发布的项目不再入选。'
SOURCES = dict(TRENDING_DAILY='GitHub 热榜', TRENDING_WEEKLY='GitHub 热榜',
               OWNER='关注作者', SEARCH='搜索发现', MANUAL='手动收录', DETAIL='GitHub 详情')


def this_week(field, aware=False):
    # pushed_at / latest_release_at 来自 GitHub，是 UTC 时间：先换算到本机
    # 日期再比窗口，否则凌晨的推送 UTC 日期还是昨天，会被误判出近 7 天。
    # wakeup_date / snap_date 本就是本机纯日期，直接截取，避免被时区推移。
    # aware 字段里若混有纯日期/无时区值（旧数据），仍按原日期算。
    if aware:
        day = (f"(CASE WHEN {field} GLOB '*Z' OR {field} GLOB '*[+-]??:??' "
               f"THEN date(datetime({field},'localtime')) ELSE substr({field},1,10) END)")
    else:
        day = f"substr({field},1,10)"
    return f"{day} BETWEEN date('now','localtime','-6 days') AND date('now','localtime')"


# A visit by our scanner alone is not activity by the project.
RELEASE = this_week('latest_release_at', aware=True)
ACTIVITY = f"""({this_week('pushed_at', aware=True)} OR {RELEASE} OR {this_week('wakeup_date')}
    OR EXISTS(SELECT 1 FROM daily_snapshots s WHERE s.repo_full_name=repos.full_name
        AND {this_week('s.snap_date')} AND (s.stars_1d>0 OR s.trending_rank>0)))"""


VISIBLE = "is_blocked=0 AND lower(owner) NOT IN (SELECT owner_lower FROM blocked_owners)"
ACTIVE = VISIBLE + " AND status NOT IN ('ignored','published','seen')"
VIEWS = {
    'all':'1',
    'top':ACTIVE+' AND score_total>=65',
    'fresh':ACTIVE+' AND substr(first_seen_at,1,10)=?',
    'shortlist':VISIBLE+" AND status IN ('shortlist','testing')",
    'niche':ACTIVE+" AND tracks_json LIKE '%B_NICHE%' AND stars_total BETWEEN 0 AND 999",
    'peer':ACTIVE+" AND tracks_json LIKE '%PEER_NEW%'",
    'wakeup':VISIBLE+f" AND status!='ignored' AND ({RELEASE} OR {this_week('wakeup_date')})",
    'weekly':ACTIVE+' AND '+ACTIVITY,
    'ignored':f"(status='ignored' OR NOT ({VISIBLE}))",
    'ranked':ACTIVE,
}
SORTS = dict(score='score_total DESC', first_seen='first_seen_at DESC', stars_1d='stars_1d DESC',
             stars_total='stars_total DESC', recent="max(coalesce(pushed_at,''),coalesce(latest_release_at,''),coalesce(wakeup_date,'')) DESC" )
FIELDS = """full_name,display_name,html_url,owner,name,description,language,stars_total,stars_1d,
 stars_7d,license_spdx,deploy_tier,deploy_reason,tracks_json,primary_category,category_priority,
 score_total,one_liner_zh,target_audience,input_output,caveats,test_material_hint,latest_release_tag,
 pushed_at,latest_release_at,wakeup_date,manual,trending_rank,first_seen_at,last_seen_at,observed_date,status,user_note,decided_at,is_blocked,penalty_reason,
 lower(owner) IN (SELECT owner_lower FROM blocked_owners) AS owner_blocked"""


def source_summary(c, r, history):
    if history:
        article = next((m for m in history if m['is_own_account']), history[0])
        label = '已写' if article['is_own_account'] else article['account']
        return label + (' · ' + article['article_date'][5:10] if article['article_date'] else '')
    tags = set()
    for row in c.execute("""SELECT source_tags_json FROM daily_snapshots
            WHERE repo_full_name=? ORDER BY snap_date DESC""", (r['full_name'],)):
        tags = set(json.loads(row[0])) - {'DETAIL'}
        if tags:
            break
    if r.get('manual'):
        tags.add('MANUAL')
    source = next((label for key,label in SOURCES.items() if key in tags), 'GitHub')
    release = r.get('latest_release_tag')
    pushed = r.get('pushed_at')
    if release and (source == '关注作者' or not pushed or (r.get('latest_release_at') or '') >= pushed):
        return f'{source} · {release}'
    days = age(pushed, db.date.today())
    if days is not None and days >= 0:
        return source + (' · 今天活跃' if days == 0 else f' · {days:,} 天前更新')
    if r.get('trending_rank') and r['observed_date'] == db.day():
        return source + ' · 今天上榜'
    return source + (' · ' + r['observed_date'][5:10] + ' 记录' if r['observed_date'] else ' · 待补资料')


def present(c, r, export):
    history = db.history(c, r['full_name'])
    r['tracks'] = [TRACKS[t] for t in json.loads(r.pop('tracks_json')) if t in TRACKS
                   and (t != 'PEER_NEW' or c.library_enabled)]
    r['deploy_label'] = TIERS.get(r['deploy_tier'], '待核对')
    r['source_summary'] = source_summary(c, r, history)
    if '版本更新' in r['tracks'] and not any(recent(r[k],db.date.today(),7) for k in ('latest_release_at','wakeup_date')):
        r['tracks'].remove('版本更新')
    if export:
        r['mentions'] = history
        r['breakdown'] = json.loads(r.pop('score_breakdown_json'))
        best = sorted((x for x in r['breakdown'] if x['score']), key=lambda x:-x['score'])
        reasons = [x['reason'] for x in best[:2]]
        r['reasons'] = (reasons + [r['source_summary'], '评分依据有限，请核对仓库说明'])[:2]
    return r


def detail(c, name):
    r = present(c, db.get(c,name), True)
    r['snapshots'] = db.rows(c,'SELECT * FROM daily_snapshots WHERE repo_full_name=? ORDER BY snap_date',
                             (r['full_name'],))
    for snap in r['snapshots']:
        snap['sources'] = list(dict.fromkeys(SOURCES[t] for t in json.loads(snap.pop('source_tags_json')) if t in SOURCES))
    r['owner_blocked'] = bool(c.execute('SELECT 1 FROM blocked_owners WHERE owner_lower=lower(?)',
                                        (r['owner'],)).fetchone())
    return r


def select(c, view='all', *, category='', deploy_tier='', q='', sort='score', limit=30, offset=0,
           track='', min_score=0, status='', since=None, export=False, newest_peer=False):
    if view not in VIEWS or sort not in SORTS:
        raise ValueError('无效的视图或排序')
    where, args = [VIEWS[view]], [db.day()] if view=='fresh' else []
    where.append('score_total>=?')
    args.append(int(min_score))
    if view == 'peer' and not c.library_enabled:
        where.append('0')
    for field, value in [('primary_category',category),('deploy_tier',deploy_tier),('status',status)]:
        if value:
            where.append(field+'=?')
            args.append(value)
    if track:
        where.append('instr(tracks_json,?)>0')
        code = next((k for k,v in TRACKS.items() if v == track), track.upper())
        args.append(json.dumps(code))
    if q:
        where.append("""(instr(lower(full_name||' '||coalesce(description,'')||' '||topics_json||' '||
                      coalesce(one_liner_zh,'')||' '||user_note||' '||coalesce(readme_excerpt,'')),lower(?))
                      OR (? AND EXISTS(SELECT 1 FROM peer_mentions WHERE repo_full_name=repos.full_name AND
                      instr(lower(account||' '||article_title),lower(?)))))""")
        args.extend([q,c.library_enabled,q])
    if since:
        where.append('substr(last_seen_at,1,10)>=?')
        args.append(since)
    clause = ' FROM repos WHERE '+' AND '.join(where)
    count = c.execute('SELECT count(*)'+clause,args).fetchone()[0]
    order = SORTS[sort]
    if newest_peer or view=='peer':
        latest = '(SELECT max(article_date) FROM peer_mentions WHERE repo_full_name=full_name AND is_own_account=0) DESC'
        order = latest if newest_peer or sort=='recent' else order+', '+latest
    if view == 'weekly':
        count, order = min(5,count), SORTS['score']
        limit = min(max(0,5-max(0,int(offset))), int(limit) if int(limit)>=0 else 5)
    fields = FIELDS + (',score_breakdown_json' if export else '')
    sql = f'SELECT {fields} {clause} ORDER BY {order},score_total DESC,last_seen_at DESC,full_name LIMIT ? OFFSET ?'
    result = db.rows(c,sql, args+[int(limit),max(0,int(offset))])
    return dict(total=count,items=[present(c,r,export) for r in result])


def weekly(c):
    return select(c,'weekly',limit=5,export=True) | dict(logic=WEEKLY_LOGIC, date=db.day())


def overview(c,root):
    today = db.day()
    stats = {k:c.execute('SELECT count(*) FROM repos WHERE '+expr,(today,) if k=='fresh' else ()).fetchone()[0]
             for k,expr in VIEWS.items() if k!='ranked' and (k!='peer' or c.library_enabled)}
    stats['weekly'] = min(stats['weekly'],5)
    row = c.execute('SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1').fetchone()
    run = dict(row) if row else None
    if run:
        if not c.library_enabled and run['summary_text']:
            run['summary_text'] = run['summary_text'].split('，重读文章')[0]
        if not c.library_enabled and run['error_text']:
            run['error_text'] = '\n'.join(line for line in run['error_text'].splitlines()
                                          if '文章' not in line and '总库' not in line)
    return dict(stats=stats,today=today,last_scan=run,local_library_enabled=c.library_enabled,
                exports_dir=str((root/'exports').resolve()),
                blocked_owners=db.rows(c,'SELECT * FROM blocked_owners ORDER BY owner_lower'))
