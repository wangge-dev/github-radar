"""Local settings. Never serialize an effective token to an API response."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import tempfile
import threading

ROOT = Path(__file__).resolve().parent
OWNER = r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?'
_lock = threading.RLock()


def group(priority, terms):
    return dict(priority=priority, keywords=terms.split('|'))


def preset(name, description, owners, groups):
    return dict(name=name, description=description, watch_owners=owners.split(),
                keyword_groups=groups)


OFFICE = group('S', 'excel|csv|pdf|ocr|invoice|table extraction|dashboard|data analysis')
BROWSER = group('A', 'browser automation|browser agent|browser skill|playwright|web extraction')
KNOWLEDGE = group('S', 'wechat|rss|obsidian|knowledge base|xiaohongshu|douyin|video transcription')
VISUAL = group('S', 'product photography|prompt library|poster|background removal|comfyui')
VIDEO = group('B', 'remotion|video workflow|subtitle|speech to text|product video')
AGENT = group('S', 'agent skills|codex skills|claude skills|mcp server|computer use|ai agent')
LOCAL = group('B', 'local-first|windows|portable|token usage|cost monitoring|local llm')

PRESETS = {
    'ai_general': preset('全能 AI 与效率工具', '从文档、知识管理和自动化工具里挑出能节省时间的项目。',
        'openai anthropics microsoft browser-use langgenius ollama', {
            '数据分析与办公自动化': OFFICE, '自媒体与知识库': KNOWLEDGE,
            '智能助手与工具': AGENT, '图像与设计': VISUAL,
            '浏览器自动化与网页采集': BROWSER, '本地部署与成本优化': LOCAL,
            'AI视频与内容素材': VIDEO, '搜索与研究': group('A', 'deep research|web search|rag|research assistant')
        }),
    'ecommerce': preset('电商与跨境运营', '跟踪商品分析、图片处理、订单报表和自动化采集工具。',
        'Shopify medusajs saleor WooCommerce larksuite microsoft', {
            '电商跨境': group('S', 'ecommerce|amazon|shopify|sku|competitor monitoring|review analysis|电商|选品|主图'),
            '数据分析与办公自动化': OFFICE, '浏览器自动化与网页采集': BROWSER,
            '自媒体与知识库': KNOWLEDGE, 'AI作图与电商视觉': VISUAL,
            'AI视频与内容素材': VIDEO, '智能助手与工具': AGENT | {'priority':'A'},
            '本地部署与成本优化': LOCAL | {'priority':'B'}
        }),
    'creator': preset('自媒体与知识库', '查找资料整理、订阅、配图和音视频处理工具。',
        'obsidianmd logseq RSSNext remotion-dev comfyanonymous', {
            '自媒体与知识库': KNOWLEDGE, '图像与设计': VISUAL,
            'AI视频与内容素材': VIDEO | {'priority':'S'},
            '写作与排版': group('S', 'markdown editor|writing assistant|typesetting|排版|笔记'),
            '搜索与研究': group('A', 'semantic search|deep research|rag|citation'),
            '浏览器自动化与网页采集': BROWSER
        }),
    'developer': preset('开发者与 Agent 生态', '关注开发助手、工具协议、自动化测试与本地推理。',
        'anthropics openai modelcontextprotocol langchain-ai huggingface ollama', {
            '智能助手与工具': AGENT, '开发与测试': group('S','coding agent|code review|developer tools|unit test|debugger|cli'),
            '本地部署与成本优化': LOCAL | {'priority':'S'},
            '浏览器自动化与网页采集': BROWSER, '搜索与研究': group('A','vector database|embeddings|rag|retrieval')
        })
}


def template(key):
    if not isinstance(key, str) or key not in PRESETS:
        raise ValueError('请选择有效的场景预设')
    return deepcopy({k: PRESETS[key][k] for k in ('keyword_groups', 'watch_owners')})


DEFAULTS = dict(
    port=8788, github_token='', preset='ai_general', local_library_enabled=False,
    wechat_library_db='', wechat_library_articles_dir='', own_account='', peer_accounts=[],
    **template('ai_general'),
    hard_blacklist_keywords='绕过风控|破解|翻墙|账号凭据窃取|灰产|外挂|credential stealer|credential theft|password stealer|bypass risk control|空壳广告库|仅广告无代码|requires multi-gpu|必须多卡|需要多卡 GPU'.split('|'),
    soft_downgrade_keywords='论文复现|paper reproduction|内核|linux kernel|编译器|compiler|安全运维|security operations|terminal theme|终端美化|娱乐游戏|video game|awesome|chat ui|chatgpt clone'.split('|'),
    commercial_wrapper_keywords='max-credits|fee-authorization|buy credits|credit balance|paid credits|free credits|top-up packs|top up credits|hosted parsing|hosted video models|accounts, credits|accounts, billing|pay-per-event|paid plan|subscription plan|积分扣费|点数扣费|购买积分|按次扣费|开通会员|购买套餐'.split('|')
)


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.close()
            os.replace(tmp, path)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + '\n'


def load(root=ROOT):
    with _lock:
        path = root / 'config.json'
        if not path.exists():
            atomic(path, dumps(DEFAULTS))
        saved = json.loads(path.read_text(encoding='utf-8-sig'))
        key = saved.get('preset', 'ecommerce' if '电商跨境' in saved.get('keyword_groups', {}) else 'ai_general')
        cfg = deepcopy(DEFAULTS) | {'preset':key} | template(key) | saved
        if 'local_library_enabled' not in saved:
            cfg['local_library_enabled'] = bool(cfg['wechat_library_articles_dir'] and
                Path(cfg['wechat_library_db']).is_file() and Path(cfg['wechat_library_articles_dir']).is_dir())
        if type(cfg['local_library_enabled']) is not bool:
            raise ValueError('请将文章库开关设为 true 或 false')
        return cfg


def token(cfg):
    return os.getenv('GITHUB_TOKEN', '').strip() or cfg['github_token'].strip()


def public(cfg):
    return cfg | {'github_token': '已配置' if token(cfg) else ''}


def validate_groups(groups):
    if not isinstance(groups, dict) or not groups:
        raise ValueError('请至少保留一组关键词')
    cleaned = {}
    for name, item in groups.items():
        if not isinstance(name, str) or not name.strip() or name.strip() in cleaned or not isinstance(item, dict):
            raise ValueError('赛道名不能为空或重复')
        terms = item.get('keywords')
        if item.get('priority') not in ('S','A','B','C') or not isinstance(terms, list) or not terms:
            raise ValueError('每组需要优先级和关键词')
        if not all(isinstance(t,str) and t.strip() for t in terms):
            raise ValueError('关键词不能为空')
        cleaned[name.strip()] = dict(priority=item['priority'],keywords=list(dict.fromkeys(t.strip() for t in terms)))
    return cleaned


def update(root, changes):
    with _lock:
        cfg = load(root)
        if 'preset' in changes:
            cfg.update(template(changes['preset']))
        for key, value in changes.items():
            if key == 'github_token':
                if not isinstance(value, str):
                    raise ValueError('令牌格式错误')
                value = value.strip()
                if not value or value == '已配置':
                    continue
                if not re.fullmatch(r'[\x21-\x7e]+', value):
                    raise ValueError('令牌不能含空格或非英文字符')
            elif key == 'port':
                if type(value) is not int or not 1 <= value <= 65535:
                    raise ValueError('端口应为 1 到 65535')
            elif key in ('watch_owners','peer_accounts'):
                if not isinstance(value, list) or not all(isinstance(v,str) and v.strip() for v in value):
                    raise ValueError('请填写名称列表')
                value = list(dict.fromkeys(v.strip() for v in value))
                if key == 'watch_owners' and not all(re.fullmatch(OWNER,v) for v in value):
                    raise ValueError('作者名格式错误')
            elif key in ('own_account', 'wechat_library_db', 'wechat_library_articles_dir'):
                if not isinstance(value, str):
                    raise ValueError('请填写有效的账号或路径')
                value = value.strip()
            elif key == 'local_library_enabled':
                if type(value) is not bool:
                    raise ValueError('文章库开关无效')
            elif key == 'keyword_groups':
                value = validate_groups(value)
            elif key != 'preset':
                raise ValueError('不支持的设置项')
            cfg[key] = value
        if cfg['local_library_enabled'] and not (cfg['wechat_library_db'] and
                cfg['wechat_library_articles_dir'] and (cfg['own_account'] or cfg['peer_accounts'])):
            raise ValueError('请填写索引文件、文章目录和至少一个账号')
        atomic(root / 'config.json', dumps(cfg))
        return public(cfg)
