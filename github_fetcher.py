"""Public GitHub sources. Create one GitHub client per scan for quota tracking."""

import gzip
import json
import re
import time
import zlib
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = "https://api.github.com"
OWNER = r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}"
SLUG = re.compile(rf"({OWNER})/((?!\.{{1,2}}$)[a-zA-Z0-9_.-]{{1,100}})")
MAX_BYTES = 6 * 1024 * 1024
REQUEST_TIMEOUT = 18
RETRY_DELAYS = (1.0, 2.5, 5.0)
RETRYABLE_HTTP = (500, 502, 503, 504)
NOT_FOUND = object()


def _friendly_net_error(exc):
    reason = getattr(exc, "reason", exc)
    text = f"{type(exc).__name__} {type(reason).__name__} {reason}".lower()
    if isinstance(reason, TimeoutError) or "timed out" in text or "timeout" in text:
        return "连接超时"
    if "ssl" in text or "eof" in text or "handshake" in text:
        return "SSL 握手中断"
    if "reset" in text or "aborted" in text or "broken pipe" in text or "disconnected" in text:
        return "连接被重置"
    if "getaddrinfo" in text or "name or service" in text:
        return "域名解析失败"
    return type(exc).__name__


def _identity(name):
    match = SLUG.fullmatch(name) if isinstance(name, str) else None
    if not match:
        raise ValueError("仓库名应为 owner/repo")
    return dict(full_name=name.lower(), display_name=name,
                owner=match[1], name=match[2], html_url=f"https://github.com/{name}")


def _number(text):
    match = re.search(r"(\d+(?:\.\d+)?)\s*([kKmM]?)", text.replace(",", ""))
    if match:
        return round(float(match[1]) * {"": 1, "k": 1000, "m": 1000000}[match[2].lower()])


class _Trending(HTMLParser):
    """Collect text by semantic element and href, independent of CSS classes."""

    def __init__(self, period):
        super().__init__()
        self.period = period
        self.rows = []
        self.fields = None
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag == "article":
            self.finish_row()
            self.fields = {k: [] for k in ("all", "description", "language", "stars_total", "forks")}
            self.slug = None
            self.stack.clear()
        if self.fields is None or tag in ("img", "br", "hr", "input", "source", "wbr", "meta", "link"):
            return
        a = dict(attrs)
        field = None
        if tag == "p":
            field = "description"
        elif a.get("itemprop") == "programmingLanguage":
            field = "language"
        elif tag == "a":
            href = (a.get("href") or "").removeprefix("https://github.com").split("?")[0].strip("/")
            if SLUG.fullmatch(href) and any(t in ("h1", "h2", "h3") for t, _ in self.stack):
                self.slug = href
            elif href.endswith(("/stargazers", "/forks", "/network/members")):
                field = "stars_total" if href.endswith("/stargazers") else "forks"
                if not self.slug and field == "stars_total":
                    self.slug = href.rsplit("/", 1)[0]
        self.stack.append((tag, field))

    def handle_data(self, data):
        if self.fields is not None and data.strip():
            self.fields["all"].append(data)
            for _, field in reversed(self.stack):
                if field:
                    self.fields[field].append(data)
                    break

    def handle_endtag(self, tag):
        if tag == "article":
            self.finish_row()
        for i in reversed(range(len(self.stack))):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def finish_row(self):
        if self.fields is None:
            return
        fields, self.fields = self.fields, None
        if not self.slug or not SLUG.fullmatch(self.slug):
            return
        row = _identity(self.slug)
        text = {k: " ".join(" ".join(parts).split()) for k, parts in fields.items()}
        for k in ("description", "language"):
            if text[k]:
                row[k] = text[k]
        for k in ("stars_total", "forks"):
            n = _number(text[k])
            if n is not None:
                row[k] = n
        delta = re.search(r"([\d,.]+[km]?)\s+stars?\s+(today|this week)", text["all"], re.I)
        if delta and delta[2].lower() == ("today" if self.period == "daily" else "this week"):
            n = _number(delta[1])
            if n is not None:
                row["stars_1d" if self.period == "daily" else "stars_7d"] = n
        row["trending_rank"] = len(self.rows) + 1
        self.rows.append(row)


def parse_trending(html, period="daily"):
    parser = _Trending(period)
    parser.feed(html)
    parser.close()
    parser.finish_row()
    return parser.rows


class _Readme(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.ignore = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.ignore = True
        elif tag in ("p", "br", "div", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.ignore = False

    def handle_data(self, data):
        if not self.ignore:
            self.parts.append(data)


def clean_readme(raw):
    parser = _Readme()
    parser.feed(raw)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"!\[[^\]\n]*\]\([^\n)]*\)", "", text)
    text = re.sub(r"\[([^\]\n]*)\]\([^\n)]*\)", r"\1", text)
    text = re.sub(r"(?m)^[ \t]*(?:#{1,6} |~~~.*|\x60{3}.*|[-=_]{3,}$)", "", text)
    text = text.replace("**", "").replace("\x60", "")
    return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())


def _metadata(data):
    if not isinstance(data, dict) or data.get("private"):
        raise ValueError("仓库不存在或未公开")
    row = _identity(data.get("full_name"))
    for key in ("description", "language", "created_at", "pushed_at", "homepage"):
        if isinstance(data.get(key), str) and data[key].strip():
            row[key] = data[key]
    for src, dest in (("forks_count", "forks"), ("open_issues_count", "open_issues"),
                      ("stargazers_count", "stars_total"), ("size", "size")):
        if type(data.get(src)) is int:
            row[dest] = data[src]
    if isinstance(data.get("archived"), bool):
        row["archived"] = int(data["archived"])
    if isinstance(data.get("topics"), list):
        row["topics_json"] = json.dumps(data["topics"], ensure_ascii=False)
    license_info = data.get("license")
    if isinstance(license_info, dict) and license_info.get("spdx_id"):
        row["license_spdx"] = license_info["spdx_id"]
    return row


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # urllib may copy Authorization to another host on redirects.
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc != req.host:
            raise HTTPError(req.full_url, code, "跨域跳转已拒绝", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHub:
    def __init__(self, token=""):
        self._token = token.strip()
        self._opener = build_opener(_SafeRedirect())
        self.warnings = []
        self.remaining = None
        self.stopped = False
        self.search_stopped = False
        self._count = {"search": 0, "core": 0}
        self._last_search = None

    def _halt(self, bucket, reason):
        key = "search_stopped" if bucket == "search" else "stopped"
        if not getattr(self, key):
            kind = "搜索" if bucket == "search" else "仓库详情"
            self.warnings.append(f"GitHub {kind}接口{reason}，本轮暂停该接口")
            setattr(self, key, True)

    def _quota(self, bucket, headers):
        if not bucket:
            return
        raw = headers.get("X-RateLimit-Remaining")
        if raw is None or not str(raw).isdigit():
            return
        remaining = int(raw)
        if bucket == "core":
            self.remaining = remaining
        if remaining <= (1 if bucket == "search" else 5):
            self._halt(bucket, f"剩余 {remaining} 次")

    def _request(self, url, label, bucket=None, allow_missing=False, missing_value=None):
        headers = {"User-Agent": "OpenSourceRadar/2.1 (local research)", "Accept-Encoding": "gzip"}
        if bucket:
            paused = self.search_stopped if bucket == "search" else self.stopped
            if paused:
                return
            if not self._token and self._count[bucket] >= (8 if bucket == "search" else 55):
                self._halt(bucket, "达到本轮匿名请求上限")
                return
            if bucket == "search":
                gap = 1.0 if not self._token else 0.25
                if self._last_search is not None:
                    wait = self._last_search + gap - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                self._last_search = time.monotonic()
            headers["Accept"] = "application/vnd.github+json"
            if self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            self._count[bucket] += 1
        attempts = len(RETRY_DELAYS) + 1
        for attempt in range(attempts):
            try:
                with self._opener.open(Request(url, headers=headers), timeout=REQUEST_TIMEOUT) as response:
                    self._quota(bucket, response.headers)
                    reader = response
                    if response.headers.get("Content-Encoding", "").lower() == "gzip":
                        reader = gzip.GzipFile(fileobj=response)
                    data = reader.read(MAX_BYTES + 1)
                    if len(data) > MAX_BYTES:
                        raise ValueError("回复过大")
                    text = data.decode("utf-8-sig", errors="replace")
                    return json.loads(text) if bucket else text
            except HTTPError as exc:
                with exc:
                    self._quota(bucket, exc.headers or {})
                    if exc.code == 404 and allow_missing:
                        return missing_value
                    if exc.code in RETRYABLE_HTTP and attempt < len(RETRY_DELAYS):
                        time.sleep(RETRY_DELAYS[attempt])
                        continue
                    self.warnings.append(f"{label} 请求失败（HTTP {exc.code}）")
                    if bucket and exc.code in (403, 429):
                        self._halt(bucket, "受限或无权限")
                        if exc.code == 429 or (exc.headers or {}).get("Retry-After"):
                            self._halt("core" if bucket == "search" else "search", "需稍后重试")
                    elif bucket and exc.code == 401:
                        for name in self._count:
                            self._halt(name, "令牌认证失败")
                    return
            except (URLError, OSError, HTTPException, EOFError, zlib.error) as exc:
                if attempt < len(RETRY_DELAYS):
                    time.sleep(RETRY_DELAYS[attempt])
                    continue
                # Keep both credentials and raw server responses out of scan logs.
                self.warnings.append(f"{label} 读取失败（已重试 {len(RETRY_DELAYS)} 次：{_friendly_net_error(exc)}）")
                return
            except (ValueError, RecursionError) as exc:
                self.warnings.append(f"{label} 读取失败（{type(exc).__name__}）")
                return

    def trending(self, period="daily"):
        if period not in ("daily", "weekly"):
            raise ValueError("榜单周期应为 daily 或 weekly")
        label = "GitHub 日榜" if period == "daily" else "GitHub 周榜"
        raw = self._request(f"https://github.com/trending?since={period}", label)
        if raw is None:
            return []
        try:
            rows = parse_trending(raw, period)
        except (AssertionError, ValueError, OverflowError):
            rows = []
        if not rows:
            self.warnings.append(f"{label} 未解析到仓库，请核对网页")
        return rows

    def _items(self, data, label):
        if data is None:
            return []
        if not isinstance(data, list):
            self.warnings.append(f"{label} 返回格式异常")
            return []
        rows = []
        for item in data:
            try:
                rows.append(_metadata(item))
            except ValueError:
                self.warnings.append(f"{label} 跳过一条非公开或无效的仓库记录")
        return rows

    def search(self, keywords):
        # GitHub Search accepts at most five OR operators in a query.
        cutoff = (date.today() - timedelta(days=30)).isoformat()
        result = {}
        for i in range(0, len(keywords), 6):
            if self.search_stopped:
                break
            terms = [k.strip().replace('"', '') for k in keywords[i:i+6] if k.strip()]
            if not terms:
                continue
            query = " OR ".join(f'"{k}"' for k in terms) + f" pushed:>{cutoff} is:public fork:false"
            url = API + "/search/repositories?" + urlencode(dict(q=query, sort="updated", per_page=30))
            body = self._request(url, "仓库搜索", "search")
            if body is None:
                continue
            if not isinstance(body, dict) or "items" not in body:
                self.warnings.append("搜索返回格式异常")
                continue
            if body.get("incomplete_results"):
                self.warnings.append("GitHub 搜索仅返回部分结果")
            for item in self._items(body["items"], "仓库搜索"):
                result[item["full_name"]] = item
        return list(result.values())

    def owner_repos(self, owner):
        if not re.fullmatch(OWNER, owner):
            self.warnings.append("跳过无效的作者名")
            return []
        url = f"{API}/users/{owner}/repos?sort=pushed&direction=desc&per_page=15&type=owner"
        data = self._request(url, f"关注作者 {owner}", "core")
        return self._items(data, f"关注作者 {owner}")

    def enrich_repo(self, full_name):
        if not isinstance(full_name, str) or not SLUG.fullmatch(full_name):
            self.warnings.append("仓库名应为 owner/repo")
            return {}
        if self.stopped:
            return {}
        meta = self._request(f"{API}/repos/{full_name}", full_name, "core",
                             allow_missing=True, missing_value=NOT_FOUND)
        if meta is NOT_FOUND:
            return {"full_name": full_name.lower(), "_not_found": True}
        if meta is None:
            return {}
        try:
            row = _metadata(meta)
        except ValueError as exc:
            self.warnings.append(f"{full_name} {exc}")
            return {}
        slug = row["full_name"]
        if row['owner'].lower() == row['name'].lower():
            return row
        release = self._request(f"{API}/repos/{slug}/releases/latest", f"{slug} 版本",
                                "core", allow_missing=True)
        if isinstance(release, dict):
            for src, dest in (("tag_name", "tag"), ("published_at", "at"), ("body", "notes")):
                if isinstance(release.get(src), str) and release[src].strip():
                    row["latest_release_" + dest] = release[src][:4000]
            assets = release.get("assets")
            if isinstance(assets, list):
                names = [str(a.get("name", "")).lower() for a in assets if isinstance(a, dict)]
                row["has_win_installer"] = int(any(
                    n.endswith((".exe", ".msi", ".msix")) or
                    ("portable" in n and not re.search(r"macos|linux|darwin|\.dmg", n))
                    for n in names))
                row["has_mac_installer"] = int(any(n.endswith((".dmg", ".pkg")) for n in names))
        raw = self._request(f"https://raw.githubusercontent.com/{slug}/HEAD/README.md",
                            f"{slug} README", allow_missing=True)
        if raw:
            try:
                text = clean_readme(raw[:150000])
            except (AssertionError, ValueError):
                self.warnings.append(f"{slug} README 清洗失败")
            else:
                if text:
                    row["readme_excerpt"] = text[:1200]
                    # Long documents often place deployment, pricing, or hosted-account traps after examples.
                    snippets = (line[:360] for line in text[8000:].splitlines()
                                if re.search(
                                    r"docker|gpu|显卡|api key|付费|绑卡|收费|充值|积分|会员|套餐|扣费|"
                                    r"credit|billing|pricing|subscri|top[\s-]?up|hosted|account|license|commercial",
                                    line, re.I))
                    row["signals"] = (text[:8000] + "\n" + "\n".join(snippets))[:11000].strip()
        context = "\n".join([slug, row.get("description", ""), row.get("topics_json", ""), raw or ""])
        for flag, pattern in (
            ("has_cn_hint", r"[\u4e00-\u9fff]{3}|中文|zh[-_]cn"),
            ("has_skill_or_mcp", r"\bskill\.md\b|(?<![a-z0-9])mcp(?![a-z0-9])|agent[- ]skills?"),
        ):
            found = re.search(pattern, context, re.I)
            if found or raw:
                row[flag] = int(bool(found))
        row["enriched_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        return row


def enrich_repo(full_name, token=None):
    if token is None:
        import config
        token = config.token(config.load())
    return GitHub(token).enrich_repo(full_name)
