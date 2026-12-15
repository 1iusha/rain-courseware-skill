"""雨课堂（Rain Classroom）课堂课件批量导出

通过已登录 Edge 的 DevTools 协议（CDP），逐节课打开「课堂回顾 → 课件」，
点开「打印课件 → 单个课件 → 打印」，把打印预览页用 Page.printToPDF 存成 PDF，
并用课件的章节标题命名。

前置条件：
  1. Edge 以 --remote-debugging-port=9222 启动，且已在其中登录雨课堂；
     启动命令见 SKILL.md。
  2. 端口可访问：http://127.0.0.1:9222/json/version 返回 200。

用法：
  py fetch_courseware.py --classroom 31924591 --out "C:\\Users\\me\\Desktop\\离散数学课件"
  py fetch_courseware.py --classroom 31924591 --out . --only 第4章 --overwrite
  py fetch_courseware.py --classroom 31924591 --out . --list
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from organize_courseware import page_count  # noqa: E402

CDP = "http://127.0.0.1:9222"
PRINT_URL = "https://www.yuketang.cn/web/print"
LOG_URL = "https://www.yuketang.cn/v2/web/studentLog/{cid}"
REPORT_URL = "https://www.yuketang.cn/v2/web/student-lesson-report/{cid}/{lesson}/{uid}"
LOGS_API = "/v2/api/web/logs/learn/{cid}?actype=-1&page={page}&offset=60&sort=-1"

# 一份能用的课件至少这么多页 / 每页至少这么大；低于此判为「没导全」
MIN_PAGES = 2
MIN_KB = 150
MIN_KB_PER_PAGE = 20

TAB_CLICK = """(()=>{const d=document.querySelector('iframe')&&document.querySelector('iframe').contentDocument;
if(!d) return 'no-frame';
const el=[...d.querySelectorAll('.tab-item')].find(e=>e.textContent.trim()==='\\u8bfe\\u4ef6');
if(!el) return 'no-tab';
el.click(); return 'ok';})()"""

LIST_READY = """(()=>{const d=document.querySelector('iframe')&&document.querySelector('iframe').contentDocument;
if(!d) return 'no-frame';
if(!d.querySelector('.print-btn')||getComputedStyle(d.querySelector('.print-btn')).display==='none') return 'no-print-btn';
const items=[...d.querySelectorAll('.ppt-list-item')];
return items.length?JSON.stringify(items.map(e=>e.querySelector('.ppt-title').textContent.trim())):'no-item';})()"""

# 打印按钮的下拉菜单只认真实鼠标点击，需要把 iframe 内坐标换算到页面坐标
RECT = """(()=>{const f=document.querySelector('iframe');const d=f&&f.contentDocument;
if(!d) return 'null';
const es=[...d.querySelectorAll(%s)];
const e=es[%d]; if(!e) return 'null';
const fr=f.getBoundingClientRect(), r=e.getBoundingClientRect();
return JSON.stringify({x:Math.round(fr.x+r.x+r.width/2), y:Math.round(fr.y+r.y+r.height/2)});})()"""


def real_click(session, selector, index=0):
    """在 iframe 内用真实鼠标事件点击元素（下拉菜单只能这样打开）。"""
    box = session.js(RECT % (json.dumps(selector), index))
    if not box or box == "null":
        return False
    p = json.loads(box)
    if p["x"] <= 0 or p["y"] <= 0:
        return False
    for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
        session.call("Input.dispatchMouseEvent",
                     {"type": kind, "x": p["x"], "y": p["y"], "button": "left", "clickCount": 1})
        time.sleep(0.12)
    return True


def targets():
    return requests.get(CDP + "/json/list", timeout=5).json()


def web_page():
    items = [t for t in targets() if t.get("type") == "page" and str(t.get("url", "")).startswith("http")]
    return items[0]


class Session:
    def __init__(self, ws_url):
        import websocket

        self.ws = websocket.create_connection(ws_url, timeout=60, max_size=256 * 1024 * 1024)
        self.seq = 0

    def call(self, method, params=None, timeout=120):
        self.seq += 1
        mid = self.seq
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.ws.settimeout(max(1.0, deadline - time.time()))
            try:
                data = json.loads(self.ws.recv())
            except Exception:  # noqa: BLE001
                continue
            if data.get("id") == mid:
                if "error" in data:
                    raise RuntimeError("%s: %s" % (method, data["error"]))
                return data.get("result", {})
        raise TimeoutError(method)

    def js(self, expr, await_promise=False, timeout=60):
        res = self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": await_promise, "userGesture": True},
            timeout,
        )
        if "exceptionDetails" in res:
            raise RuntimeError(json.dumps(res["exceptionDetails"])[:300])
        return res["result"].get("value")

    def text(self, path):
        expr = "(async()=>{const r=await fetch(%s,{credentials:'include'});return await r.text()})()" % json.dumps(path)
        return self.js(expr, await_promise=True, timeout=90)


class Browser:
    """浏览器级 CDP：新建 / 关闭标签。"""

    def __init__(self):
        ver = requests.get(CDP + "/json/version", timeout=5).json()
        self.session = Session(ver["webSocketDebuggerUrl"])

    def new_tab(self, url):
        return self.session.call("Target.createTarget", {"url": url}, timeout=30)["targetId"]

    def close(self, target_id):
        try:
            self.session.call("Target.closeTarget", {"targetId": target_id}, timeout=30)
        except Exception:  # noqa: BLE001
            pass

    def tab_ws(self, target_id, timeout=40):
        end = time.time() + timeout
        while time.time() < end:
            for t in targets():
                if t.get("id") == target_id and t.get("webSocketDebuggerUrl"):
                    return t["webSocketDebuggerUrl"]
            time.sleep(1)
        raise RuntimeError("标签未就绪: " + target_id)


def safe_name(text):
    text = re.sub(r"\s+", " ", (text or "").strip())
    return re.sub(r'[\\/:*?"<>|]+', "-", text) or "课件"


def collect_lessons(session, cid):
    """用课堂日志接口拿到每节课的 (lesson_id, uid) 与标题。"""
    acts, page = [], 0
    while page < 5:
        raw = session.text(LOGS_API.format(cid=cid, page=page))
        if not raw.strip():
            raise RuntimeError("课堂日志接口无返回，确认调试窗口里已登录雨课堂")
        j = json.loads(raw)
        data = j.get("data") or {}
        batch = data.get("activities") or []
        if not batch:
            break
        acts.extend(batch)
        if not data.get("has_more"):
            break
        page += 1
    return [a for a in acts if a.get("type") == 14 and a.get("courseware_id")]


def open_driver(browser, cid):
    """开一个课堂日志页当接口驱动标签，保证同源且带登录态。"""
    tab_id = browser.new_tab(LOG_URL.format(cid=cid))
    session = Session(browser.tab_ws(tab_id))
    end = time.time() + 40
    while time.time() < end:
        try:
            if session.js("location.host") == "www.yuketang.cn":
                time.sleep(3)
                return tab_id, session
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
        session = Session(browser.tab_ws(tab_id))
    raise RuntimeError("课堂日志页打开失败，检查网络或登录状态")


def open_print_tab(browser, tab_id, index, timeout=40):
    """点击第 index 个课件的「打印」，返回新标签 id。"""
    before = {t["id"] for t in targets()}
    for _ in range(3):
        if not real_click(Session(browser.tab_ws(tab_id)), ".ppt-print", index):
            return None
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(1.5)
            fresh = [t for t in targets() if t["id"] not in before and PRINT_URL in t.get("url", "")]
            if fresh:
                return fresh[0]["id"]
    return None


def pdf_ok(path):
    """校验已存在的 PDF 是否可用：页数够、体积够、不是只有封面的空壳。"""
    if not os.path.exists(path):
        return False
    pages, _ = page_count(path)
    size = os.path.getsize(path)
    if pages < MIN_PAGES or size < MIN_KB * 1024:
        return False
    return size / 1024.0 / pages >= MIN_KB_PER_PAGE


def save_pdf(browser, print_tab_id, path, attempts=2):
    """打印成 PDF 并校验；页数最多的一次留下，仍然不合格就删掉。

    返回 (字节数, 页数)；失败返回 (0, 0)。
    """
    best = (0, 0, None)
    for attempt in range(max(1, attempts)):
        if attempt:
            print("  页数偏少，重试第 %d 次…" % attempt, flush=True)
        session = Session(browser.tab_ws(print_tab_id))
        for _ in range(30):
            time.sleep(1.5)
            try:
                if (session.js("document.querySelectorAll('img').length") or 0) > 0:
                    break
            except Exception:  # noqa: BLE001
                session = Session(browser.tab_ws(print_tab_id))
        time.sleep(2)
        pdf = session.call(
            "Page.printToPDF",
            {"printBackground": True, "preferCSSPageSize": True,
             "marginTop": 0, "marginBottom": 0, "marginLeft": 0, "marginRight": 0},
            timeout=300,
        )
        data = base64.b64decode(pdf["data"])
        tmp = "%s.part%d" % (path, attempt)  # 每次重打用独立临时文件，避免覆盖上一份
        with open(tmp, "wb") as fh:
            fh.write(data)
        pages, _ = page_count(tmp)
        if pages > best[0]:
            if best[2]:
                try:
                    os.remove(best[2])
                except OSError:
                    pass
            best = (pages, len(data), tmp)
        else:
            try:
                os.remove(tmp)
            except OSError:
                pass
        if pages >= MIN_PAGES and len(data) / 1024.0 / max(pages, 1) >= MIN_KB_PER_PAGE:
            break

    pages, size, tmp = best
    if not tmp:
        return 0, 0
    os.replace(tmp, path)
    if pages < MIN_PAGES or size < MIN_KB * 1024 or size / 1024.0 / pages < MIN_KB_PER_PAGE:
        os.remove(path)
        return 0, pages
    return size, pages


def pick_name(courseware, lesson_title, used):
    """课件标题优先；重名时改用课堂名；仍重名再追加「-2」「-3」。"""
    base = courseware
    if base in used and lesson_title and lesson_title != base:
        # 课堂名自己可能就被加了「 -2」（重复上传的课堂），先还原再当标题用
        base = re.sub(r"\s+-\s*\d+$", "", lesson_title) or lesson_title
    stem = re.sub(r"\s+-\s*\d+$", "", base)
    name, k = base, 2
    while name in used:
        name, k = "%s -%d" % (stem, k), k + 1
    used[name] = used.get(name, 0) + 1
    return name


def fetch_with_retry(browser, open_fn, pdf_path, retries):
    """打开打印页 + 保存，失败重试。返回 (字节数, 页数)，失败返回 (0, 0)。"""
    for attempt in range(max(1, retries)):
        print_tab = open_fn()
        if not print_tab:
            print("  打印页未打开，重试 %d/%d" % (attempt + 1, retries), flush=True)
            time.sleep(2)
            continue
        try:
            size, pages = save_pdf(browser, print_tab, pdf_path)
        finally:
            browser.close(print_tab)
        if size:
            return size, pages
        print("  导出结果不合格（%d 页），重试 %d/%d" % (pages, attempt + 1, retries), flush=True)
    return 0, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classroom", required=True)
    ap.add_argument("--out", default=".")
    ap.add_argument("--only", default="")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--retries", type=int, default=3, help="单个课件失败重试次数，默认 3")
    ap.add_argument("--organize", action="store_true", help="下载完自动跑 organize_courseware.py 整理目录")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    browser = Browser()
    lessons = []
    for attempt in range(3):
        driver_id, session = open_driver(browser, args.classroom)
        try:
            lessons = collect_lessons(session, args.classroom)
        finally:
            browser.close(driver_id)
        if lessons:
            break
        print("课堂列表为空，重试 %d/3" % (attempt + 1), flush=True)
        time.sleep(3)
    lessons.sort(key=lambda a: a.get("create_time") or 0)
    print("课堂总数: %d" % len(lessons), flush=True)

    used = {}
    for lesson in lessons:
        title = safe_name(lesson.get("title"))
        if args.only and args.only not in title:
            continue
        url = REPORT_URL.format(cid=args.classroom, lesson=lesson["courseware_id"], uid=lesson["id"])
        tab_id = browser.new_tab(url)
        try:
            tab = Session(browser.tab_ws(tab_id))
            names, single_tab, clicks = None, None, 0
            for _ in range(15):
                time.sleep(2)
                try:
                    tab.js(TAB_CLICK)
                    time.sleep(1)
                    state = tab.js(LIST_READY)
                    if not str(state).startswith("[") and clicks < 3:
                        clicks += 1
                        before = {t["id"] for t in targets()}
                        real_click(tab, ".print-btn")
                        time.sleep(3)
                        state = tab.js(LIST_READY)
                        if not str(state).startswith("["):
                            # 只有一份课件时不会展开下拉，点击直接打开打印页
                            fresh = [t for t in targets()
                                     if t["id"] not in before and PRINT_URL in t.get("url", "")]
                            if fresh:
                                single_tab = fresh[0]["id"]
                                break
                except Exception:  # noqa: BLE001
                    state = "no-frame"
                if str(state).startswith("["):
                    names = json.loads(state)
                    break

            if single_tab:
                name = pick_name(title, title, used)
                if not args.list:
                    pdf_path = os.path.join(args.out, name + ".pdf")
                    if pdf_ok(pdf_path) and not args.overwrite:
                        print("已存在，跳过: %s" % name, flush=True)
                        browser.close(single_tab)
                    else:
                        try:
                            size, pages = save_pdf(browser, single_tab, pdf_path, args.retries)
                        finally:
                            browser.close(single_tab)
                        if size:
                            print("完成: %s  %d 页 %d KB" % (name, pages, size // 1024), flush=True)
                        else:
                            print("失败（未导全）: %s" % name, flush=True)
                else:
                    print("%s -> [%s]" % (title, title), flush=True)
                continue

            if not names:
                print("跳过（无课件）: %s" % title, flush=True)
                continue
            if args.list:
                print("%s -> %s" % (title, names), flush=True)
                continue

            for idx, raw_name in enumerate(names):
                name = pick_name(safe_name(raw_name), title, used)
                pdf_path = os.path.join(args.out, name + ".pdf")
                if pdf_ok(pdf_path) and not args.overwrite:
                    print("已存在，跳过: %s" % name, flush=True)
                    continue
                if not str(tab.js(LIST_READY) or "").startswith("["):
                    real_click(tab, ".print-btn")
                    time.sleep(2)

                def opener(tab_id=tab_id, idx=idx):
                    return open_print_tab(browser, tab_id, idx)

                size, pages = fetch_with_retry(browser, opener, pdf_path, args.retries)
                if size:
                    print("完成: %s  %d 页 %d KB" % (name, pages, size // 1024), flush=True)
                else:
                    print("失败（未导全）: %s" % name, flush=True)
        finally:
            browser.close(tab_id)

    print("输出目录: %s" % os.path.abspath(args.out), flush=True)
    if args.organize and not args.list:
        organize = os.path.join(os.path.dirname(os.path.abspath(__file__)), "organize_courseware.py")
        subprocess.call([sys.executable, organize, "--dir", args.out, "--apply"])


if __name__ == "__main__":
    sys.exit(main())
