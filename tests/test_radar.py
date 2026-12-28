"""Integration tests. Temporary files never leave the project."""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

import cli
import export_opensource as package
import config
import db
import peer_scanner
import queries
from radar import Radar, upsert, scan_lock
from server import Server,existing

NAME = 'demo/sheet'


def example(name=NAME):
    return dict(full_name=name,display_name=name,description='Excel report automation for Codex. Example. Free to use.',
                pushed_at=db.day(),stars_total=200,has_win_installer=1,latest_release_tag='v1',
                license_spdx='MIT',enriched_at=db.now(),readme_excerpt='Example.\nExcel test.')


class Fake:
    def __init__(self,token):
        self.remaining,self.stopped = 42,False
        self.warnings,self.owners,self.terms,self.enriched = [],[],[],[]

    def trending(self,period):
        return [dict(full_name=NAME,trending_rank=1,stars_total=200,
                     **({'stars_1d':30} if period=='daily' else {'stars_7d':80}))]

    def search(self,keywords):
        self.terms.append(keywords)
        return [dict(full_name='other/helper',stars_total=140)]

    def owner_repos(self,owner):
        self.owners.append(owner)
        return []

    def enrich_repo(self,name):
        self.enriched.append(name)
        return example(name)


class Integration(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ,{'GITHUB_TOKEN':''})
        env.start()
        self.addCleanup(env.stop)
        directory = tempfile.TemporaryDirectory(dir=config.ROOT)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.index = self.root/'index.sqlite3'
        articles = self.root/'全部文章'
        articles.mkdir()
        self.md = articles/'sample.md'
        self.md.write_text('正文 https://github.com/Demo/Sheet.git/issues/1',encoding='utf8')
        with closing(sqlite3.connect(self.index)) as src,src:
            src.executescript("""
                CREATE TABLE articles(id INTEGER PRIMARY KEY,path,account,day,title);
                CREATE TABLE accounts(article,name);
                INSERT INTO accounts VALUES(1,'示例资讯'),(1,'示例作者');
                CREATE TABLE content(article,body);
                INSERT INTO content VALUES(1,'https://github.com/index/incorrect');
            """)
            src.execute("INSERT INTO articles VALUES(1,'全部文章/sample.md','other',?,'测试记录')",(db.day(),))
        self.cfg = config.DEFAULTS | dict(local_library_enabled=True,own_account='示例作者',peer_accounts=['示例资讯'],wechat_library_db=str(self.index),wechat_library_articles_dir=str(articles))
        config.atomic(self.root/'config.json',config.dumps(self.cfg))
        self.fake = Fake('')
        self.r = Radar(self.root,lambda token:self.fake)
        self.out = self.root/'exports'

    def test_links(self):
        links = peer_scanner.extract_repos("""https://github.com/Example/Demo.git
        github.com/eXample/demo/issues/23 https://github.com/foo/
        bar/blob/master/README.md。github.com/xyz/two.git?test=1
        github.com/sponsors/nobody https://github.com/topics/database
        https://github.com/test/Repo.Name/tree/branch
        github.com/XYZ/two#readme
        """)
        self.assertEqual(links,{'example/demo','foo/bar','xyz/two','test/repo.name'})
        for bad in ('https://evil.example/path','../file','x/..','/owner/repo','https://github.com@evil.com/x/r'):
            with self.assertRaises(ValueError):
                peer_scanner.slug(bad)

    def test_markdown_line_wrap_and_shell_commands(self):
        links = peer_scanner.extract_repos(
            'https://github.com/abc/pack-\n> maker/blob/main/readme\n'
            'git clone https://github.com/abc/sample.gitcd\u00a0sample\n'
            'git clone https://github.com/abc/helpercd helperpip install\n'
            'github.com/abc/preserve-cd\n\n'
            'https://github.com/abc/ToolHugging Face：https://example.org')
        self.assertEqual(links,{'abc/pack-maker','abc/sample','abc/helper','abc/preserve-cd','abc/tool'})

    def test_archive_and_comments_are_not_author_mentions(self):
        raw = ('归档 github.com/admin/archive\n## 正文阅读副本\n'
               'github.com/example/\n\n        pack\n精选留言\nhttps://github.com/fan/reply')
        self.assertEqual(peer_scanner.extract_repos(raw),{'example/pack'})

    def test_incremental_index_and_readonly(self):
        before = self.index.stat().st_mtime_ns,self.md.stat().st_mtime_ns
        run = self.r.scan('peers-only')
        self.assertEqual(run['peer_new_count'],1)
        self.assertEqual(self.r.read(peer_scanner.candidates),[])
        row = self.r.read(queries.detail,NAME)
        self.assertEqual(row['status'],'published')
        self.assertEqual(len(row['mentions']),2)
        self.assertEqual(len(row['breakdown']),9)
        self.assertEqual(self.r.read(queries.select)['total'],1)
        self.assertEqual(self.r.scan('peers-only')['repos_updated'],0)
        self.assertEqual(before,(self.index.stat().st_mtime_ns,self.md.stat().st_mtime_ns))
        self.assertFalse(list(self.root.glob('index.sqlite3-*')))
        self.md.write_text('github.com/Demo/New',encoding='utf8')
        os.utime(self.md,ns=(before[1],before[1]+1000000000))
        self.r.scan('peers-only')
        self.assertEqual(self.r.read(peer_scanner.candidates),[])
        self.assertEqual(self.r.read(db.get,'demo/new')['status'],'published')
        self.assertEqual(self.r.read(queries.detail,NAME)['mentions'],[])

    def test_snapshots(self):
        with db.session(self.root,True) as c:
            db.ensure(c,NAME)
            for days,total in ((7,100),(1,200),(0,230),(0,225)):
                row = {'stars_total':total}
                db.snapshot(c,NAME,row,['TEST'],db.date.fromisoformat(db.day(days)))
                if days==1:
                    self.assertIsNone(row['stars_1d'])
            self.assertEqual((row['stars_1d'],row['stars_7d']),(25,125))
            self.assertEqual(len(queries.detail(c,NAME)['snapshots']),3)
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
            self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0],'wal')

    def test_v2_upgrade_retains_notes_relations_and_indexes(self):
        old = self.root/'legacy'
        (old/'data').mkdir(parents=True)
        with closing(sqlite3.connect(old/'data/github_radar.sqlite3')) as c, c:
            c.executescript(db.SCHEMA.replace(str(db.STATUSES), "('new','shortlist','testing','published','watching','ignored')"))
            db.ensure(c,NAME)
            c.execute("UPDATE repos SET user_note='保留'")
            c.execute("INSERT INTO daily_snapshots(repo_full_name,snap_date) VALUES(?,?)",(NAME,db.day()))
            c.execute("INSERT INTO peer_mentions(repo_full_name,is_own_account) VALUES(?,1)",(NAME,))
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE repos SET status='seen'")
        db.init(old)
        db.init(old)
        with db.session(old,True) as c:
            c.execute("UPDATE repos SET status='seen'")
            self.assertEqual(db.get(c,NAME)['user_note'],'保留')
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
            self.assertEqual(c.execute('SELECT count(*) FROM daily_snapshots JOIN peer_mentions USING(repo_full_name)').fetchone()[0],1)
            self.assertIn('rank_idx',[r[1] for r in c.execute('PRAGMA index_list(repos)')])
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE repos SET status='invalid'")

    def test_sync_preserves_decisions_and_allows_wakeup(self):
        states = ('shortlist','testing','watching','ignored','seen','published')
        self.md.write_text(' '.join('github.com/demo/'+s for s in ('sheet',*states)),encoding='utf8')
        with db.session(self.root,True) as c:
            upsert(c,NAME,self.cfg,example())
            for status in states:
                db.ensure(c,'demo/'+status)
                c.execute("UPDATE repos SET status=?,decided_at='old' WHERE name=?",(status,status))
            c.execute("UPDATE repos SET user_note='保留'")
        self.assertEqual(self.r.scan()['status'],'success')
        self.assertNotIn(NAME,self.fake.enriched)
        self.assertNotIn('demo/shortlist',self.fake.enriched)
        self.assertEqual(self.r.sync_published(),0)
        with db.session(self.root,True) as c:
            for status in states:
                row = db.get(c,'demo/'+status)
                self.assertEqual((row['status'],row['user_note'],row['decided_at']),(status,'保留','old'))
            row = db.get(c,NAME)
            self.assertTrue(row['decided_at'])
            self.assertEqual((row['status'],row['user_note']),('published','保留'))
            upsert(c,NAME,self.cfg,example()|{'latest_release_tag':'v2'})
            self.assertIn(NAME,[r['full_name'] for r in queries.select(c,'wakeup')['items']])
            for view in ('top','fresh','weekly','niche'):
                self.assertNotIn(NAME,[r['full_name'] for r in queries.select(c,view)['items']])
        self.r.decide(NAME,'new')
        self.r.configure({'local_library_enabled':False})
        self.assertEqual(self.r.sync_published(),0)
        self.assertEqual(self.r.read(db.get,NAME)['status'],'new')

    def test_fresh_uses_first_seen_not_last_scan(self):
        with db.session(self.root,True) as c:
            for i,day in enumerate((db.day(1),db.day(),db.day())):
                name = f'fresh/tool{i}'
                upsert(c,name,self.cfg,example(name))
                c.execute('UPDATE repos SET first_seen_at=?,score_total=? WHERE full_name=?',
                          (day+f'T0{i}:00:00+08:00',60-i,name))
            result = queries.select(c,'fresh',sort='first_seen')
            self.assertEqual([r['full_name'] for r in result['items']],['fresh/tool2','fresh/tool1'])
            self.assertEqual(queries.overview(c,self.root)['stats']['fresh'],2)
        self.r.decide('fresh/tool2','seen')
        data = json.loads((self.out/'latest_summary.json').read_text('utf8'))
        self.assertEqual(data['stats']['fresh'],1)
        self.assertEqual([r['full_name'] for r in data['fresh_top15']],['fresh/tool1'])
        self.assertEqual(self.r.read(queries.select,'all',status='seen')['total'],1)

    def test_archive_missing_and_manual_error(self):
        config.update(self.root,{'own_account':'其他账号'})
        self.r.scan('peers-only')
        self.assertEqual(self.r.read(peer_scanner.candidates),[NAME])
        def missing(name):
            self.fake.enriched.append(name)
            return {'full_name':name,'_not_found':True} if name==NAME else example(name)
        self.fake.enrich_repo = missing
        result = self.r.scan()
        self.assertEqual((result['status'],result['dead_archived'],result['error_text']),('success',1,''))
        self.assertIn('归档失效仓 1 个',result['summary_text'])
        self.assertEqual(self.fake.warnings,[])
        self.assertTrue(self.r.read(db.get,NAME)['enriched_at'])
        with db.session(self.root,True) as c:
            c.execute('UPDATE repos SET scored_date=NULL,enriched_at=?',(db.day(10),))
        radar = Radar(self.root,lambda token:self.fake)
        self.assertEqual(radar.scan()['dead_archived'],0)
        self.assertEqual(self.fake.enriched.count(NAME),1)
        row = radar.read(db.get,NAME)
        self.assertEqual((row['status'],row['is_blocked'],row['score_total']),('ignored',1,0))
        self.assertTrue(row['enriched_at'])
        self.assertEqual(row['penalty_reason'],'仓库已失效或转为私有（HTTP 404）')
        self.assertIn('可能已删除、更名或转为私有',row['caveats'])
        with self.assertRaisesRegex(ValueError,'GitHub 返回 404，仓库不存在或为私有'):
            radar.add(NAME)
        self.assertEqual(radar.read(db.get,NAME),row)

    def test_queue_skips_recent_and_excluded_before_limit(self):
        self.r.configure({'local_library_enabled':False})
        with db.session(self.root,True) as c:
            for status in ('published','ignored','seen','blocked','recent','older'):
                name = 'demo/'+status
                upsert(c,name,self.cfg,example(name))
                c.execute('UPDATE repos SET status=?,is_blocked=?,enriched_at=? WHERE full_name=?',
                          (status if status in db.STATUSES else 'new',int(status=='blocked'),
                           db.day(6 if status=='recent' else 8),name))
        self.fake.trending = lambda _: [dict(full_name='demo/'+s,stars_total=201)
            for s in ('published','ignored','seen','blocked','recent','older','brandnew')]
        self.fake.search = lambda _: []
        self.assertEqual(self.r.scan(limit_enrich=2)['status'],'success')
        self.assertEqual(self.fake.enriched,['demo/brandnew','demo/older'])
        self.assertEqual(self.r.read(db.get,'demo/recent')['stars_total'],201)
        self.r.add('demo/recent')
        self.assertEqual(self.fake.enriched[-1],'demo/recent')

    def test_summary_counts_unique_inserts_and_remote_refreshes(self):
        first = self.r.scan()
        self.assertEqual((first['new_found'],first['refreshed']),(2,0))
        self.assertEqual(first['summary_text'],'新发现 2 个仓库，同步刷新 0 个已有仓库，重读文章 1 篇，新增提及 1 条')
        with db.session(self.root,True) as c:
            db.ensure(c,'old/offline')
        second = self.r.scan()
        self.assertEqual((second['new_found'],second['refreshed']),(0,2))
        self.assertEqual(second['summary_text'],'新发现 0 个仓库，同步刷新 2 个已有仓库，重读文章 0 篇，新增提及 0 条')
        self.assertEqual(self.r.read(queries.overview,self.root)['last_scan']['summary_text'],second['summary_text'])
        data = json.loads((self.out/'latest_summary.json').read_text('utf8'))
        self.assertEqual(data['last_scan'],second)

    def test_new_missing_repo_stays_archived_without_history(self):
        self.r.configure({'local_library_enabled':False})
        self.fake.search = lambda _: []
        def missing(name):
            self.fake.enriched.append(name)
            return {'full_name':name,'_not_found':True}
        self.fake.enrich_repo = missing
        first = self.r.scan()
        self.assertEqual((first['new_found'],first['refreshed'],first['dead_archived']),(1,0,1))
        self.assertEqual(self.r.read(queries.select,'ignored')['total'],1)
        self.assertEqual(self.r.read(queries.select,'fresh')['total'],0)
        with db.session(self.root,True) as c:
            c.execute('UPDATE repos SET scored_date=?, enriched_at=?',(db.day(8),db.day(8)))
        second = self.r.scan()
        self.assertEqual(second['summary_text'],'新发现 0 个仓库，同步刷新 0 个已有仓库')
        self.assertEqual(self.fake.enriched,[NAME])
        self.assertEqual(self.r.read(db.get,NAME)['is_blocked'],1)

    def test_batch_keeps_manual_decisions_and_notes(self):
        names = []
        states = ('new','shortlist','testing','watching','ignored','published','seen')
        with db.session(self.root,True) as c:
            for state in states:
                name = 'demo/'+state
                names.append(name)
                db.ensure(c,name)
                c.execute("UPDATE repos SET status=?,user_note='原备注',decided_at='old' WHERE full_name=?",(state,name))
        self.assertEqual(self.r.decide_batch(names,'seen')['updated'],1)
        self.assertEqual(self.r.decide_batch(names,'seen')['updated'],0)
        for name,state in zip(names,states):
            row = self.r.read(db.get,name)
            self.assertEqual(row['status'],'seen' if state=='new' else state)
            self.assertEqual(row['user_note'],'原备注')
            self.assertEqual(row['decided_at']=='old',state!='new')

    def test_modes(self):
        for mode,token,count in [('quick','',4),('full','',4),('full','mock',8)]:
            self.fake = Fake(token)
            with patch.dict(os.environ,{'GITHUB_TOKEN':token}):
                run = self.r.scan(mode)
            self.assertNotEqual(run['status'],'failed',run)
            self.assertEqual(len(self.fake.terms),count)
            self.assertEqual(len(self.fake.owners),len(self.cfg["watch_owners"]) if token else 0)
            if mode=='quick':
                self.assertEqual(self.fake.enriched,['other/helper'])
            elif not token:
                self.assertIn('降级',run['error_text'])
                self.assertEqual(self.fake.enriched,[])
        row = self.r.read(queries.detail,NAME)
        self.assertEqual((row['stars_1d'],row['stars_7d']),(30,80))
        self.assertEqual(len(row['snapshots']),1)
        self.assertEqual(self.r.read(peer_scanner.candidates),[])
        with scan_lock(self.root), self.assertRaises(ValueError):
            self.r.scan()

    def test_missing_library_and_rate_warning_are_partial(self):
        config.atomic(self.root/'config.json',config.dumps(self.cfg | {'wechat_library_db':str(self.root/'missing.sqlite')}))
        self.fake.warnings.append('接口受限')
        result = self.r.scan()
        self.assertEqual(result['status'],'partial')
        self.assertIn('文章库读取失败',result['error_text'])
        self.assertIn('接口受限',result['error_text'])
        self.assertFalse((self.root/'missing.sqlite').exists())
        self.assertTrue(self.r.read(queries.detail,NAME)['snapshots'])

    def test_remove_account_then_restore(self):
        self.r.scan('peers-only')
        config.update(self.root,{'peer_accounts':[]})
        self.r.scan('peers-only')
        self.assertEqual(self.r.read(peer_scanner.candidates),[])
        self.assertEqual(len(self.r.read(queries.detail,NAME)['mentions']),1)
        config.update(self.root,{'peer_accounts':['示例资讯']})
        self.r.scan('peers-only')
        self.assertEqual(len(self.r.read(queries.detail,NAME)['mentions']),2)
        self.assertEqual(self.r.read(peer_scanner.candidates),[])

    def test_config_defaults_and_secret_precedence(self):
        other = self.root/'new'
        self.assertEqual(config.load(other),config.DEFAULTS)
        config.update(other,{'github_token':'dummy-file'})
        with patch.dict(os.environ,{'GITHUB_TOKEN':'dummy-env'}):
            self.assertEqual(config.token(config.load(other)),'dummy-env')
            self.assertNotIn('dummy-',str(config.public(config.load(other))))
            config.update(other,{'github_token':'已配置','port':8877})
        self.assertEqual(config.token(config.load(other)),'dummy-file')

    def test_decisions_and_exports(self):
        self.r.scan()
        self.r.decide(NAME,'testing','核对合计\n不要用生产数据')
        self.r.add('https://github.com/Demo/Sheet')
        summary = json.loads((self.out/'latest_summary.json').read_text(encoding='utf8'))
        for key in ('today_top15','niche_top10','peer_top10','shortlist','weekly_top5'):
            self.assertEqual(summary[key][0]['full_name'],NAME)
        queue = json.loads((self.out/'shortlist.json').read_text(encoding='utf8'))
        self.assertEqual(queue[0]['status'],'testing')
        self.assertIn('手动收录',queue[0]['tracks'])
        self.assertIn('核对合计',queue[0]['user_note'])
        self.assertIn(str(self.md),(self.out/'shortlist.md').read_text(encoding='utf8'))
        for file in [self.out/'weekly_top5.md',self.out/'daily'/f'{db.day()}_开源监测日报.md']:
            paragraphs = file.read_text(encoding='utf8').split('\n\n')
            cards = [p for p in paragraphs if p.startswith('- [')]
            self.assertTrue(cards)
            self.assertTrue(all(len(card.splitlines())==6 for card in cards))
        self.r.block('Demo')
        self.assertEqual(self.r.read(queries.select,'shortlist')['items'],[])
        self.r.block('demo',undo=True)
        self.assertEqual(self.r.read(queries.select,'shortlist')['total'],1)
        self.r.decide(NAME,'published')
        with db.session(self.root,True) as c:
            upsert(c,NAME,self.cfg,example()|{'latest_release_tag':'v2'})
        self.assertEqual(self.r.read(queries.select,'wakeup')['total'],1)

    def test_cli(self):
        self.r.scan()
        for args in (['top','--track','B_NICHE','--min-score','75'],['weekly'],['fresh','--limit','1'],
                     ['detail',NAME],['search','测试记录']):
            buf = io.StringIO()
            with redirect_stdout(buf):
                cli.main(args+['--json'],root=self.root)
            result = json.loads(buf.getvalue())
            if args[0] in ('detail','search'):
                self.assertIn(NAME,str(result))
            else:
                self.assertEqual([r['full_name'] for r in result],['other/helper'])
        with redirect_stdout(io.StringIO()):
            cli.main(['decide','other/helper','seen'],root=self.root)
            cli.main(['decide',NAME,'new'],root=self.root)
            cli.main(['sync-published'],root=self.root)
        self.assertEqual(self.r.read(db.get,NAME)['status'],'published')
        self.assertEqual(self.r.read(db.get,'other/helper')['status'],'seen')

    def test_invalid_data_and_blacklist(self):
        self.fake.search=lambda words:[example('unsafe/tool')|{'description':'绕过风控 Excel'},
                                       example('empty/tool')|{'description':'Awesome terminal theme Excel'}]
        run = self.r.scan(limit_enrich=0)
        self.assertEqual(run['status'],'success',run)
        row = self.r.read(queries.detail,'unsafe/tool')
        self.assertEqual(row['score_total'],0)
        self.assertEqual(sum(x['max'] for x in row['breakdown']),100)
        self.assertTrue(row['is_blocked'])
        self.assertIn('降权',self.r.read(queries.detail,'empty/tool')['penalty_reason'])
        self.assertNotIn('unsafe/tool',(self.out/'latest_summary.json').read_text(encoding='utf8'))

    def test_api(self):
        # This scenario exercises two active projects, with a peer mention only.
        config.update(self.root,{'own_account':'其他账号'})
        with Server(self.r,0) as server:
            t = threading.Thread(target=server.serve_forever,args=(.03,),daemon=True)
            t.start()
            self.addCleanup(t.join,2)
            opener = build_opener(ProxyHandler({}))
            def call(path,data=None,extra=None):
                url = f'http://127.0.0.1:{server.server_port}/'+path
                req = Request(url,None if data is None else config.dumps(data).encode(),
                              {'Content-Type':'application/json',**(extra or {})})
                with opener.open(req,timeout=4) as res:
                    raw = res.read().decode()
                    return json.loads(raw) if 'json' in res.headers['Content-Type'] else raw
            try:
                self.assertIn('开源仓库监测雷达',call(''))
                self.assertIn('scan/status',call('static/app.js'))
                for path in ('config.json','data/github_radar.sqlite3','static/../config.json'):
                    with self.assertRaises(HTTPError):
                        call(path)
                with self.assertRaises(HTTPError):
                    call('api/config',{'port':3333},{'Origin':'https://example.org'})
                self.assertNotIn('private_example',str(call('api/config',{'github_token':'private_example'})))
                call('api/config',{'github_token':'','port':8888})
                self.assertEqual(config.load(self.root)['github_token'],'private_example')
                self.assertEqual(call('api/config')['github_token'],'已配置')
                self.assertTrue(call('api/scan',{'mode':'quick'})['running'])
                for _ in range(100):
                    if not call('api/scan/status')['running']:
                        break
                    time.sleep(.02)
                self.assertEqual(call('api/overview')['last_scan']['status'],'success')
                self.assertEqual(call('api/add',{'url':NAME})['full_name'],NAME)
                page = call('api/repos?view=niche&q=Excel&sort=recent&deploy_tier=A&limit=1')
                self.assertEqual(page['total'],2)
                self.assertEqual(len(page['items']),1)
                self.assertEqual(len(call('api/repo?name=demo%2Fsheet')['breakdown']),9)
                call('api/decide',dict(name=NAME,status='shortlist',note='用模拟表'))
                call('api/decide',dict(name=NAME,status='testing'))
                self.assertEqual(call('api/repos?view=shortlist')['items'][0]['user_note'],'用模拟表')
                markdown = call('api/export/weekly')
                self.assertIn(NAME,markdown)
                week = call('api/export/weekly?format=json')
                self.assertIn(week['logic'],markdown)
                self.assertEqual(week['items'][0]['full_name'],NAME)
                self.assertEqual(len(week['items'][0]['reasons']),2)
                call('api/decide',dict(name=NAME,status='published'))
                self.assertNotIn(NAME,call('api/export/weekly'))
                self.assertEqual(call('api/repos?view=all&status=published')['total'],1)
                self.assertEqual(call('api/repos?view=top')['total'],1)
                call('api/block-owner',{'owner':'Demo'})
                self.assertEqual(call('api/repos?view=ignored')['total'],1)
                call('api/unblock-owner',{'owner':'Demo'})
                self.assertEqual(call('api/repos?view=ignored')['total'],0)
                call('api/add',{'url':'demo/new'})
                self.assertEqual(call('api/overview')['stats']['fresh'],2)
                names = [NAME,'other/helper','demo/new','DEMO/NEW']
                with self.assertRaises(HTTPError):
                    call('api/decide-batch',dict(names=names,status='ignored'))
                batch = call('api/decide-batch',dict(names=names,status='seen'))
                self.assertEqual(batch['updated'],2)
                self.assertEqual(call('api/repos?view=all&status=published')['total'],1)
                self.assertEqual(call('api/repos?view=all&status=seen')['total'],2)
                for view in ('top','fresh','niche','weekly'):
                    self.assertEqual(call('api/repos?view='+view)['total'],0)
                self.assertEqual(call('api/overview')['stats']['fresh'],0)
                summary=json.loads((self.out/'latest_summary.json').read_text('utf8'))
                self.assertEqual(summary['fresh_top15'],[])
                self.assertEqual(summary['stats']['fresh'],0)
                self.assertTrue(existing(server.server_port,True))
            finally:
                server.shutdown()

    def test_legacy_and_presets(self):
        legacy = self.cfg | dict(keyword_groups=config.template('ecommerce')['keyword_groups'],
                                 watch_owners=['Example'], github_token='unit-example-only')
        for k in ('local_library_enabled','preset'):
            legacy.pop(k)
        raw = config.dumps(legacy)
        config.atomic(self.root/'config.json',raw)
        actual = config.load(self.root)
        self.assertTrue(actual['local_library_enabled'])
        self.assertEqual(actual['preset'],'ecommerce')
        self.assertEqual((self.root/'config.json').read_text('utf8'),raw)
        self.assertTrue(all(actual[k]==v for k,v in legacy.items()))
        self.assertEqual(set(config.PRESETS),{'developer','creator','ecommerce','ai_general'})
        for key,item in config.PRESETS.items():
            self.r.configure(dict(preset=key, github_token=''))
            cfg=config.load(self.root)
            self.assertEqual(cfg['github_token'],legacy['github_token'])
            for k in ('keyword_groups','watch_owners'):
                self.assertEqual(cfg[k],item[k])
        custom={'测试组':dict(priority='S',keywords=['example','示例'])}
        self.r.configure(dict(preset='creator',keyword_groups=custom))
        self.assertEqual(config.load(self.root)['keyword_groups'],custom)
        for invalid in (dict(preset='invalid'),dict(local_library_enabled='false'),
                        dict(keyword_groups={'x':{'priority':'X','keywords':[]}})):
            with self.assertRaises(ValueError):
                config.update(self.root,invalid)

    def test_toggle_and_source(self):
        self.r.scan()
        self.assertIn('已写 · ',self.r.read(queries.detail,NAME)['source_summary'])
        self.r.configure(dict(local_library_enabled=False))
        with patch('peer_scanner.scan_peers',side_effect=AssertionError), patch('peer_scanner.candidates',side_effect=AssertionError):
            self.assertEqual(self.r.scan()['status'],'success')
        with self.assertRaises(ValueError):
            self.r.scan('peers-only')
        self.assertNotIn('peer',self.r.read(queries.overview,self.root)['stats'])
        row=self.r.read(queries.detail,NAME)
        self.assertEqual(row['mentions'],[])
        self.assertEqual(row['source_summary'],'GitHub 热榜 · 今天上榜')
        self.assertEqual(self.r.read(queries.select,q='测试记录')['total'],0)
        self.assertNotIn('资讯提及',row['tracks'])
        self.assertNotIn(str(self.md),(self.out/'latest_summary.json').read_text('utf8'))
        self.r.configure(dict(local_library_enabled=True))
        self.assertEqual(len(self.r.read(queries.detail,NAME)['mentions']),2)

    def test_filter_profiles_old_and_new(self):
        with db.session(self.root,True) as c:
            db.ensure(c,'Demo/DEMO')
            self.assertEqual(db.get(c,'demo/demo')['is_blocked'],1)
            c.execute("UPDATE repos SET score_total=95,is_blocked=0,user_note='保留',status='shortlist'")
        self.r=Radar(self.root,lambda token:self.fake)
        row=self.r.read(queries.detail,'demo/demo')
        self.assertEqual((row['score_total'],row['user_note'],row['status']),(0,'保留','shortlist'))
        self.fake.search=lambda _: [example('alias/alias')]
        self.r.scan()
        self.assertNotIn('alias/alias',self.fake.enriched)
        for view in ('top','weekly','shortlist','niche','ranked'):
            self.assertFalse(any(r['is_blocked'] for r in self.r.read(queries.select,view)['items']))
        self.assertEqual(self.r.read(queries.select,'ignored')['total'],2)

    def test_weekly_evidence_not_observation(self):
        with db.session(self.root,True) as c:
            for i in range(8):
                name='example/tool'+str(i)
                upsert(c,name,self.cfg,example(name)|dict(pushed_at=db.day(6 if i<6 else 7)),['SEARCH'])
                c.execute('UPDATE repos SET score_total=? WHERE full_name=?',(50+i,name))
            c.execute("UPDATE repos SET latest_release_at=? WHERE name='tool6'",(db.day(),))
        self.assertEqual([r['score_total'] for r in self.r.read(queries.weekly)['items']],[56,55,54,53,52])
        self.r.decide('example/tool6','published')
        self.r.decide('example/tool5','ignored')
        self.assertEqual([r['score_total'] for r in self.r.read(queries.weekly)['items']],[54,53,52,51,50])

    def test_public_vocabulary(self):
        forbidden=['同行未检出','本号未检出','B 轨','A 热榜','C 唤醒','本号历史爆款基因','本号历史高阅读题材']
        for enabled in (False,True):
            self.r.configure(dict(local_library_enabled=enabled))
            self.r.scan()
            self.r.decide(NAME,'shortlist')
            buf=io.StringIO()
            with redirect_stdout(buf):
                cli.main(['detail',NAME,'--json'],root=self.root)
            content=buf.getvalue()+''.join(f.read_text('utf8') for f in self.out.rglob('*') if f.is_file())
            content+=''.join(f.read_text('utf8') for f in (config.ROOT/'static').glob('*') if f.is_file())
            for word in forbidden:
                self.assertNotIn(word,content)

    def test_clean_distribution_and_rejections(self):
        clean=self.root/'release'
        with patch.object(package,'private_values',return_value=()):
            self.assertEqual(package.build(clean),len(package.FILES)-2)
        self.assertFalse((clean/'config.json').exists())
        self.assertFalse(list(clean.rglob('*.sqlite3*')))
        self.assertEqual(json.loads((clean/'config.example.json').read_text('utf8')),config.DEFAULTS)
        with self.assertRaises(ValueError):
            package.build(clean)
        doc=clean/'README.md'
        original=doc.read_text('utf8')
        for leak in ('gh'+'p_fake','github'+'_pat_fake','D:/'+'公众号文章总库','AI应用实战派'+'pro',
                     'private-'+'test-note',json.dumps(dict(user_note='test leak'))):
            doc.write_text(original+leak,encoding='utf8')
            with self.assertRaises(ValueError):
                package.scan(clean,['private-'+'test-note'])
        doc.write_text(original,encoding='utf8')
        (clean/'test.sqlite3-wal').touch()
        with self.assertRaises(ValueError):
            package.scan(clean)
