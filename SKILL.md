---
name: 雨课堂课件下载 skill
description: 批量导出雨课堂（yuketang.cn）课堂课件为 PDF，并在下载后校验页数/体积、识别空壳、去除重复、按章节命名。当用户要把某门雨课堂课程的所有「课堂」课件、PPT、讲义下载到本地，或要求整理/去重/重命名已经导出的课件目录时使用。通过本机已登录的 Edge 调试端口驱动打印预览页，用 CDP 生成 PDF，无需手动逐页另存。
---

# 雨课堂课件下载 skill

把雨课堂课程里每一节课的课件（PPT）批量导出成 PDF，按课件标题（章节名）命名；
再把导出的目录整理干净：校验完整性、识别空壳、去掉重复、统一命名。

## 先预览，再整理

已导出的 PDF 可以直接在本地整理，无需登录。建议安装 `pypdf` 以准确统计页数。

```powershell
py -m pip install pypdf
py scripts/organize_courseware.py --dir ./course --json plan.json
py scripts/organize_courseware.py --dir ./course --apply --json result.json
```

仅在看过预览后运行最后一行。单页讲义、压缩过的课件也可能触发阈值。整理器将疑似不完整或重复的文件移至 `待复核-*` 子目录，下次扫描会跳过子目录。核对后可将所需文件移回，遇到同名文件请先另取名称。报告中 `needs_review` 表示需要核对，`review_path` 给出实际移入路径。下载命令的 `--organize` 会直接执行这一整理步骤，下载阶段的重试和覆盖规则独立于整理操作。

运行离线测试可用 `python -m unittest discover -s tests -v`。

## 下载后的可选处理

仅下载或整理课件时，完成校验后结束。已有文件时直接读取。需要衍生资料时保留原件，交接文件名、原章号、逐份页数和缺章情况。图片课件须核对原图中的公式、图表和题号。

- **打印讲义**　读取 [ppt2notes](https://github.com/1iusha/ppt2notes/blob/main/SKILL.md) 和 [打印版式](https://github.com/1iusha/ppt2notes/blob/main/references/print.md)。使用 A4 纵向、上下 17 mm 左右 18 mm、白底、青绿章号、宋体标题和几何线稿。运行 `scripts/build_notes.py`，只输出 PDF。
- **在线网页**　读取 [ppt2web](https://github.com/1iusha/ppt2notes/blob/main/ppt2web/SKILL.md) 和 [网页规范](https://github.com/1iusha/ppt2notes/blob/main/ppt2web/references/reader.md)。直接从课件按知识点分节。首屏使用薄荷渐变和网格曲面，桌面左目录右工具，手机工具前置。运行 `ppt2web/scripts/build_web.py`，不要求先生成 PDF。

两种格式都需要时分别执行。仅在用户要求发布时部署，避免将原件或登录资料上传到站点。

## 适用场景

- 用户说「把雨课堂的课件/PPT/讲义全部下载下来」
- 需要按章节命名、整理成学习资料
- 已经导出了一堆 PDF，想校验有没有导全、清掉重复、按章节改名
- 已经能手动打开某节课的课件，但不想一页页另存

## 原理

雨课堂每节课的课件页内置「打印课件 → 打印」，会打开
`https://www.yuketang.cn/web/print` 打印预览页（所有幻灯片已渲染成图片）。
脚本用 Chrome DevTools Protocol（CDP）驱动这个页面，直接调用 `Page.printToPDF`
生成 PDF，比手动打印保存更快、更稳定，也不会弹系统打印对话框。

链路：

```
课程 → 课堂日志接口拿到每节课 (lesson_id, uid)
     → 打开 /v2/web/student-lesson-report/{classroom}/{lesson}/{uid}
     → iframe 内点「课件」标签
     → 点「打印课件」展开课件列表（每节课可能含多个课件）
     → 逐个点「打印」→ 新标签 /web/print
     → Page.printToPDF → 校验页数 → 按课件标题保存
```

导出完成后，`organize_courseware.py` 再扫一遍目录做校验、去重、改名。

## 前置条件

1. **Edge 用调试端口启动**（普通打开的 Edge 不允许 CDP 接管）。先完全退出 Edge，然后：

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine='"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --user-data-dir=%TEMP%\edge-cdp --remote-debugging-port=9222 --no-first-run about:blank'
}
```

   必须用 `Invoke-CimMethod` 启动，直接用 `Start-Process` 的话窗口会随终端一起被回收。

2. **在该窗口里登录雨课堂**（扫码/账号登录一次即可，登录态存在 `%TEMP%\edge-cdp`）。

3. **确认端口可用**：

```powershell
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:9222/json/version).Content
```

   返回 JSON 即正常；连不上就回到第 1 步。

4. Python 依赖：

```powershell
py -m pip install requests websocket-client
```

   整理脚本只用标准库就能数页数（pypdf / PyMuPDF 装了会自动优先用）。
   需要做「页面级内容比对」时再装：`py -m pip install pymupdf numpy`。

## 用法

```powershell
# 1. 先看这门课有哪些课堂、每节课有哪些课件（不下载）
py scripts\fetch_courseware.py --classroom 31924591 --list

# 2. 全量下载，下载完自动整理（校验/去重/改名）
py scripts\fetch_courseware.py --classroom 31924591 --out "C:\Users\me\Desktop\离散数学课件" --organize

# 3. 单独整理一个已经导出的目录：先预览，再执行
py scripts\organize_courseware.py --dir "C:\Users\me\Desktop\离散数学课件"
py scripts\organize_courseware.py --dir "C:\Users\me\Desktop\离散数学课件" --apply
```

`fetch_courseware.py` 的参数：

| 参数 | 说明 |
| --- | --- |
| `--classroom` | 必填。课程 classroom_id，在课程页 URL 里：`.../studentLog/31924591` |
| `--out` | 输出目录，默认当前目录 |
| `--only` | 只处理标题包含该关键字的课堂，例如 `--only 第4章` |
| `--overwrite` | 强制重下，忽略已存在的可用 PDF |
| `--list` | 只打印课堂/课件清单，不下载 |
| `--retries` | 单个课件失败重试次数，默认 3 |
| `--organize` | 下载结束后自动调用 `organize_courseware.py --apply` |

`organize_courseware.py` 的参数：

| 参数 | 说明 |
| --- | --- |
| `--dir` | 必填。要整理的目录 |
| `--apply` | 移出待复核并改名；不加只打印计划 |
| `--min-kb` | 整份 PDF 最小体积，默认 150 |
| `--min-pages` | 最少页数，默认 2 |
| `--min-kb-per-page` | 每页最小体积，默认 20KB（低于此说明图片没加载完） |
| `--content` | 加做页面级内容比对（需 pymupdf + numpy），能认出「同一份课件的残缺版本」 |
| `--overlap` | 页面判为同一页的相似度阈值，默认 0.98 |
| `--name-map` | JSON 覆盖命名：`{"原文件名.pdf": "新文件名"}` |
| `--json` | 把结果写成 JSON 报告 |

`classroom_id` 从哪来：打开课程页面，地址栏形如
`https://www.yuketang.cn/v2/web/studentLog/31924591`，末段数字就是。

## 下载后的校验规则

每份 PDF 存盘后立刻数页数，不合格当作失败：

| 判定 | 条件 | 处理 |
| --- | --- | --- |
| 空壳 | 页数 < 2，或体积 < 150KB，或每页 < 20KB | 删掉文件、重打，最多 `--retries` 次；仍不合格记「失败（未导全）」 |
| 重打 | 多次重打时留页数最多的一份，其余删掉 | 不会留下半截文件（先写 `xxx.pdf.partN` 再改名） |
| 通过 | 页数与体积都达标 | 落盘为 `xxx.pdf` |

页数用 `organize_courseware.py` 的 `page_count()`：优先 pypdf，没有就用 PyMuPDF，
都没有就直接数 PDF 里的 `/Type /Page` 对象（Chrome 生成的 PDF 结构固定，数出来是准的）。

注意这只挡得住「明显没导全」（只剩封面、每页几乎没内容）。如果打印页只加载了一半
幻灯片，导出的页数和体积都可能看起来正常，脚本不会自动识别——所以整理阶段要按章
核对页数，拿不准就用 `--overwrite` 重导一次该节课，比较两次页数。

重复跑不会重复下载：已存在且页数/体积合格的 PDF 直接跳过（`--overwrite` 才重下）。

## 去重规则

`organize_courseware.py` 按「去掉脚本自己加的 ` -2` 后缀」分组，组内去重：

1. **字节完全相同** → 只留一份。
2. **`--content` 下页面被覆盖**：小文件有 ≥90% 的页面能在同组大文件里找到 → 隔离小文件。
3. **空壳** → 隔离。

**不能只按文件名删。** 雨课堂一门课里常把同一章拆成两三个 PPT 上传，标题一模一样，
导出后变成 `第7章 树`、`第7章 树 -2`，内容却是 7.1 和 7.2 两半；`离散数学（2）` 这类
中文括号编号也是课件原名的一部分，往往各讲一节。删之前先看内容：
`--content` 报「xx% 页面已被 … 覆盖」表示疑似重复，仍需核对独有页面。

判定是否重复最稳的办法是打开看首页/末页的实际小节标题，或先用 `--list` 看这门课
一节课里到底挂了几份课件（挂几份就应导几份，数目对得上说明没漏）。

## 命名规则

- 默认用课件自己的标题（也就是章节名），例如 `第4章 二元关系与函数`、`4.2 关系的运算`。
- 课件标题只是课堂名的一部分时（例如课堂名 `第5章 图的基本概念 -2`、课件名 `第5章 图的基本概念`），
  用课堂名，避免和上一节课的文件重名；课堂名自带 ` -2` 时先还原再当标题用。
- 连续空白压成一个空格；`\ / : * ? " < > |` 等非法字符替换为 `-`。
- 仍然重名时按出现顺序追加 ` -2`、` -3`。
- 整理阶段：同一组只剩一份时去掉 ` -2` 恢复干净名字；同组还有多份（同一章的上/下）时保持原名。
- 想按小节细分（例如 `第7章 树 7.1 无向树及生成树`），用 `--name-map` 指定：

```powershell
# names.json（UTF-8）
# {
#   "第7章 树.pdf": "第7章 树 7.1 无向树及生成树",
#   "第7章 树 -2.pdf": "第7章 树 7.2 根树及其应用"
# }
py scripts\organize_courseware.py --dir . --apply --name-map names.json
```

`--name-map` 的键是原文件名（含 `.pdf`），值不带扩展名；没写进 map 的文件按上面的默认规则处理。

## 失败重试

- 打印页没打开：`--retries` 次重试，每次重新点「打印」。仍失败记「失败（未导全）」。
- 导出的页数偏少：同一打印页重打到 `--retries` 次，留页数最多的一份，其余删掉。
- 整门课重跑是安全的：已合格的 PDF 跳过，只补失败课次，不会产生 ` -2` 副本。
- 课堂日志接口返回空（登录态失效）：脚本会重试 3 次，仍空就报
  「课堂日志接口无返回，确认调试窗口里已登录雨课堂」，去调试窗口重新登录后重跑。
- 重跑仍导不出的课次，别再死磨：先 `--list` 确认这份课件在页面上能不能手动打印，
  能就手动导出，然后在 `--name-map` 里补名字。

## 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| `CDP DOWN` / 连接被拒 | Edge 没用调试端口启动，或调试窗口被关掉了。重做前置条件 1，可能需要重新登录 |
| `跳过（无课件）` | 该节课没有课件（纯习题/考试课），属正常 |
| `失败（打印页未打开）` | 页面还没加载完就点了。确认网络正常后重跑，脚本会跳过已有文件继续补 |
| `失败（未导全）` | 打印页图片没加载完就打印了，页数/体积不达标。重跑该节；反复失败就手动打印这一份 |
| 打印页空白 / 页数只有 1 | 图片还没加载完。脚本会等 `img` 出现后再打印，网络慢时可重跑该节课 |
| 目录里出现 `xxx -2.pdf` | 同名课件/课堂冲突，脚本加的序号。属正常，整理阶段会在确认内容不重复后去掉 |
| 误以为 `xxx -2.pdf` 是重复想删 | 先跑 `organize_courseware.py --content` 预览，看是否报「页面已被覆盖」；没报也要人工核对 |
| 登录态失效 | 在调试窗口里重新登录雨课堂，然后重跑（不要关这个窗口） |
| `XTBZ IS REQUIRED` | 调接口时少了 `XTBZ` 请求头，雨课堂该值固定为 `ykt` |

## 实现要点（改脚本时注意）

- **「打印课件」下拉必须用真实鼠标事件**：`element.click()` 对它是无效的（Vue 组件没有绑定普通 click）。脚本用 `Input.dispatchMouseEvent` 把 iframe 内元素坐标换算成页面坐标后点击。
- **只有一份课件的课堂不展开下拉**：点「打印课件」直接打开打印预览页，脚本按「新标签出现」来判断并保存。所以不能只靠「有没有 `.ppt-list-item`」判断有没有课件。
- **lesson_id 不能从 leaf_info 接口取**：`content_info.leaf_type_id` 是 19 位大整数，接口返回时已被 JSON 浮点截断（末几位变成 000），拼出来的课堂页会报「该资源已被删除」。正确来源是课堂日志接口 `/v2/api/web/logs/learn/{cid}` 里 `type==14` 记录的 `courseware_id`，同记录的 `id` 就是 URL 里的 uid。
- **一节课可能有多个课件**，所以下载单元是「课件」而不是「课堂」。
- 打印页依赖同标签的 `sessionStorage.liveData`，因此必须从课件列表点「打印」进入，不能直接访问 `/web/print`。
- 打印参数用 `preferCSSPageSize: true` + 零边距，页面按雨课堂自己的 A4 横版输出。
- **PDF 里的幻灯片是图片（带水印），不同次导出的字节不一样**，所以去重只能看页面内容或页数，不能比哈希；`--content` 用每页缩略图的去均值灰度向量算余弦相似度，同一页能到 0.98 以上，不同页一般在 0.6 以下。
- **页面内容比对只在同组内做**（去掉 ` -2` 后同名），避免 27 份文件两两比对，几秒就能跑完。
