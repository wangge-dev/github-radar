"""Offline responses exercise the actual urllib request and parsing path."""

import gzip
import io
import json
import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

import github_fetcher as gh


def reply(data, remaining=None):
    raw = data if isinstance(data, str) else json.dumps(data)
    body = io.BytesIO(gzip.compress(raw.encode()))
    body.headers = {"Content-Encoding": "gzip"}
    if remaining is not None:
        body.headers["X-RateLimit-Remaining"] = str(remaining)
    return body


def failed(code, remaining):
    return HTTPError(gh.API, code, "failed", {"X-RateLimit-Remaining": str(remaining)}, io.BytesIO())


class FetcherTests(unittest.TestCase):
    def setUp(self):
        self.client = gh.GitHub("dummy-only")
        self.open = self.client._opener.open = Mock()
        self.meta = dict(full_name="Owner/Repo", stargazers_count=345,
                         topics=["excel", "office"], license={"spdx_id": "MIT"})

    def test_trending_period_gzip_no_token(self):
        doc = """<article>broken row</article><article class="Box-row">
        <h2><a href="/Owner/Repo"><span>Owner / </span>Repo</a></h2>
        <p>Export <b>Excel</b> &amp; PDF</p>
        <span itemprop="programmingLanguage">Python</span>
        <a href="/Owner/Repo/stargazers"><svg><path /></svg> 12,345 </a>
        <a href="/Owner/Repo/forks"> 10 </a>
        <span>1,020 stars today</span></article>"""
        self.open.side_effect = [reply(doc), reply(doc.replace("today", "this week"))]
        day, = self.client.trending("daily")
        week, = self.client.trending("weekly")
        self.assertEqual(day["full_name"], "owner/repo")
        self.assertEqual(day["description"], "Export Excel & PDF")
        self.assertEqual(day["language"], "Python")
        self.assertEqual(day["stars_total"], 12345)
        self.assertEqual(day["forks"], 10)
        self.assertEqual(day["trending_rank"], 1)
        self.assertEqual(day["stars_1d"], 1020)
        self.assertEqual(week["stars_7d"], 1020)
        self.assertNotIn("stars_1d", week)
        for call in self.open.call_args_list:
            req = call.args[0]
            self.assertNotIn("Authorization", req.headers)
            self.assertTrue(req.get_header("User-agent"))
            self.assertEqual(call.kwargs["timeout"], gh.REQUEST_TIMEOUT)

    def test_enrich_metadata_assets_and_excerpt(self):
        release = dict(tag_name="v2", body="update", published_at="2026-12-23",
                       assets=[{"name": "tool.MSI"}, {"name": "mac.dmg"}])
        md = """# 快速入门
![badge](url)
<script>never include</script>
**Docker** / GPU [SKILL.md](link)
""" + "x" * 1600
        self.open.side_effect = [reply(self.meta, 100), reply(release, 99), reply(md)]
        row = self.client.enrich_repo("owner/repo")
        self.assertEqual(row["stars_total"], 345)
        self.assertEqual(row["display_name"], "Owner/Repo")
        self.assertEqual(json.loads(row["topics_json"]), self.meta["topics"])
        self.assertEqual(row["license_spdx"], "MIT")
        self.assertEqual(row["latest_release_tag"], "v2")
        self.assertEqual(self.client.remaining, 99)
        for flag in ("has_win_installer", "has_mac_installer", "has_cn_hint", "has_skill_or_mcp"):
            self.assertEqual(row[flag], 1)
        self.assertEqual(len(row["readme_excerpt"]), 1200)
        self.assertTrue(row["readme_excerpt"].startswith("快速入门\nDocker / GPU SKILL.md"))
        self.assertIn("Authorization", self.open.call_args_list[0].args[0].headers)
        raw = self.open.call_args.args[0]
        self.assertEqual(raw.full_url, "https://raw.githubusercontent.com/owner/repo/HEAD/README.md")
        self.assertNotIn("Authorization", raw.headers)

    def test_search_quota_independent_of_core(self):
        payload = {"items": [None, self.meta, self.meta, dict(self.meta, private=True)]}
        self.open.side_effect = [reply(payload, 1), reply([self.meta], 4)]
        rows = self.client.search(["data analysis", "excel", "a", "b", "c", "d", "extra"])
        self.assertEqual(len(rows), 1)
        q = parse_qs(urlsplit(self.open.call_args.args[0].full_url).query)["q"][0]
        self.assertIn('"data analysis"', q)
        self.assertIn("pushed:>" + (date.today() - timedelta(days=30)).isoformat(), q)
        self.assertLessEqual(q.count(" OR "), 5)
        self.assertFalse(self.client.stopped)
        self.assertEqual(self.client.search(["more"]), [])
        self.assertEqual(len(self.client.owner_repos("Owner")), 1)
        self.assertTrue(self.client.stopped)
        self.assertEqual(self.client.enrich_repo("owner/repo"), {})
        self.assertEqual(self.open.call_count, 2)

    def test_anonymous_search_cap(self):
        client = gh.GitHub()
        client._opener.open = Mock(side_effect=lambda *_a, **_kw: reply({"items": [self.meta]}))
        with patch("github_fetcher.time.sleep") as sleep:
            for _ in range(10):
                client.search(["excel"])
        self.assertTrue(client.search_stopped)
        self.assertEqual(client._opener.open.call_count, 8)
        self.assertEqual(sleep.call_count, 7)
        self.assertNotIn("Authorization", client._opener.open.call_args.args[0].headers)

    def test_rate_limit_errors_and_partial_metadata(self):
        self.open.side_effect = [reply(self.meta, 6), failed(403, 0), reply("MCP server")]
        row = self.client.enrich_repo("Owner/Repo")
        self.assertEqual(row["has_skill_or_mcp"], 1)
        self.assertNotIn("has_win_installer", row)
        self.assertEqual(self.client.remaining, 0)
        self.assertTrue(self.client.stopped)
        self.assertNotIn("dummy-only", str(self.client.warnings))

    def test_failure_recovery_and_missing_optional_resources(self):
        self.open.side_effect = [
            TimeoutError("dummy-only"), TimeoutError("dummy-only"),
            TimeoutError("dummy-only"), TimeoutError("dummy-only"),
            reply("<html>"),
            reply(self.meta), failed(404, 50), failed(404, 0),
        ]
        with patch("github_fetcher.time.sleep") as sleep:
            self.assertFalse(self.client.enrich_repo("owner/first"))
            self.assertFalse(self.client.owner_repos("owner"))
            row = self.client.enrich_repo("owner/repo")
        self.assertEqual(row["stars_total"], 345)
        self.assertNotIn("readme_excerpt", row)
        self.assertEqual(len(self.client.warnings), 2)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1.0, 2.5, 5.0])
        self.assertIn("已重试 3 次", self.client.warnings[0])
        self.assertNotIn("dummy-only", str(self.client.warnings))

    def test_only_metadata_404_identifies_a_missing_repository(self):
        self.open.side_effect = [failed(404, 100), reply(self.meta), failed(404, 98),
                                 failed(404, 0), failed(403, 0)]
        self.assertEqual(self.client.enrich_repo("Owner/Repo"),
                         {"full_name":"owner/repo", "_not_found":True})
        self.open.assert_called_once()
        row = self.client.enrich_repo("Owner/Repo")
        self.assertIn("enriched_at", row)
        self.assertNotIn("_not_found", row)
        self.assertEqual(self.client.warnings, [])
        self.assertEqual(self.client.enrich_repo("Owner/Repo"), {})
        self.assertIn("HTTP 403", ' '.join(self.client.warnings))

    def test_transient_urlerror_and_5xx_retry_succeed(self):
        self.open.side_effect = [
            URLError("unexpected EOF while reading SSL"),
            failed(502, 4900),
            reply(self.meta, 4899),
            failed(404, 4898),
            URLError(TimeoutError("timed out")),
            reply("# 中文说明\nSKILL.md"),
        ]
        with patch("github_fetcher.time.sleep") as sleep:
            row = self.client.enrich_repo("owner/repo")
        self.assertEqual(row["stars_total"], 345)
        self.assertEqual(row["has_cn_hint"], 1)
        self.assertEqual(row["has_skill_or_mcp"], 1)
        self.assertEqual(self.client.warnings, [])
        self.assertEqual(sleep.call_count, 3)

    def test_installers_and_late_requirements(self):
        data = [{"name": "tool-portable.zip"}, {"name": "tool.dmg"}]
        self.open.side_effect = [reply(self.meta), reply({"assets": data}),
                                 reply("x" * 9000 + "\nrequires multi-GPU\nPopost-hosted models and accounts, credits\n中文")]
        row = self.client.enrich_repo("owner/repo")
        self.assertEqual(row["has_win_installer"], 1)
        self.assertEqual(row["has_cn_hint"], 1)
        self.assertIn("requires multi-GPU", row["signals"])
        self.assertIn("accounts, credits", row["signals"])
        self.assertLessEqual(len(row["signals"]), 11000)

    def test_no_foreign_host_or_secret_redirect(self):
        self.assertFalse(self.client.enrich_repo("owner/../example.com"))
        self.assertFalse(self.client.owner_repos("bad?owner"))
        self.open.assert_not_called()
        req = Request(gh.API + "/repos/a/b", headers={"Authorization": "Bearer dummy-only"})
        redirect = gh._SafeRedirect()
        with self.assertRaises(HTTPError):
            redirect.redirect_request(req, None, 301, "", {}, "https://other.invalid/a")

    def test_profile_keeps_identity_without_fetching_assets(self):
        self.open.return_value = reply(dict(self.meta, full_name="Example/EXAMPLE"))
        row = self.client.enrich_repo("example/example")
        self.assertEqual((row["owner"], row["name"]), ("Example", "EXAMPLE"))
        self.open.assert_called_once()

    def test_preset_terms_are_quoted_and_public(self):
        from config import PRESETS
        self.open.side_effect = lambda *_a, **_kw: reply({"items":[]})
        for preset in PRESETS.values():
            self.open.reset_mock()
            words = next(iter(preset['keyword_groups'].values()))['keywords']
            self.client.search(words)
            queries = [parse_qs(urlsplit(call.args[0].full_url).query)['q'][0]
                       for call in self.open.call_args_list]
            self.assertTrue(all('is:public' in q and q.count(' OR ')<=5 for q in queries))
            for word in words:
                self.assertTrue(any(f'"{word}"' in q for q in queries))
