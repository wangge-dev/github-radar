"""Pure, reproducible selection rules. Scores describe evidence, not a live test."""
import json
import re
from datetime import date, datetime
from functools import lru_cache


PROFILE_REASON = '个人主页 Profile 仓库，非独立开源工具'
TRACKS = dict(A_HOT='热榜', B_NICHE='细分命中', C_WAKEUP='版本更新', PEER_NEW='资讯提及', MANUAL='手动收录')
TIERS = dict(A='开箱即用', B='Skill / 桌面端', C='Python / 脚本', D='Docker 部署', E='高配 / 源码')


def is_profile(repo):
    owner, _, name = (repo.get('full_name') or '').partition('/')
    owner = repo.get('owner') or owner
    name = repo.get('name') or name
    return bool(owner and owner.lower() == name.lower())


# These are test recipes. A matching word does not prove the proposed output exists.
RECIPES = {
    '智能助手与工具': ('自动化工具使用者', '任务说明 → 工具调用结果', '用模拟清单核对文件和网络访问范围'),
    '图像与设计': ('设计人员', '图片或描述 → 设计素材', '用无商标的自制图片检查输出尺寸和边缘'),
    '搜索与研究': ('研究人员', '问题和文档 → 可追溯的检索结果', '用两篇自制资料核对引文出处'),
    '开发与测试': ('开发者', '示例代码 → 检查结果', '用一个含已知错误的最小样例检查结果'),
    '写作与排版': ('内容创作者', '示例文稿 → 排版结果', '用带表格和标题的短文核对导出格式'),
    '电商跨境': ('电商运营', '商品与评论 → 选品或竞品对照表', '用 3 个虚构商品和 10 条模拟评论核对差异'),
    '数据分析与办公自动化': ('办公与数据分析人员', '表格或单据 → 可复核的数据', '用 10 行脱敏订单和一张模拟单据核对行数与合计'),
    '浏览器自动化与网页采集': ('运营与信息采集人员', '授权页面 → 结构化记录', '用两页本地测试网页核对字段和翻页结果'),
    '自媒体与知识库': ('自媒体与知识管理人员', '文章或订阅源 → 可检索资料', '用 3 篇自有短文核对来源和重复条目'),
    'AI作图与电商视觉': ('电商美工与运营', '商品素材 → 图片或提示词', '用一张无商标商品图核对主体和文字'),
    'AI视频与内容素材': ('视频创作者', '短片或音轨 → 视频素材或字幕', '用 15 秒自有片段核对时长和同步'),
    'Agent/Skill/MCP业务工具': ('自动化工具使用者', '任务说明 → 工具调用结果', '用一个空白目录和一份模拟清单核对读写范围'),
    '本地部署与成本优化': ('本地工具使用者', '样例任务 → 运行或用量记录', '用同一条无敏感信息的任务核对两次资源用量'),
}

# More specific tests take precedence over the broad track recipe.
SPECIFIC_TESTS = {
    '主图': ('电商运营', '商品素材 → 商品主图', '用一张无商标商品图核对主体与文案'),
    'review analysis': ('电商运营', '评论 → 反馈分类', '用 10 条模拟好评与差评核对分类'),
    'competitor monitoring': ('电商运营', '商品页面 → 变化记录', '用两份模拟商品页核对改价和缺货提示'),
    'background removal': ('电商美工', '商品图 → 去背景图片', '用一张自有透明瓶照片检查边缘'),
    'prompt library': ('内容创作者', '任务要求 → 可复用的提示词', '用同一件虚构商品试两条提示词，核对属性'),
    'video transcription': ('视频创作者', '视频 → 文字稿', '用自录的 15 秒片段核对数字和专有名词'),
    'speech to text': ('视频创作者', '语音 → 文字稿', '用自录的 15 秒音频核对数字和专有名词'),
    'table extraction': ('办公人员', '单据 → 表格', '用一张模拟单据核对列名与金额'),
    'ocr': ('办公人员', '扫描图片 → 识别文字', '用一张自制数字清单核对识别结果'),
    'token usage': ('本地工具使用者', '模拟请求 → 用量记录', '用两条不含隐私的短句核对计数变化'),
}


def age(value, today, tz=None):
    # GitHub 的 pushed_at / published_at 是 UTC 时间（带 Z），today 是本机日期：
    # 必须先换算到本机时区再取日期，否则凌晨的推送会被算成“昨天/多一天前”，
    # 近 7/31 天窗口在边界上也会错位。纯日期和无时区时间按原日期算。
    try:
        text = str(value).strip()
        if len(text) <= 10:
            day = date.fromisoformat(text)
        else:
            # 末尾 Z 转 +00:00，兼容 Python 3.10 及以下的 fromisoformat
            moment = datetime.fromisoformat(text[:-1] + '+00:00' if text.endswith(('Z', 'z')) else text)
            day = moment.astimezone(tz).date() if moment.tzinfo else moment.date()
        return (today - day).days
    except (ValueError, TypeError):
        return None


def recent(value, today, days):
    diff = age(value, today)
    return diff is not None and 0 <= diff < days


@lru_cache(maxsize=512)
def pattern(term):
    # English keywords are words, not substrings of unrelated words (e.g. skill vs kill).
    prefix = r'(?<![a-z0-9])' if term[0].isascii() else ''
    suffix = r'(?![a-z0-9])' if term[-1].isascii() else ''
    parts = re.split(r'[-_\s]+', term)
    body = r'[-_\s]+'.join(map(re.escape, parts))
    return max(parts, key=len).lower(), re.compile(prefix + body + suffix, re.I)


def hits(text, words):
    # Avoid scanning every long README with every regular expression.
    lower = text.lower()
    result = []
    for word in words:
        if word:
            needle, regex = pattern(word)
            if needle in lower and regex.search(text):
                result.append(word)
    return result


def classify(main, excerpt, groups):
    # Prefer the project's declared purpose over incidental tool names in its manual.
    for source, text in [('仓库信息', main), ('自述文件', excerpt)]:
        candidates = []
        for name, group in groups.items():
            found = hits(text, group['keywords'])
            if found:
                priority = group['priority']
                candidates.append((name, priority, found))
        if candidates:
            name, priority, found = max(candidates, key=lambda c: (
                c[1] in ('S', 'A'), len(c[2]), -'SABC'.index(c[1])))
            reason = f'{source}提到「{"、".join(found[:3])}」，匹配{name}'
            return name, priority, found, reason
    return '未分类', 'C', [], '没有找到赛道关键词'


def hot(stars, day, week, major=False):
    if stars < 100:
        return False
    if stars < 1000:
        return day >= 30 or (0 < day < stars and day * 100 >= 15 * (stars - day))
    if stars < 5000:
        return day >= 80 or week >= 300
    if stars < 10000:
        return day >= 150 or week >= 600
    if stars < 50000:
        return day >= 300 or week >= 1000
    return day >= 500 or major


def major_release(repo, previous, today):
    def major(tag):
        match = re.match(r'^[vV]?(\d+)(?:\.|$)', tag or '')
        return int(match[1]) if match else None

    tag = repo.get('latest_release_tag')
    old = previous.get('latest_release_tag')
    if not tag:
        return False
    if major(old) is not None and major(tag) is not None and major(tag) > major(old):
        return True
    notes = repo.get('latest_release_notes') or ''
    return recent(repo.get('latest_release_at'), today, 7) and bool(
        re.search(r'major release|breaking changes?|重大更新|重大版本|不兼容变更', notes, re.I))


def peer_signals(mentions, today):
    own, peers, accounts = [], [], set()
    for m in mentions:
        day = str(m.get('article_date'))[:10]
        diff = age(day, today)
        if diff is None or diff < 0:
            continue
        if m.get('is_own_account'):
            own.append(day)
        else:
            peers.append(day)
            if diff < 7:
                accounts.add(m['account'])
    facts = []
    if own:
        facts.append(f'首次写于 {min(own)}')
    if peers:
        facts.append(f'其他来源最早提及于 {min(peers)}')
        facts.append(f'近 7 天有 {len(accounts)} 个来源提及')
    if own and peers:
        gap = (date.fromisoformat(min(own)) - date.fromisoformat(min(peers))).days
        facts.append(f'首次撰写与外部提及相差 {gap:+d} 天')
    reason = '，'.join(facts) or '尚未发现文章记录，具备先发体验空间'
    score = 0 if own else 2 if len(accounts) >= 2 else 3 if peers else 5
    return score, reason, len(accounts), bool(peers and recent(max(peers), today, 14))


def deployment(repo, text, multi):
    if multi:
        return 'E', 0, '检测到多卡 GPU 要求'
    if repo.get('has_win_installer'):
        return 'A', 15, '发现 Windows 安装包或便携版线索'
    easy = hits(text, ['chrome extension', 'browser extension', '浏览器插件', '在线使用', 'try online', 'online demo'])
    if easy:
        return 'A', 15, '找到在线版或浏览器扩展线索「' + easy[0] + '」'
    if repo.get('has_mac_installer') or hits(text, ['desktop app', '桌面端', '桌面应用']):
        return 'B', 12, '发现 macOS 安装包' if repo.get('has_mac_installer') else '发现桌面应用说明'
    if repo.get('has_skill_or_mcp') or hits(text, ['skill.md', 'agent skills', 'mcp server']):
        return 'B', 12, '检测到 Skill 或 MCP，需核对宿主与授权'
    if hits(text, ['Docker', 'Dockerfile', '容器部署']):
        return 'D', 4, '提到 Docker，需核对是否强制使用容器'
    env = hits(text, ['Python', 'Node', 'npm', 'pip', 'JavaScript', 'TypeScript', 'npx'])
    if env:
        return 'C', 8, f'找到 {env[0]} 线索，需核对安装步骤'
    return 'C', 0, '缺少安装依据，暂按脚本处理，未加分'


_GENERIC_HOSTED = {'self-hosted', 'web-hosted', 'locally-hosted', 'local-hosted',
                   'cloud-hosted', 'github-hosted', 'docker-hosted', 'on-prem-hosted'}


def commercial_wrapper_hits(config, text):
    words = config.get('commercial_wrapper_keywords') or []
    found = hits(text, words)
    branded = [m.group(0) for m in re.finditer(r'\b[a-z][a-z0-9]{2,20}-hosted\b', text, re.I)
               if m.group(0).lower() not in _GENERIC_HOSTED]
    if branded and re.search(r'\b(?:credits?|billing|pricing|subscription|account|top[\s-]?up)\b|积分|充值|计费|套餐', text, re.I):
        found.append(branded[0])
    return list(dict.fromkeys(found))


def penalties(config, text, repo, today):
    hard = hits(text, config['hard_blacklist_keywords'])
    soft = hits(text, config['soft_downgrade_keywords'])
    wrapper = commercial_wrapper_hits(config, text)
    if hits(text, ['template', 'templates', 'prompt library', 'prompts', '模板', '提示词']):
        soft = [word for word in soft if word.lower() != 'awesome']
    if re.search(r'(?:requires?|needs?|必须|需要)\s*(?:at least\s*)?(?:[2-9]|\d{2,})\s*(?:x|×|张|块)?\s*(?:gpus?|a100|h100|显卡)', text, re.I):
        hard.append('要求多卡 GPU')
    stale = (age(repo.get('pushed_at'), today) or 0) > 180
    if stale and hits(text, ['无法运行', 'no longer works', 'unusable', 'cannot run']):
        hard.append('超过 180 天未更新且有无法运行的说明')
    if not repo.get('language') and re.search(r'(仅广告|advertisement only|marketing only|广告专用)', text, re.I):
        hard.append('仅有广告且未发现代码语言')
    multi = any(re.search('gpu|多卡', term, re.I) for term in hard)
    if hard:
        return True, 0, '硬拦截，总分归零。' + '、'.join(hard), multi, wrapper
    deduct = 0
    reasons = []
    if wrapper:
        deduct += 35
        reasons.append('疑似伪开源/商业收费套壳（需托管账号或积分扣费），降权 35 分。' + '、'.join(wrapper[:4]))
    if soft:
        deduct += 30
        reasons.append('降权 30 分。' + '、'.join(soft))
    return False, deduct, '；'.join(reasons), multi, wrapper


def score_repo(repo, mentions, config, previous=None, today=None):
    """Return only writable computed columns. Never overwrite a user's decision."""
    today = today or date.today()
    previous = previous or {}
    enabled = config.get('local_library_enabled', False)
    if not enabled:
        mentions = []
    rows = []

    def add(label, score, maximum, reason):
        rows.append(dict(label=label, score=score, max=maximum, reason=reason))

    def number(field):
        value = repo.get(field)
        return '—' if value is None else f'{value:,}'

    desc = ' '.join((repo.get('description') or '').split())
    excerpt = repo.get('readme_excerpt') or ''
    def has_metadata(row):
        return bool(row.get('description') or row.get('readme_excerpt') or row.get('enriched_at')
                    or row.get('stars_total') is not None)

    known = has_metadata(repo)
    name = repo.get('name') or (repo.get('full_name') or '').split('/')[-1]
    main = ' '.join([name if known else '', desc, str(repo.get('topics_json') or '')])
    signals = repo.get('signals') or ''
    text = ' '.join([main, '' if excerpt in signals else excerpt, signals, repo.get('language') or ''])
    category, priority, terms, match = classify(main, excerpt, config['keyword_groups'])
    blocked, deduct, penalty, multi, wrapper = penalties(config, text, repo, today)
    if is_profile(repo):
        blocked, deduct, penalty = True, 0, PROFILE_REASON
    pushed = repo.get('pushed_at')
    active = recent(pushed, today, 31) and not repo.get('archived')
    stars = repo.get('stars_total') or 0
    rank = repo.get('trending_rank')
    major = major_release(repo, previous, today)
    growth = hot(stars, repo.get('stars_1d') or 0, repo.get('stars_7d') or 0, major)
    peer_score, peer_reason, peers, new_peer = peer_signals(mentions, today)

    if not enabled:
        peer_reason = '常规 GitHub 公开项目'
    tracks = []
    if rank or growth:
        tracks.append('A_HOT')
    if priority in ('S', 'A') and active:
        tracks.append('B_NICHE')
    wakeup = repo.get('wakeup_date') or previous.get('wakeup_date')
    changes = []
    if previous.get('enriched_at'):
        for key, label in [('has_win_installer', 'Windows 安装包'), ('has_cn_hint', '中文说明'),
                           ('has_skill_or_mcp', 'Skill 或 MCP')]:
            if repo.get(key) and not previous.get(key):
                changes.append(label)
        if major and repo.get('latest_release_tag') != previous.get('latest_release_tag'):
            changes.append('重大版本')
    if changes:
        wakeup = today.isoformat()
    if recent(wakeup, today, 7) or recent(repo.get('latest_release_at'), today, 7) or (has_metadata(previous) and peers >= 2):
        tracks.append('C_WAKEUP')
    if new_peer:
        tracks.append('PEER_NEW')
    if repo.get('manual'):
        tracks.append('MANUAL')

    add('场景需求匹配', {'S': 25, 'A': 20, 'B': 10, 'C': 0}[priority], 25, match)
    artifacts = hits(text, ['excel', 'csv', 'report', 'dashboard', 'invoice', 'pdf', 'table extraction',
                           'knowledge base', 'prompt library', 'poster', 'background removal',
                           'product photography', 'product video', 'subtitle', 'template', 'templates',
                           '商品图', '主图', '表格', '报表', '报告', '知识库', '模板', '提示词', '字幕'])
    examples = hits(text, ['example', 'examples', 'demo', 'sample', '示例', '演示'])
    proof = '可核对的成果包括「' + '、'.join(artifacts[:3]) + '」' if artifacts else '未找到明确的成品格式'
    add('成果可验证性', (11 if artifacts else 0) + (4 if examples else 0), 15,
        proof + ('，附有示例线索' if examples else '，未检出示例'))
    tier, points, deploy = deployment(repo, text, multi)
    add('上手与部署门槛', points, 15, f'{TIERS[tier]}。{deploy}')

    weights = {
        '电商跨境': 8, 'AI作图与电商视觉': 10, '图像与设计': 10,
        '数据分析与办公自动化': 10, '自媒体与知识库': 10,
        '浏览器自动化与网页采集': 7, 'Agent/Skill/MCP业务工具': 6,
        '智能助手与工具': 6, '搜索与研究': 8, '开发与测试': 8, '写作与排版': 8
    }
    weight = 10 if '主图' in terms else weights.get(category, 0)
    add('热门场景加权', weight, 10, '命中高频刚需场景' if weight else '未匹配高频场景')
    hosts = hits(text, ['Codex', 'WorkBuddy', '飞书', 'Lark', 'Obsidian', 'Skill', 'Skills', 'MCP'])
    if repo.get('has_skill_or_mcp') and not hosts:
        hosts.append('Skill 或 MCP')
    repeat = hits(text, ['workflow', 'batch', 'automation', '批量', '工作流', '自动化'])
    reuse = min(10, 6 * len(hosts) + 4 * bool(repeat))
    add('工作流复用能力', reuse, 10,
        '可核对的组合线索「' + '、'.join(hosts + repeat) + '」' if reuse else '未检出宿主或重复执行线索')

    watched = known and (repo.get('owner') or '').lower() in {v.lower() for v in config.get('watch_owners', [])}
    stars_val = repo.get('stars_total') or 0
    base_heat = 4 if stars_val >= 10000 else (2 if stars_val >= 1000 else 0)
    heat = min(10, max(base_heat, (8 if growth else 0) + (8 if rank else 0)) + (1 if rank and rank <= 5 else 0) + int(watched))
    detail = f'共 {number("stars_total")} 星，日增 {number("stars_1d")}，周增 {number("stars_7d")}，榜位 {number("trending_rank")}'
    add('热度与增长势头', heat, 10, detail + ('，达到分档条件' if growth else '') + ('，关注作者' if watched else ''))
    release = repo.get('latest_release_tag')
    maintenance = f'最近提交 {str(pushed or "—")[:10]}，最新版本 {release or "—"}'
    if repo.get('archived'):
        maintenance += '，仓库已归档'
    if changes:
        maintenance += '，新增' + '、'.join(changes)
    elif recent(wakeup, today, 7):
        maintenance += f'，{wakeup} 发现安装、语言、工具或版本变化'
    add('维护与版本活跃', 0 if repo.get('archived') else 3 * active + 2 * bool(release), 5, maintenance)
    add('关注度与时间差', peer_score if known else 0, 5,
        peer_reason if known or mentions else '待补仓库信息')
    license_id = repo.get('license_spdx')
    licensed = bool(license_id and license_id.upper() not in ('NOASSERTION', 'NONE', 'OTHER'))
    costs = hits(text, ['paid API', 'API key', '付费', '境外支付', 'credit card', '绑卡', 'GPU', '显卡'])
    free = hits(text, ['free to use', 'free of charge', '免费使用', '无需付费'])
    boundary = f'许可证 {license_id}，商用需核对条款' if licensed else '许可证不明确，商用前需核实'
    if wrapper:
        boundary += '。检出疑似商业托管/积分扣费线索「' + '、'.join(wrapper[:3]) + '」'
    elif costs:
        boundary += '。核对费用或硬件要求「' + '、'.join(costs) + '」'
    elif free:
        boundary += '。有免费说明，需核对适用范围'
    else:
        boundary += '。费用与联网要求待核对'
    add('协议与成本清晰度', 3 * licensed + 2 * bool(free and not costs and not wrapper), 5, boundary)
    total = sum(row['score'] for row in rows)
    early_note = ''
    if known and stars_val < 10 and not watched and not mentions and not rank:
        total = max(0, total - 8)
        early_note = '累计不足 10 星（极早期项目，已折减 8 分，建议先核对可运行性）'
    sample = RECIPES.get(category, ('适用人群待核对', '输入与输出待核对', '先核对官方示例，再准备脱敏样本'))
    audience, task, material = next((SPECIFIC_TESTS[t] for t in terms if t in SPECIFIC_TESTS), sample)
    if blocked and penalty == PROFILE_REASON:
        summary = 'GitHub 个人主页 Profile 仓库（非独立开源项目）'
    elif not known:
        summary = '待补 GitHub 资料'
    elif re.search('[一-龥]', desc):
        summary = desc[:140]
    elif category in RECIPES:
        summary = f'{category}方向，命中「{terms[0]}」，建议验证「{task}」'
    else:
        summary = desc[:140] or '用途待核对，请查看原始说明'
    return {
        'tracks_json': json.dumps(tracks), 'primary_category': category, 'category_priority': priority,
        'deploy_tier': tier, 'deploy_reason': deploy,
        'score_total': 0 if blocked else max(0, total - deduct),
        'score_breakdown_json': json.dumps(rows, ensure_ascii=False), 'penalty_reason': penalty,
        'wakeup_date': wakeup, 'is_blocked': int(blocked), 'one_liner_zh': summary,
        'target_audience': audience, 'input_output': '建议验证「' + task + '」' if category in RECIPES else task,
        'caveats': '。'.join(filter(None, [penalty, early_note, boundary])), 'test_material_hint': material,
    }
