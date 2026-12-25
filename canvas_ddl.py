"""Read Canvas assignments into the local board; never exports browser cookies."""
from __future__ import annotations

import argparse
import html as html_module
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE_URL = "https://canvas.tongji.edu.cn"
WORKSPACE = Path(__file__).resolve().parent / "data"
TZ_CN = timezone(timedelta(hours=8))
_HTTP = None


class CanvasError(RuntimeError):
    pass


class SignInRequired(CanvasError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _check_url(url):
    u = urlsplit(url)
    if (u.scheme != "https" or u.netloc != "canvas.tongji.edu.cn" or
            not u.path.startswith("/api/v1/") or u.fragment):
        raise CanvasError("只允许同济 Canvas 的 HTTPS API。")


def api_get(path, params=None):
    url = BASE_URL + path
    if params:
        url += "?" + urlencode(params, doseq=True)
    items = []
    for _ in range(40):
        _check_url(url)
        status, headers, body = _HTTP(url)
        if status in (301, 302, 303, 307, 308, 401):
            raise SignInRequired("请在学校登录窗口完成身份验证；若使用 API 令牌，请确认有效期。")
        if status != 200:
            raise CanvasError(f"Canvas HTTP {status}")
        try:
            obj = json.loads(body)
        except ValueError as err:
            raise CanvasError("Canvas 没有返回预期的 JSON。") from err
        if not isinstance(obj, list):
            return obj, headers
        items.extend(obj)
        url = _next_link(headers.get("link", ""))
        if not url:
            return items, headers
    raise CanvasError("分页超过保护上限，保留上次完整快照。")


def token_http(token):
    opener = build_opener(NoRedirect())
    def get(url):
        req = Request(url, headers={"Accept": "application/json", "Authorization": "Bearer " + token})
        try:
            with opener.open(req, timeout=20) as res:
                return res.status, {k.lower(): v for k, v in res.headers.items()}, res.read()
        except HTTPError as err:
            try:
                return err.code, {}, b""
            finally:
                err.close()
    return get

def _next_link(link_header: str) -> str:
    for part in link_header.split(","):
        seg = part.split(";")
        if len(seg) >= 2 and 'rel="next"' in seg[1]:
            return seg[0].strip().strip("<>")
    return ""


def parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def clean_course_name(raw: str) -> str:
    """课程名末尾常带教务课程号（如「示例课程 0000」），显示时去掉。"""
    return re.sub(r"\s+\d{4,}\s*$", "", raw).strip() or raw


# ---- 公告里的 DDL 解析 -------------------------------------------------

DEADLINE_HINTS = ("截止", "截至", "ddl", "deadline", "之前", "前提交",
                  "前交", "上交", "提交时间", "前完成")

DATE_PAT = re.compile(
    r"(?:(?P<y>20\d{2})\s*[年/\-])?\s*(?P<m>\d{1,2})\s*[月/\-]\s*(?P<d>\d{1,2})\s*日?"
)
TIME_PAT = re.compile(r"(?P<H>\d{1,2})\s*[:：]\s*(?P<M>\d{2})")
WEEKDAY_PAT = re.compile(r"[（(]\s*周[一二三四五六日天]\s*[）)]")
# 相对时间表达：解析不了，但必须让人知道"这里有个时间点我没懂"
RELATIVE_PAT = re.compile(
    r"(明天|后天|今天|本周[一二三四五六日天]?|这周|下周[一二三四五六日天]?|"
    r"下个月|月底|月末|月初|第\s*\d+\s*周|本学期第\s*\d+\s*周)")


def find_relative_times(text: str) -> list[str]:
    """找出正文里的相对时间词，返回原句片段供人工判断。

    只保留片段里同时出现"交/提交/截止/携带"等动作词的，否则像
    「第 8 周至第 12 周」这种课表说明会变成噪音。
    """
    ACTION = ("提交", "交", "截止", "携带", "前", "上传", "发送")
    out: list[str] = []
    for m in RELATIVE_PAT.finditer(text):
        s = re.sub(r"\s+", " ", text[max(0, m.start() - 18):m.end() + 18]).strip()
        if not any(a in s for a in ACTION):
            continue
        if s not in out:
            out.append(s)
    return out[:2]


_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}


def resolve_relative_times(text: str, base: datetime) -> list[tuple[datetime, str, str]]:
    """把「明天」「下周三」「月底」这类相对时间换算成绝对时间。

    基准是公告的发布时间，不是"现在" —— 一条 9 月发的「明天交」指的
    是 9 月的明天，按现在算会凭空造出一个假 DDL。

    返回 [(绝对时间, 原句片段, 命中的相对词)]。第 N 周这类需要校历的
    表达不在此处理，仍走人工确认。
    """
    out: list[tuple[datetime, str, str]] = []
    seen: set[str] = set()

    def nearby_time(start: int, end: int) -> tuple[int, int]:
        tm = TIME_PAT.search(text[end:end + 20])
        if tm:
            hh, mm = int(tm.group("H")), int(tm.group("M"))
            if hh <= 23 and mm <= 59:
                return hh, mm
        return 23, 59

    def add(target: datetime, word: str, start: int, end: int) -> None:
        hh, mm = nearby_time(start, end)
        due = target.replace(hour=hh, minute=mm, second=0, microsecond=0)
        key = due.strftime("%Y-%m-%d %H:%M")
        if key in seen:
            return
        seen.add(key)
        snippet = re.sub(r"\s+", " ", text[max(0, start - 22):end + 22]).strip()
        out.append((due, snippet, word))

    for m in RELATIVE_PAT.finditer(text):
        word = m.group(0)
        day = base
        target: datetime | None = None

        if word in ("今天", "今日"):
            target = day
        elif word == "明天":
            target = day + timedelta(days=1)
        elif word == "后天":
            target = day + timedelta(days=2)
        elif word in ("月底", "月末"):
            nxt = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
            target = nxt - timedelta(days=1)
        elif word == "月初":
            target = day.replace(day=1)
        elif word.startswith(("本周", "这周")):
            w = word[-1]
            if w in _WEEKDAY:
                target = day + timedelta(days=_WEEKDAY[w] - day.weekday())
        elif word.startswith("下周"):
            w = word[-1]
            if w in _WEEKDAY:
                nxt_mon = day + timedelta(days=7 - day.weekday())
                target = nxt_mon + timedelta(days=_WEEKDAY[w])

        if target is not None:
            add(target, word, m.start(), m.end())

    return out


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw or "")
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", raw)
    txt = re.sub(r"<[^>]+>", " ", raw)
    txt = html_module.unescape(txt)
    txt = txt.replace("\u00a0", " ")
    return re.sub(r"[ \t]+", " ", txt).strip()


def extract_deadlines(text: str, now: datetime, lookback: int = 45) -> list[tuple[datetime, str]]:
    """从一段中文公告里找出「截止」类日期时间。

    只看日期附近（前 45 / 后 30 字）出现截止关键词的匹配，避免把正文里的
    无关日期当成 DDL。没有写时间的按当天 23:59 处理。
    """
    out: list[tuple[datetime, str]] = []
    seen: set[str] = set()

    # 链接里的 /2021/08/24 之类会被误当成日期，先抹掉
    text = re.sub(r"https?://\S+", " ", text)

    for mt in DATE_PAT.finditer(text):
        m, d = int(mt.group("m")), int(mt.group("d"))
        if not (1 <= m <= 12 and 1 <= d <= 31):
            continue

        lo = max(0, mt.start() - 45)
        hi = min(len(text), mt.end() + 30)
        ctx = text[lo:hi].lower()
        if not any(h in ctx for h in DEADLINE_HINTS):
            continue

        hh, mm = 23, 59
        tm = TIME_PAT.search(text[mt.end():mt.end() + 24])
        if tm:
            hh, mm = int(tm.group("H")), int(tm.group("M"))
            if hh > 23 or mm > 59:
                hh, mm = 23, 59

        year = int(mt.group("y")) if mt.group("y") else now.year
        try:
            due = datetime(year, m, d, hh, mm, tzinfo=TZ_CN)
        except ValueError:
            continue
        # 公告常跨年（12 月发、说的却是次年 1 月），落后太多就顺延一年
        if due < now - timedelta(days=lookback):
            try:
                due = due.replace(year=due.year + 1)
            except ValueError:
                continue

        key = due.strftime("%Y-%m-%d %H:%M")
        if key in seen:
            continue
        seen.add(key)

        snippet = re.sub(r"\s+", " ", text[max(0, mt.start() - 30):mt.end() + 30]).strip()
        out.append((due, snippet))

    return out


def _row(course: str, name: str, due: datetime | None, now: datetime,
         submitted: bool, url: str | None, **extra) -> dict:
    row = {
        "course": course,
        "name": name,
        "due_at": due.isoformat() if due else None,
        "due_local": due.astimezone(TZ_CN).strftime("%m-%d %H:%M") if due else "无 DDL",
        "days_left": round((due - now).total_seconds() / 86400, 2) if due else None,
        "html_url": url,
        "submitted": submitted,
        "source": "assignment",
        "body": "",
    }
    row.update(extra)
    return row


def fetch_assignments(days: int, overdue_days: int = 14,
                      announcements: bool = True, ann_days: int = 60,
                      fast: bool = False) -> dict:
    courses, _ = api_get(
        "/api/v1/courses",
        {"enrollment_state": "active", "per_page": 100,
         "include[]": ["term", "total_students"]},
    )

    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=days)
    rows: list[dict] = []
    overdue: list[dict] = []
    no_due: list[dict] = []
    submitted_rows: list[dict] = []
    ann_rows: list[dict] = []
    course_names: dict[int, str] = {}
    coverage: dict = {"empty_courses": [], "attachment_warnings": [],
                      "skipped_topics": [], "relative_warnings": []}

    for c in courses:
        cid = c.get("id")
        if cid is None:
            continue
        name = clean_course_name(c.get("name") or c.get("course_code") or str(cid))
        course_names[cid] = name

        # ---- 作业 ----
        try:
            # 这个实例的 bucket=upcoming/future 服务端筛选不可靠（会漏掉确实
            # 到期的作业），因此拉全量后本地过滤。
            assignments, _ = api_get(
                "/api/v1/courses/%s/assignments" % cid,
                {"per_page": 100, "include[]": ["submission"]},
            )
        except SignInRequired:
            raise
        except CanvasError as e:
            print("  ! 跳过课程 %s 作业: %s" % (name, e), file=sys.stderr)
            assignments = []

        for a in assignments:
            # 老师经常只填「可供使用的截止日期」(lock_at) 而不填 due_at，
            # 界面上照样显示为提交截止，所以两个都要认。
            due = parse_dt(a.get("due_at")) or parse_dt(a.get("lock_at"))
            has_due = parse_dt(a.get("due_at")) is not None
            sub = a.get("submission") or {}
            submitted = bool(
                sub.get("submitted_at")
                or sub.get("workflow_state") in ("submitted", "graded", "pending_review")
                or sub.get("excused")
            )
            row = _row(name, (a.get("name") or "(未命名)").strip(), due, now,
                       submitted, a.get("html_url"),
                       points=a.get("points_possible"),
                       type=a.get("submission_types") or [],
                       due_kind="due" if has_due else ("lock" if due else "none"))
            # 作业说明：卡片展开时显示，纯文本，截断避免 JSON 过大
            row["body"] = html_to_text(a.get("description") or "")[:1500]

            if submitted:
                # 已提交的不再出现在待办列表里，只计数用于展示
                submitted_rows.append(row)
            elif due is None:
                no_due.append(row)
            elif now <= due <= horizon:
                rows.append(row)
            elif due > horizon:
                coverage["beyond_horizon"] = coverage.get("beyond_horizon", 0) + 1
            elif due >= now - timedelta(days=overdue_days):
                overdue.append(row)

        if not assignments:
            coverage.setdefault("empty_courses", []).append(name)
        else:
            coverage["assignments_seen"] = coverage.get("assignments_seen", 0) + len(assignments)

        # ---- 公告 ----
        if not announcements:
            continue
        try:
            topics, _ = api_get(
                "/api/v1/courses/%s/discussion_topics" % cid,
                {"only_announcements": "true", "per_page": 50},
            )
        except SignInRequired:
            raise
        except CanvasError as e:
            print("  ! 跳过课程 %s 公告: %s" % (name, e), file=sys.stderr)
            continue

        if len(topics) > 20:
            coverage.setdefault("skipped_topics", []).append(
                "%s（%d 条公告，只看了最新 20 条）" % (name, len(topics)))

        # 公告详情是整轮里最耗时的一段（每门课最多 20 次请求）。
        # --fast 时并发预取，后续循环直接读缓存。
        detail_cache: dict = {}
        if fast:
            wanted = []
            for t in topics[:20]:
                posted = parse_dt(t.get("posted_at"))
                if posted and (now - posted).days > ann_days:
                    continue
                wanted.append(t["id"])

            def grab(tid):
                try:
                    payload, _ = api_get(
                        "/api/v1/courses/%s/discussion_topics/%s" % (cid, tid))
                    return tid, payload
                except SignInRequired:
                    raise
                except CanvasError:
                    return tid, None

            if wanted:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for tid, payload in pool.map(grab, wanted):
                        detail_cache[tid] = payload

        for t in topics[:20]:
            posted = parse_dt(t.get("posted_at"))
            if posted and (now - posted).days > ann_days:
                continue
            if fast:
                detail = detail_cache.get(t["id"])
                if detail is None:
                    continue
            else:
                try:
                    detail, _ = api_get(
                        "/api/v1/courses/%s/discussion_topics/%s" % (cid, t["id"])
                    )
                except SignInRequired:
                    raise
                except CanvasError:
                    continue
            text = html_to_text(detail.get("message") or "")
            coverage["announcements_scanned"] = coverage.get("announcements_scanned", 0) + 1
            if not text:
                continue
            hits = extract_deadlines(text, now)
            # 公告带附件但正文没解析出日期 —— 日期可能在附件里。
            # 只在正文提到截止/提交/日期时才提示，避免"扫码加群"这类噪音。
            if not hits and detail.get("attachments"):
                looks_relevant = any(h in text.lower() for h in DEADLINE_HINTS)
                if looks_relevant:
                    coverage.setdefault("attachment_warnings", []).append(
                        "%s / %s" % (name, (t.get("title") or "")[:24]))

            # 相对时间：以「发布日」为基准换算，「明天」= 发布次日。
            # 9 月发的「明天交」换算出来是 9 月，自然被下面的时间窗滤掉，
            # 不会凭空造出一个假 DDL。
            abs_times = [h[0] for h in hits]
            resolved_words: set[str] = set()
            for due, snippet, word in resolve_relative_times(text, posted or now):
                resolved_words.add(word)
                if not (now <= due <= horizon):
                    continue
                if any(abs((due - a).total_seconds()) < 86400 for a in abs_times):
                    continue  # 同一公告已有绝对日期，不重复
                ann_rows.append(_row(
                    name, (t.get("title") or "(无标题公告)").strip(), due, now,
                    submitted=False, url=t.get("html_url"),
                    source="relative", snippet=snippet, relative_word=word,
                    body=text[:1500], posted_at=t.get("posted_at"),
                ))
            # 没换算出来的（如「第 14 周」需要校历），留给人工确认
            leftover = [s for s in find_relative_times(text)
                        if not any(w in s for w in resolved_words)]
            if leftover and not hits:
                coverage.setdefault("relative_warnings", []).append({
                    "course": name,
                    "title": (t.get("title") or "")[:24],
                    "snippet": leftover[0],
                })
            for due, snippet in hits:
                if not (now <= due <= horizon):
                    continue
                ann_rows.append(_row(
                    name, (t.get("title") or "(无标题公告)").strip(), due, now,
                    submitted=False, url=t.get("html_url"),
                    source="announcement", snippet=snippet,
                    body=text[:1500], posted_at=t.get("posted_at"),
                ))

    # 公告里同一门课同一时间点只保留一条
    dedup: dict[tuple, dict] = {}
    for r in ann_rows:
        key = (r["course"], r["due_at"])
        if key not in dedup:
            dedup[key] = r
    ann_rows = list(dedup.values())

    rows.sort(key=lambda r: r["due_at"])
    ann_rows.sort(key=lambda r: r["due_at"])
    overdue.sort(key=lambda r: r["due_at"], reverse=True)
    return {
        "generated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "base_url": BASE_URL,
        "horizon_days": days,
        "count": len(rows),
        "assignments": rows,
        "announcement_count": len(ann_rows),
        "announcements": ann_rows,
        "overdue_count": len(overdue),
        "overdue": overdue,
        "no_due_count": len(no_due),
        "no_due": no_due,
        "submitted_count": len(submitted_rows),
        "submitted": submitted_rows,
        "courses_checked": len(course_names),
        "coverage": coverage,
    }


def collect(http_get):
    global _HTTP
    _HTTP = http_get
    # Browser APIRequestContext is tied to its thread; no concurrent requests.
    snapshot = fetch_assignments(45, 14, fast=False)
    WORKSPACE.mkdir(exist_ok=True)
    tmp = WORKSPACE / "canvas_ddl.json.tmp"
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    tmp.replace(WORKSPACE / "canvas_ddl.json")


def browser_collect(interactive):
    from playwright.sync_api import sync_playwright
    profile = WORKSPACE / "canvas-browser"
    if not interactive and not profile.is_dir():
        raise SignInRequired("请先登录。")
    with sync_playwright() as pw:
        options = {"headless": not interactive}
        if sys.platform == "win32":
            options["channel"] = "msedge"
        ctx = pw.chromium.launch_persistent_context(str(profile), **options)
        try:
            def get(url):
                res = ctx.request.get(url, max_redirects=0, timeout=20000,
                                      headers={"Accept": "application/json"})
                try:
                    return res.status, res.headers, res.body()
                finally:
                    res.dispose()
            if interactive:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(BASE_URL, wait_until="domcontentloaded")
                # Sign-in and any second factor are always completed by the user.
                for _ in range(140):
                    if not ctx.pages:
                        raise SignInRequired("登录窗口已关闭。")
                    if (urlsplit(page.url).hostname == "canvas.tongji.edu.cn" and
                            get(BASE_URL + "/api/v1/users/self/profile")[0] == 200):
                        break
                    page.wait_for_timeout(1500)
                else:
                    raise SignInRequired("等待登录超时。")
            collect(get)
        finally:
            ctx.close()


def main():
    ap = argparse.ArgumentParser(description="同步 Canvas 到本机作业看板")
    ap.add_argument("--login", action="store_true", help="打开专用浏览器窗口供本人登录")
    args = ap.parse_args()
    tok = os.getenv("CANVAS_TOKEN", "").strip()
    try:
        if tok and not args.login:
            collect(token_http(tok))
        else:
            browser_collect(args.login)
    except SignInRequired:
        return 5
    except ImportError:
        return 6
    except Exception:
        # Do not leak exception URLs, identifiers, session headers or course text.
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
