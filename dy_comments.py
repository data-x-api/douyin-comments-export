#!/usr/bin/env python3
"""抖音视频评论批量导出：给一条或多条视频链接（分享口令也行），评论（可带楼中楼回复）存成 CSV，可选 JSON。
Export Douyin video comments (and replies) in bulk to CSV, optionally JSON.

    python3 dy_comments.py https://www.douyin.com/video/7694940173372575014       # 默认 5 页，约 100 条
    python3 dy_comments.py "7.69 复制打开抖音，看看…… https://v.douyin.com/xxxx/" --replies   # 分享口令原样粘贴
    python3 dy_comments.py --file videos.txt --pages 10 --replies --json          # 一行一条视频，批量导出

Python 3.9+，只用标准库。Key 从环境变量 DATAXAPI_API_KEY 读，或当前文件夹、脚本旁边的 .env。
先报这次最多花多少，输入 y 或加 --yes 才开始；没有 Key 时只报价。中途停了，原样再跑一次就接着取。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class Stay(HTTPRedirectHandler):
    """不跟跳转：urllib 跳到别的域名也会带着 Key。"""

    def redirect_request(self, *_):
        return None


urlopen = build_opener(Stay).open

API = "https://api.dataxapi.com/v1/"
SOURCE = "gh-douyin-comments-export"
CALLER = "pypi-douyin-comments-export" if __package__ else SOURCE  # 从 PyPI 装的，来源另记
SITE = "https://dataxapi.com"
SIGN_UP = f"{SITE}/zh/signin/?ref={CALLER}&button={CALLER}"
HERE = Path(__file__).resolve().parent
COMMENTS = "douyin.videos.comments.list"
REPLIES = "douyin.comments.replies.list"
PER_PAGE = 20  # 一页最多 20 条
FALLBACK_PRICE = Decimal("0.002")  # 只在读不到公开价目时用
VIDEO_ID = re.compile(r"\d{15,21}")
IN_LINK = re.compile(r"(?:douyin\.com/(?:video|note)/|modal_id=|iesdouyin\.com/share/video/)(\d{15,21})")
FATAL = {"unauthorized", "forbidden", "insufficient_balance", "max_price_exceeded", "key_disabled"}
BEIJING = timezone(timedelta(hours=8))


class Stop(Exception):
    """这一个视频没拉完；已拿到的照样存下。"""


class Fatal(Exception):
    """Key、余额这类问题，后面的视频也拉不了。"""


class Budget(Stop):
    """再拉一页就超过 --max-spend。"""


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and name and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def price_of(capability: str) -> tuple[Decimal, bool]:
    """公开价目里的现价（免费，不用 Key）。读不到时用默认价，并说明。"""
    try:
        request = Request(f"{API}catalog/capabilities/{capability}", headers={"User-Agent": CALLER})
        with urlopen(request, timeout=20) as response:
            body = json.load(response)
        return Decimal(str(body["data"]["capability"]["pricing"]["price"])), True
    except (OSError, ValueError, KeyError, TypeError):
        return FALLBACK_PRICE, False


class Journal:
    """Persist each page and reserve its maximum cost before sending the request."""

    def __init__(self, folder, inputs, limit, name=".pages.sqlite3"):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        self.db = sqlite3.connect(path)
        self.limit = limit
        signature = json.dumps(inputs, sort_keys=True, default=str)
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS job (id INTEGER PRIMARY KEY, inputs TEXT)")
            self.db.execute("INSERT OR IGNORE INTO job VALUES (1, ?)", (signature,))
            self.db.execute("""CREATE TABLE IF NOT EXISTS pages
                (request TEXT PRIMARY KEY, token TEXT, created REAL, cost TEXT, response TEXT)""")
        if self.db.execute("SELECT inputs FROM job").fetchone()[0] != signature:
            self.db.close()
            raise Stop("这个文件夹里存的是另一批视频或条件，换一个 --out")
        self.used = set()

    @property
    def total(self):
        return sum((Decimal(r[0]) for r in self.db.execute("SELECT cost FROM pages")), Decimal(0))

    def start(self, capability, params, price):
        request = json.dumps([capability, params], sort_keys=True)
        if request in self.used:
            raise Stop("平台给的下一页和前面重复，停下以免空转；要重取就换一个 --out")
        self.used.add(request)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            saved = self.db.execute("SELECT token, created, cost, response FROM pages WHERE request=?",
                                    (request,)).fetchone()
            if saved and saved[3] is not None:
                return request, None, json.loads(saved[3])
            if saved and time.time() - saved[1] > 23 * 3600:
                raise Stop("有一次请求没等到回答，已过 23 小时。先在控制台看用量，再换一个 --out 从头取")
            reserve = max(price, Decimal(saved[2])) if saved else price
            if self.total + reserve - (Decimal(saved[2]) if saved else 0) > self.limit:
                raise Budget(f"再拉一页就超过 --max-spend {usd(self.limit)}")
            token = saved[0] if saved else str(uuid.uuid4())
            self.db.execute("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?, NULL)",
                            (request, token, saved[1] if saved else time.time(), str(reserve)))
        return request, token, None

    def finish(self, request, body):
        with self.db:
            # A replay can report zero even when the original request was billed.
            amount = None if body.get("replayed") else body["meta"]["billing"].get("amount")
            self.db.execute("UPDATE pages SET cost=COALESCE(?,cost),response=? WHERE request=?",
                            (None if amount is None else str(amount), json.dumps(body), request))

    def release(self, request):
        """The API said this request was not charged: its reservation is given back."""
        with self.db:
            self.db.execute("DELETE FROM pages WHERE request=? AND response IS NULL", (request,))


def left_over(folder: Path, inputs: list) -> Path:
    """没加 --resume 的一次运行也留底：没取完的，23 小时内原样再跑就接着取；取完即删。"""
    signature = json.dumps(inputs, sort_keys=True, default=str)
    path = folder / f".unfinished-{hashlib.sha256(signature.encode()).hexdigest()[:12]}.sqlite3"
    if path.exists() and time.time() - path.stat().st_mtime > 23 * 3600:
        path.unlink()
    return path


def paid_before(path: Path) -> tuple[int, Decimal]:
    """上次没取完、已经取到的页数和花费。"""
    if not path.exists():
        return 0, Decimal(0)
    db = sqlite3.connect(path)
    try:
        costs = [Decimal(row[0]) for row in db.execute("SELECT cost FROM pages WHERE response IS NOT NULL")]
    except sqlite3.Error:
        costs = []
    db.close()
    return len(costs), sum(costs, Decimal(0))


def distinct(items, seen):
    for item in items:
        key = item.get("id")
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        yield item


class Api:
    def __init__(self, key: str, journal: Journal, prices: dict[str, Decimal]):
        self.key, self.journal, self.prices = key, journal, prices
        self.calls: list[dict] = []
        self.halt = False  # Key、余额、上限这类停下，后面的视频也不取了
        self.more: list[str] = []  # 按要的页数取完了、后面还有评论的视频

    @property
    def charged(self) -> Decimal:
        return sum((Decimal(str(c.get("charged") or 0)) for c in self.calls), Decimal(0))

    def call(self, capability: str, **params) -> dict:
        price = self.prices[capability]
        params = {k: v for k, v in params.items() if v not in (None, "")}
        ref, token, saved = self.journal.start(capability, params, price)
        if saved is not None:  # 上次取到过，直接用
            saved["meta"]["billing"]["amount"] = "0"
            return saved
        request = Request(
            API + capability.replace(".", "/") + "?" + urlencode({**params, "view": "full"}),
            headers={
                "Authorization": f"Bearer {self.key}",
                "X-Source": CALLER,
                "User-Agent": CALLER,
                "Idempotency-Key": token,
                "X-Max-Price": str(price),
            },
        )
        record = {"capability": capability, "params": params}
        for attempt in (1, 2):
            if self.calls or attempt == 2:
                time.sleep(1.1)  # 试用 Key 每秒 1 次
            try:
                with urlopen(request, timeout=120) as response:
                    body = json.load(response)
                self.journal.finish(ref, body)
                billing = body.get("meta", {}).get("billing") or {}
                record.update(request_id=body.get("request_id"), charged=billing.get("amount") or "0")
                self.calls.append(record)
                return body
            except HTTPError as error:
                try:
                    answer = json.load(error)
                except ValueError:
                    answer = {}
                if attempt == 1 and (answer.get("retry") in ("yes", "once", "same_key") or (not answer and error.code in (429, 500, 502, 503, 504))):
                    time.sleep(min(int(answer.get("retry_after_seconds") or 3), 30))
                    continue
                record.update(request_id=answer.get("request_id"), status=answer.get("code") or f"http_{error.code}",
                              charged=answer.get("amount") if answer.get("charged") else "0")
                self.calls.append(record)
                if answer.get("charged") is False and answer.get("retry") != "same_key":
                    self.journal.release(ref)
                message = answer.get("message_zh") or answer.get("message") or f"HTTP {error.code}"
                if answer.get("problems"):
                    message += "：" + "；".join(answer["problems"])
                if answer.get("code") == "insufficient_balance":
                    message += f"。充值：{answer.get('top_up_url') or SITE + '/zh/console/?ref=' + CALLER}"
                if answer.get("code") in FATAL or error.code in (401, 402, 403):
                    raise Fatal(message) from error
                raise Stop(message) from error
            except (URLError, OSError) as error:
                if attempt == 1:
                    continue
                record.update(status="unreachable", charged="0")
                self.calls.append(record)
                raise Stop(f"连不上接口（{error}）") from error
        raise AssertionError


# ---------- 输出 ----------

def usd(amount: Decimal) -> str:
    text = f"{amount:.4f}".rstrip("0")
    whole, _, frac = text.partition(".")
    return f"${whole}.{frac.ljust(2, '0')}"


def cell(value) -> str:
    """CSV 单元格；表格软件会当公式执行的内容前面加一个 '，按文字存。"""
    if value is None:
        return ""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") and not re.fullmatch(r"-?\d+(\.\d+)?", text) else text


def beijing(utc: str | None) -> str:
    if not utc:
        return ""
    try:
        return datetime.fromisoformat(utc.replace("Z", "+00:00")).astimezone(BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""




COLUMNS = ["video_id", "type", "comment_id", "reply_to", "published_at_beijing", "published_at_utc",
           "author_name", "author_id", "text", "likes", "replies", "ip_location"]


def row(item: dict, kind: str, video_id: str | None) -> dict:
    author, metrics, ext = item.get("author") or {}, item.get("metrics") or {}, item.get("ext") or {}
    return {
        "video_id": item.get("post_id") or video_id, "type": kind, "comment_id": item.get("id"),
        "reply_to": item.get("parent_id") or "", "published_at_beijing": beijing(item.get("published_at")),
        "published_at_utc": item.get("published_at"), "author_name": author.get("name"), "author_id": author.get("id"),
        "text": item.get("text"), "likes": metrics.get("likes"),
        "replies": metrics.get("comments") if kind == "comment" else "", "ip_location": ext.get("ip_location"),
    }


def save(name: str, rows: list[dict], raw: dict, out: Path, as_json: bool) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as file:  # 带 BOM，Excel 直接打开中文不乱码
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        for r in rows:
            writer.writerow([cell(r.get(c)) for c in COLUMNS])
    written = [path]
    if as_json:
        path = out / f"{name}.json"
        path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written


# ---------- 拉一条视频 ----------

def export(api: Api, video: dict, args) -> tuple[list[dict], dict, str | None]:
    rows: list[dict] = []
    raw: dict = {"input": video["label"], "comments": [], "replies": {}}
    stopped = None
    video_id = video["params"].get("id")
    try:
        cursor, page, seen = None, 0, set()
        while args.all or page < args.pages:
            page += 1
            body = api.call(COMMENTS, cursor=cursor, **video["params"])
            items = list(distinct(body["data"]["items"], seen))
            raw["comments"] += items
            video_id = video_id or next((i.get("post_id") for i in items if i.get("post_id")), None)
            info = body.get("page") or {}
            print(f"  评论第 {page} 页：{len(items)} 条，扣费 {usd(Decimal(str(body['meta']['billing']['amount'])))}")
            if page == 1 and not items:
                print("  没有评论（也可能是链接不对、视频已删除）")
            for item in items:
                if args.replies and (item.get("metrics") or {}).get("comments") and video_id:
                    replies_of(api, video_id, item, args, raw)
            cursor = info.get("next_cursor")
            if info.get("has_more") and not cursor:
                raise Stop("后面还有，但平台没给下一页的位置；要重取就换一个 --out")
            if not info.get("has_more"):
                break
        else:
            api.more.append(video['label'])
    except (Stop, Fatal, KeyboardInterrupt) as reason:
        api.halt = args.resume or not isinstance(reason, Stop) or isinstance(reason, Budget)
        stopped = f"{str(reason) or '按了 Ctrl+C'}。停在第 {page} 页评论，要的是{'拉到最后一页' if args.all else f'前 {args.pages} 页'}"
    raw["video_id"] = video_id
    for item in raw["comments"]:
        rows.append(row(item, "comment", video_id))
        rows.extend(row(reply, "reply", video_id) for reply in raw["replies"].get(item["id"], []))
    return rows, raw, stopped


def replies_of(api: Api, video_id: str, comment: dict, args, raw: dict) -> None:
    seen = set()
    cursor = None
    for _ in range(args.reply_pages):
        body = api.call(REPLIES, id=comment["id"], post_id=video_id, cursor=cursor)
        items = list(distinct(body["data"]["items"], seen))
        raw["replies"].setdefault(comment["id"], []).extend(items)
        info = body.get("page") or {}
        cursor = info.get("next_cursor")
        if info.get("has_more") and not cursor:
            raise Stop("后面还有，但平台没给下一页的位置；要重取就换一个 --out")
        if not info.get("has_more"):
            break


# ---------- 报价 ----------

def most_of(videos: int, args, prices: dict[str, Decimal]) -> Decimal:
    """按要的页数全取满时的花费；不知道有几页的按上限算。"""
    if args.all:
        return args.max_spend
    pages = args.pages * videos
    return pages * prices[COMMENTS] + (pages * PER_PAGE * args.reply_pages * prices[REPLIES] if args.replies else 0)


def quote(videos: list[dict], args, prices: dict[str, Decimal], live: bool, saved: int, spent: Decimal) -> None:
    price = prices[COMMENTS]
    print(f"现价：评论每页 {usd(price)}，回复每页 {usd(prices[REPLIES])}（{'刚从公开价目读到' if live else '没读到公开价目，按默认价算'}；出错和超时不收费）")
    for video in videos:
        if args.all:
            print(f"  {video['label']}：拉到最后一页，最多花到 --max-spend {usd(args.max_spend)} 为止")
        else:
            print(f"  {video['label']}：评论 {args.pages} 页（一页最多 {PER_PAGE} 条），最多 {usd(price * args.pages)}")
    if not args.all:
        print(f"  {len(videos)} 条视频，评论合计最多 {usd(price * args.pages * len(videos))}")
    if args.replies:
        print(f"  另加回复：每条有回复的评论再拉最多 {args.reply_pages} 页，每页 {usd(prices[REPLIES])}；拿到评论才知道有几条有回复")
    most = min(most_of(len(videos), args, prices), args.max_spend)
    print(f"这次最多花 {usd(max(most - spent, Decimal(0)))}（--max-spend {usd(args.max_spend)}，到了就停）。")
    if saved:
        print(f"接着上次没取完的：{saved} 页已经取到（{usd(spent)}），不再收费。")


def without_key(price: Decimal) -> None:
    thousand = (Decimal(1000) / PER_PAGE).to_integral_value(rounding=ROUND_CEILING) * price
    print(f"\n导出 1,000 条评论大约 {usd(thousand)}（一页约 20 条，{int(1000 / PER_PAGE)} 页）")
    sample = HERE / "examples" / "7719835639939894554.csv"
    if sample.exists():
        with sample.open(encoding="utf-8-sig", newline="") as file:
            first = next(csv.DictReader(file), None)
        if first:
            print("\n真实输出的一行（examples/7719835639939894554.csv，评论者名字和编号已替换）：")
            for column in ("published_at_beijing", "author_name", "text", "likes", "replies", "ip_location"):
                print(f"  {column:<21} {first.get(column, '')}")
    print(f"\n领 Key（注册可免费试用，不用绑卡）：{SIGN_UP}")
    print("然后 export DATAXAPI_API_KEY=...（或写进 .env），再跑一次同样的命令。")


def videos_from(args, parser) -> list[dict]:
    given = list(args.videos)
    if args.file:
        given += [line.strip() for line in Path(args.file).read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    if not given:
        parser.error("给一条视频链接、分享口令或视频编号，或用 --file 给一个列表")
    found, seen = [], set()
    for text in given:
        text = text.strip()
        if VIDEO_ID.fullmatch(text):
            video = {"label": text, "params": {"id": text}}
        elif IN_LINK.search(text):
            video_id = IN_LINK.search(text).group(1)
            video = {"label": video_id, "params": {"id": video_id}}
        elif "douyin.com" in text:
            video = {"label": text if len(text) <= 60 else text[:57] + "...", "params": {"url": text}}
        else:
            print(f"跳过 {text}：看不出是哪条抖音视频（给视频链接、分享口令或一串数字的视频编号）", file=sys.stderr)
            continue
        key = json.dumps(video["params"], sort_keys=True)
        if key not in seen:
            seen.add(key)
            found.append(video)
    if not found:
        parser.error("没有可用的视频")
    return found


def consent(yes: bool) -> int | None:
    """报价在前，本人同意了才花钱。同意返回 None，否则返回退出码：本人说不取是 0，没有终端可问是 3。"""
    if yes:
        return None
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("没有开始取：同意报价请加 --yes", file=sys.stderr)  # 定时任务里没加的，要能看出来
        return 3
    try:
        said = input("开始吗？输入 y 开始，直接回车不取：").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return 0
    return None if said in ("y", "yes", "是", "好") else 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):  # 存进日志时顺序不乱，终端显示不了的字不报错
        sys.stdout.reconfigure(line_buffering=True, errors="replace")
    parser = argparse.ArgumentParser(description="抖音视频评论批量导出成 CSV（可带回复、可另存 JSON）/ Export Douyin video comments to CSV.")
    parser.add_argument("videos", nargs="*", help="视频链接、分享口令或视频编号，可以给多个")
    parser.add_argument("--file", help="一行一条视频的文本文件")
    parser.add_argument("--pages", type=int, default=5, help="每条视频拉几页评论，一页最多 20 条（默认 5）")
    parser.add_argument("--all", action="store_true", help="拉到最后一页（受 --max-spend 限制）")
    parser.add_argument("--replies", action="store_true", help="同时拉楼中楼回复（每条有回复的评论另算页数）")
    parser.add_argument("--reply-pages", type=int, default=1, help="每条评论拉几页回复（默认 1，最多 20 条）")
    parser.add_argument("--max-spend", type=Decimal, default=Decimal("0.50"), help="整次运行最多花多少美元（默认 0.50）")
    parser.add_argument("--json", action="store_true", help="另存一份接口原样的 JSON")
    parser.add_argument("--out", type=Path, default=Path("out"), help="输出目录（默认 out）")
    parser.add_argument("--dry-run", action="store_true", help="有 Key 也只看计划和花费，不调用")
    parser.add_argument("--yes", action="store_true", help="同意报价，直接开始取")
    parser.add_argument("--resume", action="store_true", help="save and reuse pages in --out from the first run")
    args = parser.parse_args()
    if args.pages < 1 or args.reply_pages < 1 or not args.max_spend.is_finite() or args.max_spend <= 0:
        parser.error("--pages、--reply-pages 至少 1，--max-spend 要大于 0")
    videos = videos_from(args, parser)

    for file in (Path(".env"), HERE / ".env"):
        load_env(file)
    key = os.environ.get("DATAXAPI_API_KEY", "").strip()
    found = {c: price_of(c) for c in (COMMENTS, REPLIES)}
    prices = {c: p for c, (p, _) in found.items()}
    inputs = {k: v for k, v in vars(args).items() if k not in
              ("out", "max_spend", "json", "pages", "reply_pages", "all", "yes")}
    if inputs.get("file"):
        inputs["file"] = Path(args.file).read_text(encoding="utf-8")
    inputs["dry_run"] = False  # 先看报价、再真跑，算同一次
    pages_file = args.out / ".pages.sqlite3" if args.resume else left_over(args.out, [SOURCE, inputs])
    quote(videos, args, prices, all(ok for _, ok in found.values()), *paid_before(pages_file))
    if not key:
        without_key(prices[COMMENTS])
        return 0
    if args.dry_run:
        return 0
    code = consent(args.yes)
    if code is not None:
        return code

    try:
        api = Api(key, Journal(args.out, [SOURCE, inputs], args.max_spend, pages_file.name), prices)
    except Stop as error:
        parser.error(str(error))
    failed: list[str] = []
    for n, video in enumerate(videos, 1):
        print(f"[{n}/{len(videos)}] {video['label']}")
        api.journal.used.clear()  # 两条链接指向同一个视频时，第二遍直接用取到的
        rows, raw, stopped = export(api, video, args)
        if stopped:
            print(f"  没拉完：{stopped}", file=sys.stderr)
            failed.append(video['label'])
        if rows:
            comments = sum(1 for r in rows if r["type"] == "comment")
            paths = save(raw.get("video_id") or f"video-{n}", rows, raw, args.out, args.json)
            print(f"  评论 {comments} 条，回复 {len(rows) - comments} 条，存到 {', '.join(str(p) for p in paths)}")
        if api.halt:
            break
    print(f"调用 {len(api.calls)} 次，共扣费 {usd(api.charged)}。出错和超时不收费。")
    if api.more:
        print(f"{len(api.more)} 条视频后面还有评论，这次按要的页数取到这里：{'、'.join(api.more[:5])}{'……' if len(api.more) > 5 else ''}。要更多就调大 --pages，或加 --all。")
    if args.resume:
        print(f"这个文件夹累计 {usd(api.journal.total)}（含没等到回答、先占着的额度）。")
    api.journal.db.close()
    if failed:
        waiting = len(videos) - n
        print(f"没取全：{len(failed)} 条视频没拉完（{'、'.join(failed[:5])}{'……' if len(failed) > 5 else ''}）"
              + (f"，{waiting} 条视频还没开始" if waiting else "")
              + "。同一条命令再跑一次就接着取，取到的页不再收费；到了上限的，调大 --max-spend（按累计算）。", file=sys.stderr)
        return 1
    if not args.resume:
        pages_file.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main())
