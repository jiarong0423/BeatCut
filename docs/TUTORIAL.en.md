# Tutorial: your first video
[中文](TUTORIAL.md) | [Home](../README.en.md)

You will end up with a vertical clip with captions, a comic background and music. Every step can be undone with ⌘Z (Ctrl+Z on Windows and Linux), and your original footage is never changed. The interface is in Chinese, so each button is given as **Chinese (meaning)**.

**Have ready:** a clip of yourself talking, 10 seconds to a minute. A green cloth or a plain wall behind you gives the cleanest cut-out.

## 1. Open it
Double-click `start.command` (Mac) or `start.bat` (Windows), or run `./start.sh` (Linux). The first time it asks whether to download what it needs: press Enter to agree. Your browser then opens by itself; if not, go to <http://127.0.0.1:8765>.

To quit, close the black command window.

## 2. Bring in your clip
![First screen](tutorial/1-import.jpg)

Press the yellow **選影片、照片、聲音** (choose video, photos, sound) or drop the file into the window. The export takes the shape of your first clip. To change it: **設定 → 比例** (settings → ratio), top right.

## 3. Cut the silences
Press **剪空白** (cut silence) above the timeline.

- Too tight? Set the menu next to it to **留氣口** (leave room to breathe).
- Cut too much? **剪了什麼** (what was cut) brings back single cuts.
- By hand: move the yellow line, press `S` to split, select a piece, press Delete.

## 4. Add captions
The first time, install speech recognition (about 600 MB, once): close the workbench, run `bash tools/setup.sh captions` (Mac, Linux) or `start.bat captions` (Windows), and open it again.

1. Choose **文字 → 字幕與配音** (text → captions and voice)
2. Press **自動字幕** (automatic captions) and wait
3. Fix wrong words in the boxes on the left

It all runs on your computer. With this installed, **剪贅字** (cut filler words) removes ums and repeated sentences, and in **逐詞稿** (transcript) deleting words also cuts them from the video.

## 5. Add a comic background and a big word
![Library](tutorial/2-library.jpg)

1. Choose **素材 → 我的素材** (assets → my assets), then **免費素材包** (free pack)
2. Type `party` or `慶祝` in the search box and press Enter
3. Hover over **漫畫慶祝** and press ＋. It lands at the yellow line, behind you
4. Search `重點` (key point) and add **重點來了** the same way. It places itself where it does not hide your head

Drag the right edge of an item in the timeline to change its length, or drag the item to move it. Size, position and motion are in the panel on the right. More comic looks: **效果 → 特效** (effects), categories **日系漫畫** (Japanese) and **美系漫畫** (American).

## 6. Music and volume
1. **素材 → 我的素材**, then **配樂曲庫** (music library). Listen with the play button, add with ＋
2. Press **音量** (volume) above the timeline, then **一鍵調好** (fix it for me)

![Volume](tutorial/3-volume.jpg)

Speech goes to a standard level, music to a level that does not fight it.

## 7. Export
Press **出片** (export), top right. A link to the finished video appears next to it. The file is in your Movies/Videos folder under `BeatCut/<project>/studio/exports`.

![Result](tutorial/4-result.jpg)

This example was made with exactly these steps: a 19.7-second clip, 14.4 seconds after cutting silences. The person is AI-generated and the voice is synthetic.

For several shapes at once: in **設定** tick 9:16, 1:1 and 16:9 under **一次出** and press **依序出片** (export in turn).

---

## Try next
| To do this | Go to |
|---|---|
| Plan shots before filming | **分鏡板** (storyboard) → **貼上腳本** (paste script), one shot per line |
| Turn a sentence into a moving comic card | **分鏡板**, switch that shot to an effect card |
| Apply a whole style | **模板 → 套用模板** (templates) |
| Keep this look for the next video | **存成模板** (save as template), top right |
| Find the best parts of a long video | **逐詞稿** → **挑精華** (pick highlights) |
| Blur the background, change exposure | **效果 → 特效**, search `相機` (camera) |
| Smooth skin, light make-up | **效果 → 特效**, search `磨皮` (skin) |
| Continue in Premiere or DaVinci Resolve | **文字 → 字幕與配音**, download EDL or FCPXML |
| Let an AI assistant edit | [MCP setup](MCP.en.md) |

## Shortcuts
| Key | Does |
|---|---|
| Space | play / pause |
| `S` | split at the yellow line |
| Delete | remove the selection |
| ← → | one frame (with Shift: one second) |
| `[` `]` | slower, faster |
| ⌘Z / ⇧⌘Z | undo / redo |
| ⌘E | export |
| `?` | show all |

⌘ is Ctrl on Windows and Linux.

## When something goes wrong
| What you see | What to do |
|---|---|
| **記憶體不夠** (not enough memory) | Close browser tabs and large programs. The preview resumes by itself; press export again |
| The install stopped halfway | Open it again; it continues where it stopped |
| Rough edges around the person | Filming on green `#00B140` or blue `#0047BB` helps most; light it evenly and step away from it |
| Many wrong words in captions | Save names and brands in **詞庫** (glossary), then transcribe again |
| **疊太滿**, **太久沒換畫面** (crowded, same picture too long) | Only advice; you can export anyway |
| Not sure what is missing | Run `python3 app/studio/checkup.py` |

Still stuck? Open an [issue](../../../issues) with your system and the message on screen. Remove personal details from file names first.
