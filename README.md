# 开源仓库监测雷达 · V2.1

每周从 GitHub 挑一个值得试的项目。雷达把用途、上手条件和入选证据放在一起，你可以先看前五名，再决定测哪个。

**Python 标准库** · **本机运行** · **免令牌启动** · **支持 AI 助手** · [MIT 许可](LICENSE)

[快速启动](#三步启动)　[定制赛道](#定制赛道)　[二次改造与 AI 魔改](CUSTOMIZE.md)　[定时扫描](#定时扫描)　[交给-ai-助手](#交给-ai-助手)

![综合推荐，含来源、活跃时间和待测操作](docs/images/overview.png)

## 三步启动

1. 安装 [Python](https://www.python.org/downloads/) 并加入 PATH。推荐 Python 3.13。下载并解压项目。
2. Windows 双击 `start_radar.bat`。也可以在项目目录运行下面的命令。
3. 打开 [本机雷达](http://127.0.0.1:8788/)，点「立即扫描」。也可先「贴链接体检」试一个公开仓库。

```shell
python -X utf8 server.py --open
```

首次启动会生成 `config.json`，无需安装依赖。已有配置请原样保留。想先手动配置，可以把 `config.example.json` 复制为 `config.json`。

从 V2 升级时，先退出旧服务，再启动新版。首次启动会自动升级本机数据库，保留原有决定、备注和历史记录。

- 端口被占用时加 `--port 8790`。改端口后重启生效。
- 后台启动用 `start_radar_silent.vbs`。停止用 `stop_radar.bat` 或 `python server.py --stop`。自选端口时加原端口参数。
- 服务仅监听 `127.0.0.1`。同一台电脑上的其他用户也可能访问，请在可信设备上使用。

## 如何挑项目

| 你想做什么 | 去哪里看 |
| --- | --- |
| 先看能解决实际问题的工具 | 综合推荐，至少 65 分。点仓库查看每项得分和扣分原因 |
| 只看今天首次入库的项目 | 今日新增，不限分数。选「首次发现优先」可从最新入库的仓库看起 |
| 每周只挑一个 | 本周精选，点击卡片核对证据，复制或下载 Markdown 周报 |
| 发掘小众项目 | 潜力新星，匹配重点关键词、最近 31 天有提交且不足 1,000 星 |
| 回看版本变化 | 近期更新，查看最近 7 天发布的版本或新发现的安装、中文和工具支持 |
| 记录进度 | 加入待测，打开抽屉写备注。发布后在抽屉或设置中标记已发布 |
| 找回项目 | 在「全部」按状态筛选已阅、已发布或已忽略的仓库 |

### 已阅日清零

1. 打开「今日新增」。仓库名旁的「今日新」按本机日期判断。旧仓再次上榜不会算作新增。
2. 想试的点「加入待测」。看过的点「已阅」，也可点「本页标为已阅」。
3. 批量操作只处理本页未决定的仓库。待测、实测中、观察中和已有备注都会保留。

已阅项目立即退出综合推荐、今日新增、潜力新星和本周精选。第二天仍保留已阅状态。要恢复推荐资格，在「全部」里打开详情，改回「未决定」。

![本周精选，支持下载和复制周报](docs/images/weekly.png)

两张预览均为通用模式的实际页面。仓库、时间和数字是演示数据。

**本周精选**按本机今天及前 6 天统计。近期有提交、发布、功能变化、上榜或日增为正都算活跃。单纯再次扫描不算。已阅、已忽略、已发布、已拦截和屏蔽作者的项目不参选。按综合分取前五，不足五个就按实际数量显示。

**分数怎么看**　场景需求匹配 25 分，成果可验证性和上手门槛各 15 分。热门场景、工作流复用和热度各 10 分。维护、关注度与时间差、协议与成本各 5 分。作者与仓库同名的项目按个人主页过滤。风险项目会被拦截或降权。分数只用于筛选，不能证明程序可运行。

**Star 怎么看**　日增、周增优先对照前一天、七天前的快照。缺少快照时采用榜单提供的增量。表格只显示正日增。详情里缺少数据用「—」表示。

## 定制赛道

打开「设置与令牌」，选择模板，点「加载模板」。可以继续增删赛道、编辑关键词和关注作者。点「保存设置」后重算已有项目。再次扫描才会搜索新词。

| 模板 | 适合查找 |
| --- | --- |
| 全能 AI 与效率工具 `ai_general` | 表格、文档、智能助手与自动化 |
| 电商与跨境运营 `ecommerce` | 选品、评论分析、主图与订单报表 |
| 自媒体与知识库 `creator` | 订阅、排版、字幕与检索 |
| 开发者与 Agent 生态 `developer` | 编程助手、工具调用和本地推理 |

例如，新建「票据处理」，把优先级设为 `S`，填写 `invoice, receipt, OCR, 发票`。英文短语按完整词匹配。关注作者填 GitHub 用户名或组织名。

> **想按自己的需求深度魔改？**（如新增飞书/企微推送、改打分权重、换行业监测或接入个人 Obsidian 笔记去重）请直接查看 **[二次改造与 AI 魔改指南（CUSTOMIZE.md）](CUSTOMIZE.md)**，内含文件地图和 5 段开箱即用的 AI 提示词，丢给 Claude Code / Codex / Cursor 几分钟就能改成你的专属版。

### 可选的 GitHub 令牌

不填令牌也能快速扫描。需要完整扫描时，可以免费创建个人访问令牌。

1. 登录 GitHub，打开[细粒度令牌创建页](https://github.com/settings/personal-access-tokens/new)。填写用途和到期时间。
2. 仓库范围选择公开仓库只读，保留最小权限。具体步骤见 [GitHub 官方说明](https://docs.github.com/zh/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)。
3. 将令牌存入本机环境变量 `GITHUB_TOKEN`，或粘贴到设置中。环境变量优先。设置页留空会保留原值。

网页填写的令牌以明文保存在本机。不要分享 `config.json`。本工具只向 GitHub 接口发送令牌。

| 扫描方式 | 读取范围 |
| --- | --- |
| `quick` 快速扫描 | GitHub 日榜、周榜、S 组关键词，优先补近期文章提及的项目 |
| `full` 完整扫描 | 配置令牌后增加全部关键词组、关注作者和历史项目。没有令牌时缩小范围 |
| `peers-only` 仅扫描文章库 | 仅启用本地对账时可用，不访问 GitHub |

页头分开显示本轮新发现和同步刷新的仓库数。同一仓库出现多次只计一次。只重算评分不计入刷新。「今日新增」统计全天仍符合条件的项目，数量可能和本轮新发现不同。

每轮默认最多补 20 个仓库的详情，优先查新仓。`--limit-enrich 0` 可跳过补充。已发布、已阅、已忽略和已拦截的仓库不占名额。近 7 天体检过的旧仓也跳过。需要立即复查时用「贴链接体检」。

**404 死链自动归档**　后台查询仓库本身收到 HTTP 404 时，项目会进「已忽略」。页头显示归档数，后续扫描不再重试。缺少版本或 README 不会触发归档。手动贴链接仍会提示 404。遇到限流或连接失败，展开页头提示查看缺项。扫描不执行仓库代码。

### 可选的本地文章库

默认关闭。旧配置已有有效索引和文章目录时自动开启。关闭后不读取外部文件，不用文章参与评分、补查或展示。历史记录留在本机。

设置中展开「本地公众号 / 文章库对账」。填入 SQLite 索引文件、Markdown 目录和账号，保存后选「仅扫描文章库」。支持下列结构。

- `articles(id, path, day, title, account)`，日期格式为 `YYYY-MM-DD`。另有 `accounts(article, name)` 时按关联表匹配账号。
- `path` 指向文章目录下的 `.md` 文件。链接从正文提取。索引按只读模式打开，避免在原库创建附属文件。请在原库写入完成后扫描。
- 联网扫描会向 GitHub 查询候选仓库名。文章正文和个人备注只留在本机。

开启后，每次扫描会把本号提及且仍为「未决定」的项目标为「已发布」。其他决定和备注保留。本号提过的项目不占深度体检名额。已发布项目仍可在「全部」查看。手动复查发现重大新版后，也能在「近期更新」看到。

只想同步雷达已保存的本号记录，可运行 `python -X utf8 cli.py sync-published`。这个命令不重读文章，也不访问 GitHub。

## 定时扫描

默认不注册任务。Windows 用户想在登录后启动页面、每天 09:15 扫描，可在项目目录的 PowerShell 中按需执行。脚本需要 `pythonw.exe`，错过时间会尝试补跑。

```powershell
# 启用
.\setup_scheduled_tasks.ps1 -Install

# 停用时单独执行
.\setup_scheduled_tasks.ps1 -Uninstall
```

其他系统可以让自己的调度器在项目目录运行 `python -X utf8 cli.py scan --mode quick`。

## 交给 AI 助手

让 Claude Code、Codex、Antigravity 或 WorkBuddy 读取 [SKILL.md](SKILL.md)，并指定雷达目录。例如：

> 从本周精选挑两个适合 Windows 的工具。列出用途、安装依据和待确认费用。每个给一个脱敏测试样例，先别安装。

```shell
python -X utf8 cli.py weekly --json
python -X utf8 cli.py fresh --limit 10 --json
python -X utf8 cli.py top --min-score 65 --limit 10 --json
python -X utf8 cli.py search "Excel" --json
python -X utf8 cli.py detail owner/repo --json
python -X utf8 cli.py shortlist --json
```

`fresh` 默认列出今日新增中综合分最高的 10 个项目。`top` 默认最低分为 0。标记已阅用 `python -X utf8 cli.py decide owner/repo seen`。将 `owner/repo` 换成已收录的仓库名。服务运行时也可读 [周选 JSON](http://127.0.0.1:8788/api/export/weekly?format=json) 和 [Markdown](http://127.0.0.1:8788/api/export/weekly)。

`latest_summary.json` 中的 `stats.fresh` 是今日新增数量。`fresh_top15` 列出其中前 15 个项目。`today_top15` 仍按今天收录或刷新的综合推荐统计。

每次扫描或决策后，`exports/` 下更新 `latest_summary.json`、`weekly_top5.md`、`shortlist.json`、`shortlist.md` 和 `daily/` 日报。文件占用解除后可用 `python -X utf8 cli.py export` 重新导出。

## 测试与分享

```shell
python -m unittest discover -s tests -v
python -X utf8 export_opensource.py --out ../github-radar-open
```

单元测试使用临时库与模拟网络。打包时请选择新目录。脚本只复制发布清单中的文件，检查文本、示例配置和文件类型。请核对两张预览图的可见内容，脚本不识别图片中的文字。只分享导出目录。个人配置、数据库、备注及含路径的报表都留在工作目录。
