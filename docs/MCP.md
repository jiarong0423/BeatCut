# 給 AI 助理用（MCP）
[English](MCP.en.md) ｜ [回首頁](../README.md)

免費，在你的電腦上跑，不用金鑰。先把工作台打開，再加這一行（路徑換成你放的位置）：

**Claude Code**
```
claude mcp add beatcut -- python3 -B /你的路徑/app/studio/mcp_server.py
```
用點兩下安裝的，把 `python3` 換成工作台自己的 Python：Mac、Linux 是 `/你的路徑/.runtime/venv/bin/python`，Windows 是 `\你的路徑\.runtime\venv\Scripts\python.exe`。

**其他助理**：在它的 MCP 設定檔加這段
```json
{"mcpServers": {"beatcut": {"command": "python3", "args": ["-B", "/你的路徑/app/studio/mcp_server.py"]}}}
```

| 工具 | 做什麼 |
|---|---|
| `studio_check` | 健檢：缺什麼軟體，附官方頁面；不會安裝。不用先打開工作台 |
| `studio_read` | 看專案、看成片某一秒的畫面（`what=frame`，`at=3.5`）、找素材（`what=library`，`find=驚訝`） |
| `studio_edit` | 改：把電腦裡的檔案放進來（`asset_add`）、分鏡板和字卡、剪接、字幕、特效、模板 |
| `studio_render` | 出片、看進度 |

可以直接這樣說：「缺什麼軟體告訴我」「把這支的背景換成漫畫慶祝，開頭加一個砰，再配音效」「出一支直式的」「把這三句話做成會動的字卡，每張兩秒」「第二張給我看一下」「照這組相機參數調光：ISO 100、f/3.5、1/800 秒、85mm」「這段幫她磨皮、上淡妝，口紅用珊瑚色」「背景一開始清楚，三秒後慢慢糊掉」。

數值要隨時間變時，特效帶 `keys`：`[{"t": 0, "aperture": 16}, {"t": 1, "aperture": 1.8}]`。`t` 是這段特效的進度，0 是開頭、1 是結尾；中間自己順過去。只想讓背景慢慢變糊、亮度不動，相機調光加 `"auto": "yes"`。

直播切片：`output` 的 `fill` 填 `window` 就是深色底加小窗。先用 `freeze` 在笑點停住（給長一點，例如 2 秒），放好配樂後用 `freeze_beat`（`asset` 是配樂檔名，`least` 是最短停幾秒），定格就會落在拍子上。拍子很複雜的曲子可能抓錯，出片前聽一次。

工作台不在預設的 8765 時，用環境變數 `STUDIO_URL` 指定。
