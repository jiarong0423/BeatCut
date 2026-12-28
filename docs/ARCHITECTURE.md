# 架構
[English](ARCHITECTURE.en.md) ｜ [回首頁](../README.md)

一句話：瀏覽器頁面負責操作，本機的 Python 負責計算，ffmpeg 負責讀寫影片。沒有框架、沒有雲端、沒有資料庫。

## 大圖
```mermaid
flowchart LR
  UI["頁面 ui.html"] <-->|"HTTP，只限本機"| SV["server.py"]
  AI["AI 助理"] <-->|MCP| MCP["mcp_server.py"] <--> SV
  SV --> CORE["core.py<br/>存編輯、排出片步驟"]
  CORE --> ST[("專案資料夾<br/>edits.json")]
  CORE --> LIVE["live.py<br/>即時預覽"]
  CORE --> SEG["segments.py<br/>分段出片"]
  LIB["特效 plugins/<br/>素材 packs/"] --> LIVE & SEG
  SEG --> REF["reframe.py<br/>換比例、合成"]
  GATE["cover_gate.py<br/>不蓋到臉和人"] --> LIVE & REF
  REF --> OUT["成片 mp4＋srt"]
```

## 三個原則
1. **預覽和成片用同一套程式。** `live.py` 和出片都呼叫 `reframe.Composer` 與 `fx.process`，所以看到的就是出來的。
2. **原檔不動，編輯只是資料。** 所有改動存在一份 `edits.json`，每一步都能退回；影片只有出片時才重新算。
3. **做過的不重做。** 每一段的指紋由它用到的來源、素材、特效、字幕算出來，沒變就沿用上次的小影片。

## 資料夾
| 位置 | 放什麼 |
|---|---|
| `app/studio/` | 主程式：伺服器、頁面、編輯邏輯、預覽、出片、測試 |
| `app/studio/i18n.py`、`i18n/` | 介面換語言：中文原文對英文的一張表，只在送到畫面前換字；存檔、判斷都照中文原文 |
| `app/studio/plugins/` | 特效、轉場、濾鏡、花字、貼紙、模板。一個檔一批，放進來就會載入 |
| `app/canvas/` | 會動的字卡：畫面、動作、音效 |
| `app/cover/` | 遮擋檢查：字和小圖有沒有蓋到臉或人，會自動挪位 |
| `app/effects/` | 共用的畫面公式（抖動、縮放模糊、色散等） |
| `app/core/` | 聽寫模型設定、斷詞、模型載入 |
| `app/pipeline/` | 降載：記憶體不夠就不開跑，跑到一半不夠就暫停或停止 |
| `app/models/`、`app/fonts/` | 隨附的小模型（人臉、去背）和字型 |
| `packs/`、`assets/` | 素材包、配樂、音效，每件都有授權卡 |
| `tools/` | 安裝、跑測試、畫素材的程式 |
| `.runtime/`（安裝後才有） | 自己用的 Python、套件、ffmpeg；刪掉就是移除 |

## 從按下「出片」到成片
1. **`core.py`** 把 `edits.json` 變成一串步驟，並檢查記憶體夠不夠。
2. **`segments.py`** 把每一段做成小影片：剪接、變速、調色、疊素材、特效。沒變的直接沿用。
3. **`cover_gate.py`** 量每個時間點的人臉和人物範圍，字和小圖蓋到就挪開；真的沒位置會說是哪一個。
4. **`reframe.py`** 換成要的比例（跟著人臉裁、模糊補邊或小窗），再放上標題、大字。
5. **`burn.py`** 燒字幕，另外存一份 `.srt`。
6. **`meter.py`** 量說話、配樂、音效的大小，提醒哪裡搶到說話。

## 人物怎麼認
- 單色背景：`backdrop.py` 找出綠、藍、粉紅、白底，用顏色去背，不用模型。
- 一般背景：`smallmodel.py` 用 YuNet 找臉、PP-HumanSeg 找人，`cutout.py` 再用 OpenCV 把邊緣修準。
- 兩個模型都由 OpenCV 在 CPU 上跑，不用顯示卡，合計不到 10 MB。

## 專案資料夾
在系統「影片」資料夾的 `BeatCut/<專案名稱>/studio/`：

| 檔案 | 是什麼 |
|---|---|
| `edits.json` | 全部的編輯。備份這個和 `assets/` 就能還原 |
| `assets/` | 放進來的影片、照片、聲音 |
| `captions/` | 聽寫結果 |
| `segments/`、`preview.mp4` | 可以重做的暫存，刪掉只會慢一次 |
| `exports/` | 成片，每種比例一支 |

## 加一個特效
在 `app/studio/plugins/` 新增一個檔案，寫「進一張圖、出一張圖」的函式，再登記：
```python
import registry

def warm(frame, c):               # frame：這一格（RGB）；c.t：進度 0～1；c.sec：第幾秒
    out = frame.astype('float32')
    out[..., 0] *= 1.2
    return out.clip(0, 255).astype('uint8')

registry.add('overlay', 'my_warm', '我的色調', 'filter', '自己做的', warm, use='變暖')
```
強度和「不蓋到人」由引擎處理；想整張都套，加 `cover='whole'`。頁面、MCP、模板都從登記表讀，不用改別的地方。參數怎麼開放給使用者，看 `plugins/q_comic_formula.py`。

## 加一包素材
在 `packs/<名稱>/` 放檔案和 `catalog.json`。每件要有 `licence` 和 `sha256`；沒授權、檔案不見、內容對不上的都不會列出來。

## 三種系統
記憶體、負載、停掉一整組程式、中文路徑這些差別全部集中在 `app/studio/machine.py`。測試會擋下在別處判斷系統的程式。

## 安全
- 伺服器只聽 `127.0.0.1`；寫入的請求要帶專用標頭，且來源必須是本機，別的網頁不能偷偷送指令。
- 寫入範圍限定在專案的 `studio/`。
- 安裝時每個下載都固定版本並核對 sha256，套件也鎖定雜湊。

## 測試
`python3 tools/run_tests.py`，五百多項，不需要影片或網路。GitHub 上三種系統都會跑，另外真的安裝一次、匯入影片、套特效、出片。
