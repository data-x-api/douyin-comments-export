# 抖音评论怎么批量导出？给视频链接，评论和楼中楼回复一条命令存成 CSV

抖音视频评论批量导出：把一条或多条视频链接（App 里复制的分享口令原样粘贴也行）交给 `dy_comments.py`，评论（加 `--replies` 连楼中楼回复一起）存成 Excel 能直接打开的 CSV，带评论者 IP 属地，要的话再存一份 JSON。**不用登录抖音，不用 Cookie，不用开浏览器**，一个 Python 文件、只用标准库。按页付费：一页最多 20 条，每页 $0.002（2026-12-16 的价目，脚本每次运行前会读现价），**导出 1,000 条评论大约 $0.10**；出错和超时不收费。数据来自 [DataXAPI](https://dataxapi.com/zh/?ref=gh-douyin-comments-export) 的接口。

**Export Douyin (TikTok China) video comments and replies to CSV.** No Douyin login, no cookies, about $0.10 per 1,000 comments. [English guide](#english)

要 IP 属地、楼中楼回复和它回的是哪一条，用这个；要按关键词一次取好几个平台的帖子和评论，用 [social-media-export](https://github.com/data-x-api/social-media-export)。

[不装也能用：网页版免费试导](https://dataxapi.com/zh/tools/douyin-comment-export/?ref=gh-douyin-comments-export) · [注册领 Key（可免费试用）](https://dataxapi.com/zh/signin/?ref=gh-douyin-comments-export&button=gh-douyin-comments-export) · [评论接口说明](https://dataxapi.com/zh/apis/douyin/videos/comments/list/?ref=gh-douyin-comments-export) · [回复接口说明](https://dataxapi.com/zh/apis/douyin/comments/replies/list/?ref=gh-douyin-comments-export) · [English](#english)

## 安装

```bash
npx skills add data-x-api/douyin-comments-export      # 装成 AI 助手的技能（Claude Code、Codex、Cursor 等）
# 或者直接用脚本（Python 3.9 以上，不用装任何依赖）：
git clone https://github.com/data-x-api/douyin-comments-export && cd douyin-comments-export
```

不想下载代码，装了 [uv](https://docs.astral.sh/uv/) 的直接 `uvx douyin-comments-export https://www.douyin.com/video/7719835639939894554`，也可以 `pipx install douyin-comments-export`，参数都一样，`.env` 放在当前文件夹。

## 用法

```bash
python3 dy_comments.py https://www.douyin.com/video/7719835639939894554                  # 默认 5 页，约 100 条
python3 dy_comments.py "7.69 复制打开抖音，看看【……】 https://v.douyin.com/xxxx/ 复制此链接"  # 分享口令原样粘贴
python3 dy_comments.py <链接1> <链接2> <链接3> --pages 10 --replies --json               # 多条视频，带回复
python3 dy_comments.py --file videos.txt --all --max-spend 2                             # 一行一条视频，每条拉到最后一页
```

每次都先报最多花多少，输入 `y` 才开始；交给 AI 或定时任务跑的，报价后加 `--yes`。2026-12-26 起，脚本和定时任务里要加 `--yes`，没加的只报价、不花钱，退出码是 3。

还没有 Key 也可以先跑：脚本只打印这次要拉几页、最多花多少、真实输出长什么样、去哪领 Key，不调用收费接口。拿到 Key 后 `cp .env.example .env` 填进去（或 `export DATAXAPI_API_KEY=...`），再跑同一条命令。

视频链接、带 `modal_id` 的网页链接、v.douyin.com 短链接、整段分享口令、一串数字的视频编号都行。想先拿到一个博主所有视频的链接，用姊妹仓库 [douyin-user-videos-export](https://github.com/data-x-api/douyin-user-videos-export)。

## 真实运行

2026 年 12 月 25 日，用 DataXAPI 的 Key 一次导出两条视频的评论和回复：

```text
$ python3 dy_comments.py https://www.douyin.com/video/7719823223172517163 7719835639939894554 --pages 2 --replies --json --max-spend 0.12 --yes
现价：评论每页 $0.002，回复每页 $0.002（刚从公开价目读到；出错和超时不收费）
  7719823223172517163：评论 2 页（一页最多 20 条），最多 $0.004
  7719835639939894554：评论 2 页（一页最多 20 条），最多 $0.004
  2 条视频，评论合计最多 $0.008
  另加回复：每条有回复的评论再拉最多 1 页，每页 $0.002；拿到评论才知道有几条有回复
这次最多花 $0.12（--max-spend $0.12，到了就停）。
[1/2] 7719823223172517163
  评论第 1 页：20 条，扣费 $0.002
  评论第 2 页：20 条，扣费 $0.002
  评论 40 条，回复 4 条，存到 out/7719823223172517163.csv, out/7719823223172517163.json
[2/2] 7719835639939894554
  评论第 1 页：20 条，扣费 $0.002
  评论第 2 页：20 条，扣费 $0.002
  评论 40 条，回复 7 条，存到 out/7719835639939894554.csv, out/7719835639939894554.json
调用 12 次，共扣费 $0.024。出错和超时不收费。
2 条视频后面还有评论，这次按要的页数取到这里：7719823223172517163、7719835639939894554。要更多就调大 --pages，或加 --all。
```

两条视频 12 月 16 日导出的 CSV 在 [examples/](examples/)（评论者名字和编号已替换）。其中几行：

| type | published_at_beijing | text | likes | replies | ip_location |
|---|---|---|---:|---:|---|
| comment | 2026-12-16 17:50:50 | 照AI的这个发展进度，不出一个月，世界就要进入2027年了[泣不成声] | 85 | 4 | 河南 |
| reply | 2026-12-16 17:59:35 | 说点不知道的[抠鼻][抠鼻][抠鼻] | 10 | | 河南 |
| comment | 2026-12-16 18:00:19 | AI可以24小时工作，但人类可以24小时不想工作。 | 2 | 0 | 湖南 |

## 输出哪些列

每条视频一个 `out/<视频编号>.csv`（带 BOM，Excel 打开中文不乱码），加 `--json` 另存 `out/<视频编号>.json`（接口原样返回的评论和回复）。

| 列 | 意思 |
|---|---|
| `video_id` | 视频编号 |
| `type` | `comment` 一级评论，`reply` 楼中楼回复（紧跟在它的评论后面） |
| `comment_id` | 评论或回复的编号 |
| `reply_to` | 回复的是哪一条（一级评论为空） |
| `published_at_beijing` / `published_at_utc` | 发布时间，北京时间和 UTC 各一列 |
| `author_name` / `author_id` | 评论者昵称和 sec_uid |
| `text` | 评论正文（表情写成 `[比心]` 这样） |
| `likes` | 点赞数 |
| `replies` | 这条评论下的回复数（只有一级评论有） |
| `ip_location` | IP 属地（平台没给的留空） |

## 花多少

| 做什么 | 接口 | 怎么算 |
|---|---|---|
| 评论 | `douyin.videos.comments.list` | 每页一次，一页最多 20 条 |
| 回复（`--replies`） | `douyin.comments.replies.list` | 每条有回复的评论每页一次，一页最多 20 条 |

2026-12-16 两个接口都是每页 $0.002（[现价](https://dataxapi.com/prices.json?ref=gh-douyin-comments-export)，脚本运行前也会读一次）：**1,000 条评论约 50 页，大约 $0.10**；10 条视频各拉 5 页约 1,000 条，同样大约 $0.10。带回复时，回复另按页算，拿到评论才知道有几条有回复。

花费上限：每次调用带 `X-Max-Price`，比现价贵就不调；整次运行不超过 `--max-spend`（默认 $0.50），到了就停，已拿到的照样存下，写明停在第几页、还差哪几个，退出码是 1。Key 只发给 `api.dataxapi.com`。出错和超时不收费；同一页重试带同一个 `Idempotency-Key`，不会扣两次。

## 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| 视频 | | 链接、分享口令或视频编号，可以给多个 |
| `--file` | | 一行一条视频的文本文件 |
| `--pages N` | 5 | 每条视频拉几页评论 |
| `--all` | 关 | 拉到最后一页（受 `--max-spend` 限制） |
| `--replies` | 关 | 同时拉楼中楼回复 |
| `--reply-pages N` | 1 | 每条评论拉几页回复 |
| `--max-spend` | 0.50 | 整次运行最多花多少美元 |
| `--json` | 关 | 另存一份 JSON |
| `--out` | `out` | 输出目录 |
| `--yes` | 关 | 同意报价，直接开始取 |
| `--dry-run` | 关 | 有 Key 也只看计划和花费 |
| `--resume` | 关 | 一批数据分几次取，见[中断后从哪一页接着导](#中断后从哪一页接着导) |

## 在 AI 助手里用

装成技能（`npx skills add data-x-api/douyin-comments-export`）后直接说：“把这几条抖音视频的评论导出成表格，带回复，再总结大家在夸什么、骂什么，先告诉我要花多少。”技能写法见 [SKILL.md](SKILL.md)。

也可以一行接上 DataXAPI 的远程 MCP，让 AI 直接调同样的接口：

```bash
claude mcp add --transport http dataxapi "https://api.dataxapi.com/mcp?ch=gh-douyin-comments-export" --header "Authorization: Bearer $DATAXAPI_API_KEY"
```

其他客户端看 [MCP 接入说明](https://dataxapi.com/zh/mcp/?ref=gh-douyin-comments-export)。

## 常见问题

**导出抖音评论要登录吗？** 不用。脚本用你的 DataXAPI Key 调接口，不需要抖音账号、Cookie 或浏览器。

**能一次导出很多条视频的评论吗？** 能，命令后面给多个链接，或者用 `--file` 给一个列表，每条视频各存一个 CSV。整次运行的花费受 `--max-spend` 限制。

**楼中楼回复怎么导出？** 加 `--replies`。每条有回复的评论默认拉 1 页（最多 20 条），要更多用 `--reply-pages`。

**能导出全部评论吗？** 加 `--all` 一页页拉到最后，评论很多时把 `--max-spend` 调大。

## English

**How do I export Douyin comments in bulk?** Give `dy_comments.py` one or more video links, the share text copied from the app, or video IDs. It saves the comments, and with `--replies` the replies under them, to a CSV per video that opens in Excel, with each commenter's IP region; JSON too with `--json`. No Douyin login, no cookies, no browser: one Python file, standard library only. You pay per page: up to 20 comments a page at $0.002 a page (prices of 16 December 2026; the script reads the live price before it runs), so **1,000 comments cost about $0.10**. Errors and timeouts are not charged.

```bash
git clone https://github.com/data-x-api/douyin-comments-export && cd douyin-comments-export
python3 dy_comments.py "https://www.douyin.com/video/<id>" "<another link>" --pages 10 --replies --json
```

With uv there is nothing to download: `uvx douyin-comments-export https://www.douyin.com/video/7719835639939894554`, or `pipx install douyin-comments-export`. It first prints the most the run can cost and starts once you type `y` or add `--yes`. From 26 December 2026, scripts and scheduled jobs need `--yes`: without it they only quote, spend nothing and exit with 3. If it stops halfway, run the same command again: it goes on from there and does not charge for the same page twice. For keywords across several platforms at once, use [social-media-export](https://github.com/data-x-api/social-media-export); this one keeps IP regions and which comment each reply answers. Without a key it prints how many pages it would fetch, the most it could cost and where to get a key, and calls nothing. Columns: video ID, `comment`/`reply`, ID, what it replies to, time (Beijing and UTC), commenter name and ID, text, likes, reply count, IP region. [Try it in the browser, no install](https://dataxapi.com/tools/douyin-comment-export/?ref=gh-douyin-comments-export) · [Get a key (free trial)](https://dataxapi.com/signin/?ref=gh-douyin-comments-export&button=gh-douyin-comments-export) · [Endpoint docs](https://dataxapi.com/apis/douyin/videos/comments/list/?ref=gh-douyin-comments-export)

## 说明

- [DataXAPI](https://dataxapi.com/zh/?ref=gh-douyin-comments-export) 的示例项目，和抖音没有关系。只导出公开评论；分享导出结果前请去掉昵称等个人信息。
- 问题请开 issue 或写信到 support@dataxapi.com。MIT 许可。

## 中断后从哪一页接着导

同一条命令再跑一次就行：23 小时内，已经取到的页直接用，不再收费，从停下的那一页接着取；取完后留底自动删掉，下次跑是重新取。

想把一批数据分几次取，或以后还想往后多取几页：

```sh
python3 dy_comments.py 7694940173372575014 --pages 2 --replies --max-spend 0.05 --out out/batch1 --resume
```

从第一次就加 `--resume`，以后用同一把 Key、同样的输入和目录再跑。已成功的页从本地读，按编号去重后重建 CSV。想继续取，调大页数或 `--max-spend`，它是整个目录累计的美元上限，包含未确认请求的预留。请求中断后 23 小时内沿用原请求标识。游标失效时保留旧目录，另开目录从头取，两批之间排序可能变化。目录里有原始页和游标，请保密，同一时间只跑一个进程。
