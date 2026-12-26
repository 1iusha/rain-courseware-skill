"""雨课堂课件目录整理：完整性校验 / 空壳识别 / 内容去重 / 章节命名。

配合 fetch_courseware.py 使用：下载完成后跑一遍，把目录整理干净。
默认只打印计划（dry-run），加 --apply 才真的隔离和改名。

用法：
  py organize_courseware.py --dir "C:\\Users\\me\\Desktop\\离散数学课件"
  py organize_courseware.py --dir . --apply
  py organize_courseware.py --dir . --apply --name-map names.json

判定规则：
  1. 页数、总体积或每页体积不足的文件需要人工复核。
  2. 同组字节相同或 --content 下至少 90% 页面被更长版本覆盖时，优先保留完整版本。
  3. 命名：去掉脚本导出重名时追加的 " -2"、" -3"；仍重名则保留序号。
     需要按小节细分时用 --name-map 指定「原文件名 -> 新文件名」。
"""

import argparse
import hashlib
import importlib
import json
import os
import re
import sys
import tempfile

# fetch_courseware.py 重名时追加的后缀："xxx -2"（有空格）。
# 注意不要动 "离散数学-4"、"离散数学（2）" 这类：中文括号/无空格连字符是课件原名的一部分，
# 它们往往是同一章的不同分段，当成重复删掉会丢内容。
ARTIFACT_RE = re.compile(r"(?:\s+-\s*\d+)+$")


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def page_count(path):
    """优先 pypdf，其次 PyMuPDF，最后正则兜底。返回 (页数, 来源)。"""
    for mod in ("pypdf", "PyPDF2"):
        try:
            reader = importlib.import_module(mod).PdfReader(path)
            return len(reader.pages), mod
        except Exception:  # noqa: BLE001
            pass
    try:
        import pymupdf as fitz

        doc = fitz.open(path)
        n = doc.page_count
        doc.close()
        return n, "pymupdf"
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        # printToPDF 生成的 PDF 结构固定，直接数 "/Type /Page"（排除 /Pages）最可靠
        return len(re.findall(rb"/Type\s*/Page[^s]", data)), "regex"
    except Exception:  # noqa: BLE001
        return 0, "none"


def fingerprint(path, zoom=0.06):
    """每页缩略图的灰度向量（已去均值、归一化），用于判断两份 PDF 是否同一份课件。"""
    try:
        import pymupdf as fitz
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    try:
        doc = fitz.open(path)
    except Exception:  # noqa: BLE001
        return None
    rows = []
    for page in doc:
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csGRAY)
        vec = np.frombuffer(pix.samples, dtype=np.uint8).astype(np.float32)
        vec = vec - vec.mean()
        norm = np.linalg.norm(vec)
        rows.append(vec / norm if norm > 1e-6 else vec)
    doc.close()
    return np.array(rows) if len({row.size for row in rows}) == 1 else None


def overlap_ratio(fp_a, fp_b, threshold=0.98):
    """A 中有多少比例的页面能在 B 里找到近乎相同的一页。"""
    if fp_a is None or fp_b is None or len(fp_a) == 0 or len(fp_b) == 0:
        return 0.0
    if fp_a.shape[1] != fp_b.shape[1]:
        return 0.0
    best = (fp_a @ fp_b.T).max(axis=1)
    return float((best > threshold).mean())


def canonical(name):
    return ARTIFACT_RE.sub("", name).strip() or name


def scan(folder):
    files = []
    for entry in sorted(os.listdir(folder)):
        path = os.path.join(folder, entry)
        if not entry.lower().endswith(".pdf") or not os.path.isfile(path):
            continue
        pages, source = page_count(path)
        size = os.path.getsize(path)
        item = {
            "name": entry[:-4],
            "file": entry,
            "path": path,
            "pages": pages,
            "bytes": size,
            "kb": size / 1024.0,
            "kb_per_page": (size / 1024.0 / pages) if pages else 0.0,
            "counted_by": source,
            "sha": sha256(path),
            "group": canonical(entry[:-4]),
        }
        files.append(item)
    return files


def mark_quality(files, min_kb, min_pages, min_kb_per_page):
    for f in files:
        reasons = []
        if f["bytes"] == 0:
            reasons.append("空文件")
        elif f["pages"] <= 0:
            reasons.append("不是有效 PDF")
        elif f["pages"] < min_pages:
            reasons.append("只有 %d 页" % f["pages"])
        elif f["kb"] < min_kb:
            reasons.append("仅 %.0fKB" % f["kb"])
        elif f["kb_per_page"] < min_kb_per_page:
            reasons.append("每页仅 %.0fKB，疑似未加载完" % f["kb_per_page"])
        f["shell_reasons"] = reasons
        f["status"] = "待复核" if reasons else "完整"


def group_and_dedup(files, use_content, overlap):
    """同组（去掉 -2 后缀后同名）内部去重，返回 {file: 隔离理由}。"""
    groups = {}
    for f in files:
        groups.setdefault(f["group"], []).append(f)

    drops = {}
    for name, members in groups.items():
        # 1) 字节完全相同
        by_sha = {}
        for f in members:
            by_sha.setdefault(f["sha"], []).append(f)
        for same in by_sha.values():
            if len(same) > 1:
                same.sort(key=lambda x: (x["name"] != x["group"], x["file"]))
                for f in same[1:]:
                    drops[f["file"]] = "与 %s 字节完全相同" % same[0]["file"]

        alive = [f for f in members if f["file"] not in drops]
        # 2) 内容被更大的同组文件覆盖
        if use_content and len(alive) > 1:
            for f in alive:
                f["fp"] = fingerprint(f["path"]) if f["pages"] > 0 else None
            for small in sorted(alive, key=lambda x: (x["pages"], x["bytes"])):
                if small["file"] in drops or small["fp"] is None:
                    continue
                for big in sorted(alive, key=lambda x: (-x["pages"], -x["bytes"])):
                    if big["file"] == small["file"] or big["fp"] is None or big["pages"] <= small["pages"]:
                        continue
                    ratio = overlap_ratio(small["fp"], big["fp"], overlap)
                    if ratio >= 0.9:
                        drops[small["file"]] = "%.0f%% 页面已被 %s 覆盖" % (ratio * 100, big["file"])
                        break

        # 3) 单页或小文件可能未导全，移到待复核目录
        for f in members:
            if f["file"] in drops or f["status"] != "待复核":
                continue
            drops[f["file"]] = "疑似不完整（%s）" % "、".join(f["shell_reasons"])
    return drops


def plan_names(files, drops, name_map):
    """给保留下来的文件分配最终文件名。

    只有两种情况会改名：
      1. 同一组的其它版本都已移出 —— 去掉 " -2" 后缀，恢复成干净的章节名；
      2. 用户在 --name-map 里显式指定。
    同组还有多份（同一章被拆成上/下两段）时保持原名，避免凭空捏造章节号。
    """
    survivors = {}
    for f in files:
        if f["file"] not in drops:
            survivors.setdefault(f["group"], []).append(f)

    result, used = {}, set()
    for f in files:
        if f["file"] in drops:
            continue
        if f["file"] in name_map:
            target = name_map[f["file"]]
        elif len(survivors[f["group"]]) == 1:
            target = f["group"]
        else:
            target = f["name"]
        target = re.sub(r"\s+", " ", target).strip()
        target = re.sub(r'[\\/:*?"<>|]+', "-", target)
        target = re.sub(r"(?i)\.pdf$", "", target).rstrip(" .")
        if not target:
            raise ValueError("文件名不能为空")
        base, k = target, 2
        while target.casefold() in used:
            target = "%s -%d" % (base, k)
            k += 1
        used.add(target.casefold())
        result[f["file"]] = target
    return result


def main():
    ap = argparse.ArgumentParser(description="整理雨课堂导出的课件目录")
    ap.add_argument("--dir", required=True, help="课件目录")
    ap.add_argument("--apply", action="store_true", help="真的隔离/改名（默认只打印计划）")
    ap.add_argument("--min-kb", type=float, default=150, help="整份 PDF 最小体积，默认 150")
    ap.add_argument("--min-pages", type=int, default=2, help="最少页数，默认 2")
    ap.add_argument("--min-kb-per-page", type=float, default=20, help="每页最小体积，默认 20KB")
    ap.add_argument("--content", action="store_true",
                    help="额外做页面内容比对（需要 pymupdf + numpy），能识别同一份课件的残缺版本")
    ap.add_argument("--overlap", type=float, default=0.98, help="页面判为同一页的相似度阈值")
    ap.add_argument("--name-map", default="", help="JSON：{\"原文件名.pdf\": \"新文件名\"}")
    ap.add_argument("--json", default="", help="把结果写成 JSON")
    args = ap.parse_args()

    folder = os.path.abspath(args.dir)
    if not os.path.isdir(folder):
        print("目录不存在: %s" % folder)
        return 2

    name_map = {}
    if args.name_map:
        # PowerShell 的 Set-Content -Encoding UTF8 会写 BOM，用 utf-8-sig 兼容
        with open(args.name_map, encoding="utf-8-sig") as fh:
            name_map = json.load(fh)

    if args.json and (args.json.lower().endswith(".pdf") or
                      (args.name_map and os.path.realpath(args.name_map) == os.path.realpath(args.json))):
        ap.error("报告路径不能覆盖 PDF 或命名表")
    if not 0 < args.overlap <= 1:
        ap.error("--overlap 应在 (0, 1] 内")
    if args.content:
        try:
            import pymupdf
            import numpy
        except ImportError:
            ap.error("--content 需要 python -m pip install pymupdf numpy")
    files = scan(folder)
    if not files:
        print("目录里没有 PDF: %s" % folder)
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump([], fh)
        return 0
    mark_quality(files, args.min_kb, args.min_pages, args.min_kb_per_page)
    drops = group_and_dedup(files, args.content, args.overlap)
    names = plan_names(files, drops, name_map)

    print("%-42s %5s %9s  %s" % ("文件", "页数", "大小", "处理"))
    print("-" * 88)
    for f in files:
        if f["file"] in drops:
            print("%-42s %5d %8.1fMB  隔离：%s" % (f["name"], f["pages"], f["kb"] / 1024, drops[f["file"]]))
        else:
            target = names[f["file"]]
            action = "保留" if target == f["name"] else "改名为 %s.pdf" % target
            print("%-42s %5d %8.1fMB  %s" % (f["name"], f["pages"], f["kb"] / 1024, action))

    removed = len(drops)
    renamed = sum(1 for f in files if f["file"] not in drops and names[f["file"]] != f["name"])
    total_pages = sum(f["pages"] for f in files if f["file"] not in drops)
    print("-" * 88)
    print("共 %d 份：保留 %d 份（%d 页），隔离 %d 份，改名 %d 份"
          % (len(files), len(files) - removed, total_pages, removed, renamed))

    review = None
    if args.apply:
        pending = [(f["file"], names[f["file"]] + ".pdf") for f in files
                   if f["file"] not in drops and names[f["file"]] != f["name"]]
        if drops or pending:
            review = tempfile.mkdtemp(prefix="待复核-", dir=folder)
            staged, finished = [], []
            try:
                for old in list(drops) + [old for old, _ in pending]:
                    os.rename(os.path.join(folder, old), os.path.join(review, old))
                    staged.append(old)
                for old, new in pending:
                    dest = os.path.join(folder, new)
                    if os.path.lexists(dest):
                        raise FileExistsError(dest)
                    os.rename(os.path.join(review, old), dest)
                    finished.append((old, new))
            except OSError:
                for old, new in reversed(finished):
                    os.rename(os.path.join(folder, new), os.path.join(review, old))
                for old in staged:
                    os.rename(os.path.join(review, old), os.path.join(folder, old))
                os.rmdir(review)
                raise
            if not drops:
                os.rmdir(review)
                review = None
            else:
                print("复核目录（保留原文件名）:", review)
        print("已执行。" if (removed or renamed) else "没有需要改动的内容。")
    else:
        print("这是预览。确认无误后加 --apply 执行。")

    if args.json:
        payload = [{"file": f["file"], "pages": f["pages"], "bytes": f["bytes"],
                    "status": f["status"], "deleted": False,
                    "needs_review": f["file"] in drops,
                    "review_path": os.path.join(review, f["file"]) if review and f["file"] in drops else None,
                    "reason": drops.get(f["file"], ""),
                    "renamed_to": names.get(f["file"], "")} for f in files]
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        print("报告已写入: %s" % args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
