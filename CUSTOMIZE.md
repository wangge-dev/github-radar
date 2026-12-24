# 二次改造与 AI 魔改指南（CUSTOMIZE）

这个仓库是一个**通用底板**，使用纯 Python 标准库（零第三方依赖），专门方便你按自己的业务、行业或内容方向改造成专属的 GitHub 监测雷达。

不管你懂不懂写代码，都有三种改法：**界面点选（1 分钟）**、**直接让 AI 帮你改（3 分钟）**、**手改核心文件（5 分钟）**。

---

## 一、不写代码：直接在界面里定制

打开 `http://127.0.0.1:8788` → 右上角 **「设置与令牌」**：

1. **一键切换行业模板**：内置 4 套预设（全能 AI 与效率 / 电商与跨境 / 自媒体与知识库 / 开发者与 Agent），点「加载模板」立即生效。
2. **自定义赛道与关键词**：直接增删赛道分类、调整优先级（`S` / `A` / `B`）和关键词（英文按完整词匹配，中文按子串匹配）。
3. **盯住宝藏作者**：在「关注作者」里填你常追的 GitHub 用户名或组织名（如 `openai, anthropics, vercel-labs`），他们一发新仓库或新版本就会优先捞出来。
4. **隐私天然隔离**：你的所有个人配置、令牌、扫描记录和备注都只存在本地 `config.json`、`data/`、`exports/` 中（已在 `.gitignore` 中忽略），不会污染源码。

---

## 二、最推荐：直接丢给 AI 帮你魔改（复制即用）

把整个仓库目录交给 **Claude Code / Codex / Antigravity / Cursor / WorkBuddy**，直接复制下面任意一段需求（把括号内容换成你自己的），AI 看完项目结构和 `SKILL.md` 就能自动改完并跑通单元测试：

### 场景 1：改造成你的专属垂直领域雷达（如量化、硬件、设计、SaaS、小红书）
> 请阅读当前目录的 `config.py` 和 `scorer.py`，帮我把默认监测方向改造成【填写你的领域，例如：前端设计 / 嵌入式硬件 / 独立开发微 SaaS】。
> 1. 重写 `config.json` 里的赛道关键词和关注作者列表；
> 2. 调整 `scorer.py` 里的目标人群、输入输出提示和脱敏测试样例；
> 3. 跑一遍 `python -m unittest discover -s tests -v` 确认测试全过。

### 场景 2：每天扫完自动推送到飞书 / 钉钉 / 企业微信群机器人
> 请阅读 `exporter.py` 和 `cli.py`，帮我新增一个可选的 Webhook 推送模块 `notifier.py`：
> 1. 在 `config.json` 里增加 `webhook_url` 和 `webhook_type`（支持飞书 / 钉钉 / 企微）；
> 2. 每次 `cli.py scan` 跑完后，如果配置了 `webhook_url`，就把今日 Top 3 和低星新星整理成精简卡片推送到群里；
> 3. 没配 `webhook_url` 时保持静默不报错，并补上模拟测试。

### 场景 3：修改 9 维打分权重（比如你更看重 Star 增速，或只看能跑在 Mac/Docker 上的项目）
> 请打开 `scorer.py`，帮我调整 9 维打分规则：
> - 把「热度与增长势头」权重从 10 分提高到 25 分；
> - 把「场景需求匹配」调到 20 分；
> - 仅保留近 14 天有更新且支持【Windows 安装包 / Docker / macOS】的项目高分展示；
> - 同步更新 `tests/test_scorer.py` 并运行全部测试。

### 场景 4：接上你自己的本地 Obsidian / Notion / 博客目录做去重
> 我平时用【Obsidian / 本地 Markdown 文件夹，路径为 XXX】记录写过或收藏过的项目。请参考 `peer_scanner.py`，帮我写一个轻量只读扫描器，自动提取我笔记里的 `github.com/owner/repo`，在雷达界面里标出「我已收藏/已写过」，绝不修改我的原笔记文件。

### 场景 5：自定义每日扫描时间和导出格式
> 请查看 `setup_scheduled_tasks.ps1` 和 `exporter.py`：
> - 把 Windows 每日定时扫描时间改成早上【08:30】；
> - 在 `exports/daily/` 日报里增加一个「一句话推荐语」字段，方便我直接复制到周报里。

---

## 三、手动改代码：核心文件地图

项目结构刻意保持极简扁平，想改哪里直接找对应文件：

| 你想改什么 | 直接改哪个文件 | 说明 |
| :--- | :--- | :--- |
| 默认赛道、关键词、黑名单、4 套预设 | `config.py` / `config.json` | 改 `config.json` 只影响你本机；改 `config.py` 会改变默认模板 |
| 9 维打分公式、部署门槛判定、过滤规则 | `scorer.py` | 100 分透明拆分，改完可重算历史库 |
| GitHub Trending、Search API、抓取范围 | `github_fetcher.py` | 调整每次搜索页数、语言过滤或补抓上限 |
| 列表筛选视图、本周精选（Top 5）口径 | `queries.py` | 修改推荐分阈值（默认 ≥65 分）或周选天数 |
| 日报 / 周报 / AI JSON 导出格式 | `exporter.py` | 每次扫描和网页操作后自动原子刷新 `exports/` |
| 网页布局、字段文案、抽屉展示 | `static/index.html`、`static/app.js` | 原生 HTML/JS，无前端构建步骤，改完刷新即生效 |
| 网页配色、字体、圆角与间距 | `static/tokens.css`、`static/styles.css` | 改 `--accent` 即可一键换全站主色调 |
| 定时扫描时间与开机自启 | `setup_scheduled_tasks.ps1` | 修改 `-At '09:15'` 后重新 `-Install` |

---

## 四、改完怎么验证 & 怎么干净地分享给别人？

1. **跑全量自动化测试**（不会碰你的正式数据库和配置）：
   ```powershell
   python -m unittest discover -s tests -v
   ```
2. **如果你改出了自己的实用版本，想脱敏分享给朋友**：
   ```powershell
   python -X utf8 export_opensource.py --out ../my-github-radar-share
   ```
   打包脚本会自动剔除你的 `config.json`（含 Token）、本地数据库 `data/`、个人备注和私人路径，并做一遍隐私安全扫描，确认零泄露后再分享导出目录即可。
