# 第三方來源
**模型**（`app/models/`）
- YuNet 人臉偵測：MIT，Copyright (c) 2020 Shiqi Yu（opencv_zoo）
- PP-HumanSeg 人像分割：Apache-2.0（opencv_zoo），全文在 `licenses/Apache-2.0.txt`

**字型**（`app/fonts/`，全部 SIL OFL 1.1，授權全文放在同一個資料夾）
Noto Sans TC、Huninn 粉圓、Dela Gothic One、LXGW Marker Gothic、LXGW WenKai TC、WDXL Lubrifont TC、Chocolate Classical Sans

**音效**（`assets/sfx-kit/`）
- sfx-kit（wyzowl）：CC0-1.0，授權全文在該資料夾的 `LICENSE`
- 14 個「通用短影音」音效來自 freesound.org，都是 CC0-1.0：
  - common-laugh-crowd：snakebarney，<https://freesound.org/people/snakebarney/sounds/138112>
  - common-laugh-room：deleted_user_2104797，<https://freesound.org/people/deleted_user_2104797/sounds/324894>
  - common-cheer-long：Krizin，<https://freesound.org/people/Krizin/sounds/651643>
  - common-cheer-short：Krizin，<https://freesound.org/people/Krizin/sounds/651640>
  - common-airhorn-hype：zar.265，<https://freesound.org/people/zar.265/sounds/581334>
  - common-airhorn-bike：ristooooo1，<https://freesound.org/people/ristooooo1/sounds/539145>
  - common-trombone-wahwah：kirbydx，<https://freesound.org/people/kirbydx/sounds/175409>
  - common-trombone-fail：TaranP，<https://freesound.org/people/TaranP/sounds/362206>
  - common-drumroll：zuluonedrop，<https://freesound.org/people/zuluonedrop/sounds/255051>
  - common-rimshot：tlwmdbt，<https://freesound.org/people/tlwmdbt/sounds/440829>
  - common-heartbeat：Bpianoholic，<https://freesound.org/people/Bpianoholic/sounds/493132>
  - common-heartbeat-heavy：MickBoere，<https://freesound.org/people/MickBoere/sounds/276578>
  - common-wind-gust：wintuh，<https://freesound.org/people/wintuh/sounds/471854>
  - common-fire-whoosh：hnhnh，<https://freesound.org/people/hnhnh/sounds/244926>

**配樂**（`packs/music/`）
30 首來自 FreePD.com，都是 CC0-1.0，不用標出處。該站 2025 年已關閉：當時的授權說明 <https://web.archive.org/web/2024/https://freepd.com/>，檔案取自 <https://archive.org/details/freepd>。只調過音量、超過 2 分 30 秒的收尾，做法在 `tools/pack_music.py`。
  - 吹口哨逛街：Happy Whistling Ukulele，Rafael Krux
  - 陽光烏克麗麗：Ukulele Song，Rafael Krux
  - 清爽廣告：Advertime，Rafael Krux
  - 出發吧：Inspiration，Rafael Krux
  - 城市早晨：City Sunshine，Kevin MacLeod
  - 亮晶晶：And Just Like That，Bryan Teoh
  - 偷偷摸摸：Managing Mischief，Bryan Teoh
  - 海邊瘋一下：Going Bananas，Bryan Teoh
  - 追逐薩克斯風：Wakka Wakka，Bryan Teoh
  - 小賊出動：Comic Game Loop - Mischief，Kevin MacLeod
  - 傻呼呼：Silly Boy，Rafael Krux
  - 羊駝睡衣：Llama in Pajama，Rafael Krux
  - 手忙腳亂：Rush，Rafael Krux
  - 怪怪的喔：Creepy Comedy，Rafael Krux
  - 像素派對：Bit Bit Loop，Kevin MacLeod
  - 黑色跑道：Beat One，Kevin MacLeod
  - 低音解說：Goodnightmare，Kevin MacLeod
  - 科技新品：Arpent，Kevin MacLeod
  - 讀書放鬆：Study and Relax，Kevin MacLeod
  - 午後吉他：Wisdom in the Sun，Kevin MacLeod
  - 凌晨三點：3 am West End，statusq
  - 老派放克：Hold on a Sec，Bryan Teoh
  - 夕陽小酒館：Martini Sunset，Anonymous
  - 市區扭扭：Downtown Boogie，Bryan Teoh
  - 大片登場：Video Game Blockbuster，Rafael Krux
  - 魔王來了：Epic Boss Battle，Rafael Krux
  - 英雄出場：Heroic Adventure，Rafael Krux
  - 潛入任務：Spec Ops，Rafael Krux
  - 事情不單純：Driving Concern，Kevin MacLeod
  - 一路走來：Motions，Rafael Krux

**加裝自動上字幕時由使用者下載**（不在這個資料夾裡，清單在 `requirements-captions.lock`）
- faster-whisper、Whisper small 聽寫模型：MIT
- OpenCC（簡體換繁體）：Apache-2.0

**測試用的講話聲**（`tools/trial/speech.m4a`）
電腦合成的，沒有真人錄音：Kokoro-82M（Apache-2.0），聲音 af_heart。

**點兩下安裝時由使用者自己下載，不附在這裡**
- uv（Astral）：MIT／Apache-2.0；Python（python-build-standalone）：PSF
- numpy：BSD-3-Clause；opencv-python-headless：Apache-2.0；pillow：MIT-CMU；fonttools：MIT
- ffmpeg：由 github.com/zackees/ffmpeg_bins 提供，授權依 FFmpeg 專案（LGPL／GPL）

**自己做的**：`packs/comic/` 的素材、漫畫特效、畫面圖示都是程式畫的，沒有使用他人的圖。

**研究過、沒有使用程式碼的專案**（2026-12-26）：OpenChatCut、splicegraph（AGPL-3.0）；AutoClip、digital-human-koubo、motion-pack、remotion-captions-kit、Vertigo（MIT）。只看功能與做法。

**公式出處**：guided filter（He, Sun, Tang 2010）、GrabCut（Rother 等 2004，OpenCV 實作）、Difference of Gaussians 線稿（Winnemöller 等 2012）
