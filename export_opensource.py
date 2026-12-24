"""Build an offline, shareable source tree without copying live application data."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

from config import ROOT, DEFAULTS

IMAGES = ('docs/images/overview.png', 'docs/images/weekly.png')
FILES = (
    '.gitignore', 'LICENSE', 'README.md', 'CUSTOMIZE.md', 'SKILL.md', 'config.example.json',
    'cli.py', 'config.py', 'db.py', 'exporter.py', 'github_fetcher.py', 'peer_scanner.py',
    'queries.py', 'radar.py', 'scorer.py', 'server.py', 'export_opensource.py',
    'static/index.html', 'static/styles.css', 'static/tokens.css', 'static/app.js',
    'tests/test_radar.py', 'tests/test_scorer.py', 'tests/test_fetcher.py',
    'setup_scheduled_tasks.ps1', 'start_radar.bat', 'stop_radar.bat', 'start_radar_silent.vbs',
    '立即手动扫一次.bat', *IMAGES,
)


def private_values(root):
    # Compare in memory. Never echo a match or write it to a report.
    if os.getenv('GITHUB_TOKEN','').strip():
        yield os.environ['GITHUB_TOKEN'].strip()
    cfg = root / 'config.json'
    if cfg.is_file():
        settings = json.loads(cfg.read_text('utf-8-sig'))
        for key in ('github_token','wechat_library_db','wechat_library_articles_dir','own_account'):
            if settings.get(key):
                yield settings[key]
        for account in settings.get('peer_accounts',[]):
            if account:
                yield account
    database = root / 'data' / 'github_radar.sqlite3'
    if database.is_file():
        uri = database.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            for note, in conn.execute("SELECT DISTINCT user_note FROM repos WHERE trim(user_note)!=''"):
                yield note


def scan(directory, secrets=()):
    secrets = tuple(secrets)
    count = 0
    seen = set()
    for file in directory.rglob('*'):
        if file.is_symlink() or not file.resolve().is_relative_to(directory.resolve()):
            raise ValueError('发现外部链接')
        if file.is_dir():
            continue
        name = file.relative_to(directory).as_posix()
        if name not in FILES:
            raise ValueError('发现未列入发布清单的文件或数据库')
        seen.add(name)
        data = file.read_bytes()
        if name in IMAGES:
            if not data.startswith(b'\x89PNG\r\n\x1a\n') or not data.endswith(b'IEND\xaeB`\x82'):
                raise ValueError('预览图格式无效')
            continue
        text = data.decode('utf-8-sig')
        normalized = text.replace('\\','/').lower()
        if ('\x00' in text or re.search(r'g(?:hp_|ithub_pat_)', normalized)
                or re.search(r'[a-z]:/+(?:公众号文章总库|公众号协作|users/[^/]+/)', normalized)
                or 'ai应用实战派'+'pro' in normalized
                or re.search(r'''["']user_note["']\s*:\s*["'][^"']+''', text)
                or any(v in text or json.dumps(v, ensure_ascii=False)[1:-1] in text for v in secrets)):
            raise ValueError(f'发现疑似隐私内容，检查 {name}')
        count += 1
    if seen != set(FILES):
        raise ValueError('缺少源码、文档、测试或预览图')
    if json.loads((directory/'config.example.json').read_text('utf-8-sig')) != DEFAULTS:
        raise ValueError('示例设置与通用默认配置不一致')
    return count


def build(out, root=ROOT):
    out = Path(out).resolve()
    root = root.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError('目标目录已有内容，请指定新的导出目录')
    out.parent.mkdir(parents=True,exist_ok=True)
    secrets = tuple(private_values(root))
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)/'source'
        for name in FILES:
            source = root/name
            if source.is_symlink() or not source.resolve().is_relative_to(root):
                raise ValueError('发布源文件不能是外部链接')
            target = stage/name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
        scan(stage,secrets)
        if out.exists() or stage.drive != out.drive:
            # Windows cannot rename a folder over an existing empty directory.
            shutil.copytree(stage,out,dirs_exist_ok=True)
        else:
            stage.rename(out)
    return scan(out,secrets)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='导出干净的开源版本')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        total = build(args.out)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'导出失败，{error}\n')
    print(f'[绿灯] 已检查 {total} 个文本文件和 {len(IMAGES)} 张 PNG 预览图')
    print('[绿灯] 令牌 0 处，私人路径与账号 0 处，数据库 0 个，个人备注 0 处')
    print(f'[绿灯] 通用配置已核对，输出到 {args.out.resolve()}')
