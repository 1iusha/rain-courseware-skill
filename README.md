# 雨课堂课件下载 skill

批量把雨课堂（yuketang.cn）课程里的「课堂课件」导出成 PDF，并按章节名整理干净。

原理：雨课堂课件页的「打印课件 → 打印」会打开 `https://www.yuketang.cn/web/print`
打印预览页，脚本用 Chrome DevTools Protocol（CDP）驱动这个页面直接调用
`Page.printToPDF` 生成 PDF，不必一页页手动另存。

## 内容

| 文件 | 作用 |
| --- | --- |
| `SKILL.md` | 完整说明：前置条件、原理、参数、校验/去重/命名规则、常见问题 |
| `scripts/fetch_courseware.py` | 批量下载：遍历课堂 → 打开课件 → 打印成 PDF → 校验页数/体积 |
| `scripts/organize_courseware.py` | 下载后整理：数页数、识别空壳、去重、按章节改名 |

## 前置条件

1. 完全退出 Edge，用调试端口重新启动（必须用 `Invoke-CimMethod`，否则窗口会随终端被回收）：

```powershell
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine='"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --user-data-dir=%TEMP%\edge-cdp --remote-debugging-port=9222 --no-first-run about:blank'
}
```

2. 在这个窗口里登录雨课堂，并确认端口可用：

```powershell
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:9222/json/version).Content
```

3. 安装依赖：

```powershell
py -m pip install requests websocket-client
```

## 用法

```powershell
# 1. 先看这门课有哪些课堂、每节课有哪些课件（不下载）
py scripts\fetch_courseware.py --classroom 31924591 --list

# 2. 全量下载，下载完自动整理（校验/去重/改名）
py scripts\fetch_courseware.py --classroom 31924591 --out "C:\Users\me\Desktop\离散数学课件" --organize

# 3. 单独整理已导出的目录：先预览，再执行
py scripts\organize_courseware.py --dir "C:\Users\me\Desktop\离散数学课件"
py scripts\organize_courseware.py --dir "C:\Users\me\Desktop\离散数学课件" --apply
```

`classroom_id` 取自课程页地址栏：`https://www.yuketang.cn/v2/web/studentLog/31924591`
末段数字即是。其余参数（`--only`、`--overwrite`、`--retries`、`--content`、
`--name-map`、`--json` 等）见 `SKILL.md`。
