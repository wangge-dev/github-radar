import json
import os
import sqlite3
import time
import unittest
from datetime import date, timedelta, timezone

from config import DEFAULTS
from scorer import age, recent, score_repo


TODAY = date(2026, 12, 24)


def day(ago):
    return (TODAY - timedelta(days=ago)).isoformat()


def assess(mentions=(), old=None, **fields):
    result = score_repo(fields, mentions, DEFAULTS | {"local_library_enabled":True}, old, TODAY)
    result['scores'] = json.loads(result['score_breakdown_json'])
    result['tracks'] = json.loads(result['tracks_json'])
    return result


class ScoringRules(unittest.TestCase):
    def test_all_nine_and_full_score(self):
        repo = dict(description='Excel automation for Codex. Example. Free to use.',
                    stars_total=200, stars_1d=30, owner='OpenAI', trending_rank=2,
                    pushed_at=day(2), has_win_installer=1, latest_release_tag='v1',
                    license_spdx='MIT', manual=1)
        result = assess(**repo)
        self.assertEqual(result['score_total'], 100)
        self.assertEqual([s['max'] for s in result['scores']], [25, 15, 15, 10, 10, 10, 5, 5, 5])
        for row in result['scores']:
            self.assertEqual(set(row), {'score', 'max', 'label', 'reason'})
            self.assertTrue(row['reason'])
            self.assertEqual(row['score'], row['max'])
        self.assertEqual(result['tracks'], ['A_HOT', 'B_NICHE', 'MANUAL'])
        self.assertIn('验证', result['one_liner_zh'])
        self.assertNotIn('description', result)

    def test_heat_thresholds(self):
        for stars, daily, weekly in [(999, 30, None), (1000, 80, 300), (4999, 80, 300),
                                     (5000, 150, 600), (10000, 300, 1000), (50000, 500, None)]:
            with self.subTest(stars=stars):
                self.assertIn('A_HOT', assess(stars_total=stars, stars_1d=daily)['tracks'])
                self.assertNotIn('A_HOT', assess(stars_total=stars, stars_1d=daily-1)['tracks'])
                if weekly:
                    self.assertIn('A_HOT', assess(stars_total=stars, stars_7d=weekly)['tracks'])
                    self.assertNotIn('A_HOT', assess(stars_total=stars, stars_7d=weekly-1)['tracks'])
        self.assertIn('A_HOT', assess(stars_total=115, stars_1d=15)['tracks'])
        self.assertNotIn('A_HOT', assess(stars_total=115, stars_1d=14)['tracks'])
        self.assertNotIn('A_HOT', assess(stars_total=99, stars_1d=50)['tracks'])
        self.assertIn('A_HOT', assess(trending_rank=15)['tracks'])

    def test_niche_and_priority(self):
        for group, data in DEFAULTS['keyword_groups'].items():
            with self.subTest(group=group):
                text = data['keywords'][0].upper().replace(' ', '-')
                scored = assess(description=text, stars_total=30, pushed_at=day(30))
                self.assertEqual(scored['primary_category'], group)
                self.assertEqual('B_NICHE' in scored['tracks'], data['priority'] in ('S', 'A'))
                self.assertNotIn('B_NICHE', assess(description=text, pushed_at=day(31))['tracks'])
        self.assertNotIn('B_NICHE', assess(description='excellent', pushed_at=day(0))['tracks'])
        self.assertNotIn('B_NICHE', assess(description='excel', pushed_at=day(0), archived=1)['tracks'])

    def test_blacklist_evidence_and_exceptions(self):
        base = dict(description='Excel report automation for Codex', has_win_installer=1)
        normal = assess(**base)
        for text in ['翻墙', 'credential theft', '空壳广告库', 'requires 8xA100', '必须多卡 GPU']:
            with self.subTest(text=text):
                score = assess(**base, readme_excerpt=text)
                self.assertEqual(score['score_total'], 0)
                self.assertTrue(score['is_blocked'])
                self.assertIn('硬拦截', score['penalty_reason'])
        stale = assess(**base, pushed_at=day(181))
        self.assertFalse(stale['is_blocked'])
        self.assertTrue(assess(**base, pushed_at=day(181), readme_excerpt='无法运行')['is_blocked'])
        self.assertFalse(assess(**base, pushed_at=day(180), readme_excerpt='无法运行')['is_blocked'])
        self.assertFalse(assess(**base, readme_excerpt='Optional multi-GPU support')['is_blocked'])
        soft = assess(**base, readme_excerpt='Awesome terminal theme')
        self.assertFalse(soft['is_blocked'])
        self.assertEqual(soft['score_total'], normal['score_total'] - 30)
        self.assertIn('terminal theme', soft['penalty_reason'])
        self.assertFalse(assess(description='awesome prompt library')['penalty_reason'])

    def test_wakeup_requires_history_and_expires(self):
        old = dict(enriched_at=day(1), latest_release_tag='v1.2')
        for key in ['has_win_installer', 'has_cn_hint', 'has_skill_or_mcp']:
            with self.subTest(key=key):
                change = {key: 1}
                self.assertNotIn('C_WAKEUP', assess(**change, old={'enriched_at': None})['tracks'])
                self.assertIn('C_WAKEUP', assess(**change, old=old)['tracks'])
                self.assertNotIn('C_WAKEUP', assess(**change, old=old | change)['tracks'])
        self.assertIn('C_WAKEUP', assess(wakeup_date=day(6))['tracks'])
        self.assertNotIn('C_WAKEUP', assess(wakeup_date=day(7))['tracks'])
        self.assertEqual(assess(old=old, latest_release_tag='v2.0', stars_total=50000)['tracks'],
                         ['A_HOT', 'C_WAKEUP'])
        self.assertNotIn('C_WAKEUP', assess(old=old, latest_release_tag='v1.3')['tracks'])

    def test_peer_dates_and_distinct_accounts(self):
        old = dict(stars_total=100)
        first = dict(article_date=day(6), account='甲')
        second = dict(article_date=day(0), account='乙')
        own = dict(article_date=day(2), account='丙', is_own_account=1)
        result = assess([second, own, first], old=old, stars_total=100)
        self.assertEqual(result['tracks'], ['C_WAKEUP', 'PEER_NEW'])
        self.assertIn('+4 天', result['scores'][7]['reason'])
        self.assertNotIn('C_WAKEUP', assess([first, first], old=old)['tracks'])
        self.assertNotIn('C_WAKEUP', assess([first, own], old=old)['tracks'])
        self.assertNotIn('C_WAKEUP', assess([first, second], old={'name': 'test'})['tracks'])
        self.assertNotIn('PEER_NEW', assess([first | {'article_date': day(14)}, own])['tracks'])
        self.assertEqual(assess([first], name='excel')['score_total'], 0)

    def test_deploy_and_cost(self):
        for tier, fields in [('A', dict(has_win_installer=True)), ('B', dict(has_mac_installer=True)),
                             ('B', dict(has_skill_or_mcp=True)), ('C', dict(language='Python')),
                             ('D', dict(signals='Docker compose')), ('E', dict(signals='requires multi-GPU'))]:
            self.assertEqual(assess(**fields)['deploy_tier'], tier)
        result = assess(license_spdx='NOASSERTION', readme_excerpt='付费 API，境外支付')
        self.assertEqual(result['scores'][8]['score'], 0)
        self.assertIn('境外支付', result['caveats'])
        self.assertIn('许可证不明确', result['caveats'])

    def test_output_is_a_test_proposal_and_matches_source(self):
        result = assess(description='Background removal. Windows portable.', pushed_at=day(1))
        self.assertIn('B_NICHE', result['tracks'])
        self.assertIn('去背景', result['input_output'])
        self.assertIn('建议验证', result['one_liner_zh'])
        self.assertIn('透明瓶', result['test_material_hint'])

    def test_profile_and_public_labels(self):
        for kwargs in (dict(owner='Demo',name='DEMO'),dict(full_name='One/one')):
            result = assess(description='Excel example automation',stars_total=20000,**kwargs)
            self.assertEqual((result['is_blocked'],result['score_total'],result['penalty_reason']),
                             (1,0,'个人主页 Profile 仓库，非独立开源工具'))
        self.assertFalse(assess(owner='demo',name='demo-tools')['is_blocked'])
        scores = assess(description='Excel automation')['scores']
        self.assertEqual([s['label'] for s in scores], [
            '场景需求匹配','成果可验证性','上手与部署门槛','热门场景加权','工作流复用能力',
            '热度与增长势头','维护与版本活跃','关注度与时间差','协议与成本清晰度'])
        self.assertEqual(scores[3]['reason'],'命中高频刚需场景')
        self.assertIn('尚未发现文章记录',scores[7]['reason'])

    def test_disabled_library_ignores_even_cached_mentions(self):
        repo = dict(stars_total=3,description='Excel')
        mention = dict(article_date=day(0), account='示例',is_own_account=1)
        plain = score_repo(repo, [], DEFAULTS, today=TODAY)
        self.assertEqual(plain,score_repo(repo,[mention],DEFAULTS,today=TODAY))
        self.assertIn('常规 GitHub 公开项目',plain['score_breakdown_json'])
        self.assertNotEqual(plain,score_repo(repo,[mention],DEFAULTS | {'local_library_enabled':True},today=TODAY))

    def test_commercial_wrapper_penalty_without_false_positive(self):
        wrapper = assess(
            description='AI video workflow & poster remake tool. Free to use. Example.',
            stars_total=12000, pushed_at=day(1), has_skill_or_mcp=1,
            license_spdx='NOASSERTION',
            signals='Popost itself is free to use. Use Popost-hosted models. Accounts, credits, and cloud projects.',
        )
        self.assertFalse(wrapper['is_blocked'])
        self.assertIn('疑似伪开源/商业收费套壳', wrapper['penalty_reason'])
        self.assertEqual(wrapper['scores'][8]['score'], 0)
        self.assertLess(wrapper['score_total'], 65)

        credits_skill = assess(
            description='Excel data analysis skill. Example.',
            stars_total=500, pushed_at=day(1), has_skill_or_mcp=1,
            license_spdx='MIT',
            signals='Run with --max-credits 50. Paid plan $5/month or top-up packs.',
        )
        self.assertIn('疑似伪开源/商业收费套壳', credits_skill['penalty_reason'])
        self.assertEqual(credits_skill['scores'][8]['score'], 3)
        self.assertLess(credits_skill['score_total'], 65)

        genuine = assess(
            description='PDF & OCR table extraction tool. Example. Free to use.',
            stars_total=80000, pushed_at=day(1), has_skill_or_mcp=1,
            license_spdx='Apache-2.0',
            signals='Run locally or self-hosted server. Supports PDF, Word, Excel and OCR.',
        )
        self.assertEqual(genuine['penalty_reason'], '')
        self.assertEqual(genuine['scores'][8]['score'], 5)
        self.assertGreaterEqual(genuine['score_total'], 85)


class TimezoneDates(unittest.TestCase):
    def test_age_converts_utc_timestamps_to_local_date(self):
        # GitHub pushed_at 是 UTC：北京时间 12-30 01:00 推送写作
        # 2026-12-29T17:00:00Z，按本机日期应是“今天”，不是 1 天前
        cst = timezone(timedelta(hours=8))
        self.assertEqual(age('2026-12-29T17:00:00Z', date(2026, 12, 30), cst), 0)
        self.assertEqual(age('2026-12-29T15:59:00Z', date(2026, 12, 30), cst), 1)
        # 纯日期 / 无时区时间不推移；坏值仍返回 None
        self.assertEqual(age('2026-12-29', date(2026, 12, 30), cst), 1)
        self.assertEqual(age('2026-12-29T01:00:00', date(2026, 12, 30), cst), 1)
        self.assertIsNone(age(None, date(2026, 12, 30), cst))
        self.assertIsNone(age('not-a-date', date(2026, 12, 30), cst))

    @unittest.skipUnless(hasattr(time, 'tzset'), '需要 tzset 才能固定本机时区')
    def test_recent_and_this_week_use_local_date(self):
        import queries
        old_tz = os.environ.get('TZ')
        os.environ['TZ'] = 'Asia/Shanghai'
        time.tzset()
        try:
            # 本机 12-24 01:00（UTC 12-23 17:00）：距 12-30 共 6 天，
            # 应落在近 7 天窗口内，旧的截 UTC 日期写法会误判为 7 天前
            self.assertTrue(recent('2026-12-23T17:00:00Z', date(2026, 12, 30), 7))
            day_expr = queries.this_week('pushed_at', aware=True).split(' BETWEEN')[0]
            conn = sqlite3.connect(':memory:')
            for value, expected in [('2026-12-23T17:00:00Z', '2026-12-24'),
                                    ('2026-12-24T01:00:00+08:00', '2026-12-24'),
                                    ('2026-12-24', '2026-12-24'),
                                    ('2026-12-24T01:00:00', '2026-12-24')]:
                got = conn.execute(
                    f'SELECT {day_expr} FROM (SELECT ? AS pushed_at)', (value,)).fetchone()[0]
                self.assertEqual(got, expected, value)
        finally:
            if old_tz is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = old_tz
            time.tzset()
