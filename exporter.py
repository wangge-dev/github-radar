"""All consumers see whole UTF-8 files, including on Windows."""
from html import escape
import config
import db
import queries


def summary(c,root):
    def items(view,limit,**kw):
        return queries.select(c,view,limit=limit,export=True,**kw)['items']
    return dict(**queries.overview(c,root),generated_at=db.now(),
                today_top15=items('top',15,since=db.day()),
                fresh_top15=items('fresh',15),
                niche_top10=items('niche',10,min_score=55),
                peer_top10=items('peer',10,newest_peer=True),
                shortlist=items('shortlist',-1),
                weekly_top5=queries.weekly(c)['items'], weekly_logic=queries.WEEKLY_LOGIC)


def num(n, delta=False):
    return '—' if n is None else format(n,'+,d' if delta else ',d')


def clean(value):
    return escape(' '.join(str(value or '—').split()),quote=False)


def card(r):
    reason = '。'.join(r['reasons']) or '暂缺依据'
    lines = [
        f"- [{r['display_name']}]({r['html_url']})｜{r['score_total']} 分｜Star {num(r['stars_total'])} "
        f"（日 {num(r['stars_1d'],True)} / 周 {num(r['stars_7d'],True)}）｜{r['deploy_label']} · {clean(r['deploy_reason'])}",
        f"  用途｜{clean(r['one_liner_zh'])}（{clean(r['input_output'])} · {clean(r['target_audience'])}）",
        f"  依据｜{clean(reason)}",
        f"  来源｜{clean(r['source_summary'])}",
        f"  边界｜{clean(r['caveats'])}",
        f"  实测｜{clean(r['test_material_hint'])}"
    ]
    return '  \n'.join(lines)


def section(title, rows):
    return '## '+title+'\n\n'+('\n\n'.join(map(card,rows)) or '暂无符合条件的仓库。')+'\n\n'


def weekly_markdown(items, today):
    return (f'# 本周精选 · 截至 {today}\n\n筛选逻辑：{queries.WEEKLY_LOGIC}\n\n'
            + section('入选项目', items))


def export(root):
    # Serialize writers and take the snapshot after acquiring the SQLite write lock.
    with db.session(root,True) as c:
        out = root/'exports'
        data = summary(c,root)
        week = section('本周精选',data['weekly_top5'])
        news = queries.select(c,'wakeup',limit=3,min_score=55,export=True)['items']
        news += [r for r in data['peer_top10'] if r['score_total']>=55]
        news = list({r['full_name']:r for r in news}.values())[:3]
        today = data['generated_at'][:10]
        daily = f'# {today} 开源监测日报\n\n'
        if data['last_scan'] and data['last_scan']['status']!='success':
            daily += '最近一次扫描未完整完成，请先核对扫描记录。\n\n'
        daily += section('今日优先实测',data['today_top15'][:3])
        daily += section('潜力新星',data['niche_top10'][:3])
        daily += section('近期更新',news)+week
        queue = '# 待测清单\n\n'
        for r in data['shortlist']:
            queue += card(r)+'\n\n'
            queue += ('实测中' if r['status']=='testing' else '待测中')+' · 备注 '+clean(r['user_note'])+'\n\n'
            for m in r['mentions']:
                queue += f"- {clean(m['account'])} {clean(m['article_date'])} · {clean(m['article_title'])} · "+chr(96)+m['local_md_path']+chr(96)+'\n'
            queue += '\n'
        config.atomic(out/'daily'/f'{today}_开源监测日报.md',daily)
        config.atomic(out/'weekly_top5.md',weekly_markdown(data['weekly_top5'],today))
        config.atomic(out/'shortlist.md',queue if data['shortlist'] else queue+'暂无待实测仓库。\n')
        config.atomic(out/'shortlist.json',config.dumps(data['shortlist']))
        config.atomic(out/'latest_summary.json',config.dumps(data))
        return str(out.resolve())
