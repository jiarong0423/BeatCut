# 投稿 Contributing
**素材包**：在 `packs/` 開一個資料夾，放檔案和 `catalog.json`（照 `packs/comic/catalog.json` 的欄位）。每件都要有授權、預覽圖和 sha256。只收 CC0-1.0、CC-BY-4.0、MIT，而且要是你自己做的，或寫明來源。
**特效**：在 `app/studio/plugins/` 放一個 `.py`，寫「進一張圖、出一張圖」的函式，用 `registry.add(...)` 登記。避開人由工作台處理。能用公式畫的就不要放圖檔：任何尺寸都清楚，也能換配色。範例見 `app/studio/plugins/q_comic_formula.py`，貼紙的畫法見 `tools/draw_stickers.py`。

**介面的字**：程式裡寫中文，英文加在 `app/studio/i18n/en.json`（`{}` 是會變的地方），漏了測試會擋。

不收：描別人的角色、商標、真人照片、來源不明的檔案。

## 測試
`python3 tools/run_tests.py` 跑全部，要全過；後面加名字只跑那幾組，例如 `python3 tools/run_tests.py test_open`。
每個特效實際套到影片上看：`python3 app/studio/fx_video_check.py --out <資料夾>`。

## 不同電腦
各系統不一樣的寫法只放在 `app/studio/machine.py`，別的檔案不要自己判斷系統；測試會擋。改了安裝檔，推上 GitHub 後看 `install` 那一項，三種系統都會真的裝一次、出一支片。

程式怎麼分工，看 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## In English
- **Assets:** add a folder under `packs/` with a `catalog.json`. Every item needs a licence (CC0-1.0, CC-BY-4.0 or MIT), a preview and a sha256, and must be your own work or name its source.
- **Effects:** add one `.py` under `app/studio/plugins/` with a function that takes a picture and returns a picture, and register it with `registry.add(...)`. Keeping clear of people is handled for you.
- **Not accepted:** traced characters, trademarks, photos of real people, files of unknown origin.
- **Interface text:** write it in Chinese in the code, then add the English to `app/studio/i18n/en.json` (`{}` marks the parts that change). The tests fail if a line is missing. For another language, open an issue first.
- Run `python3 tools/run_tests.py` before sending. Code that differs per system belongs in `app/studio/machine.py`.
