# Tutorial: your first video
[中文](TUTORIAL.md) | [Home](../README.en.md)

You will end up with a vertical clip with captions, a comic background and music. Every step can be undone with ⌘Z (Ctrl+Z on Windows and Linux), and your original footage is never changed. If the interface opens in Chinese, press **EN** at the top right. On a narrow window some buttons move into **More**.

**Have ready:** a clip of yourself talking, 10 seconds to a minute. A green cloth or a plain wall behind you gives the cleanest cut-out.

## 1. Open it
Double-click `start.command` (Mac) or `start.bat` (Windows), or run `./start.sh` (Linux). The first time it asks whether to download what it needs: press Enter to agree. Your browser then opens by itself; if not, go to <http://127.0.0.1:8765>.

The installer speaks Chinese; the only answers it needs are Enter (yes) and `n` (no).

To quit, close the black command window.

## 2. Bring in your clip
![First screen](tutorial/1-import.en.jpg)

Press the yellow **Choose videos, photos or audio** or drop the file into the window. The export takes the shape of your first clip. To change it: **Settings → Ratio**, top right.

## 3. Cut the silences
Press **Cut silence** above the timeline.

- Too tight? Set the menu next to it to **Keep breaths**.
- Cut too much? **What was cut** brings back single cuts.
- By hand: move the yellow line, press `S` to split, select a piece, press Delete.

## 4. Add captions
The first time, install speech recognition (about 600 MB, once): close the workbench, run `bash tools/setup.sh captions` (Mac, Linux) or `start.bat captions` (Windows), and open it again.

1. Choose **Text → Captions & voice-over**
2. Press **Auto captions** and wait
3. Fix wrong words in the boxes on the left

It all runs on your computer. With this installed, **Cut fillers** removes ums and repeated sentences, and in **Transcript** deleting words also cuts them from the video.

## 5. Add a comic background and a big word
![Library](tutorial/2-library.en.jpg)

1. Choose **Media → My media**, then **Free materials**
2. Type `party` in the search box and press Enter
3. Hover over **Comic party** and press ＋. It lands at the yellow line, behind you
4. Search `key point` and add **Key point** the same way (its lettering is Chinese; for your own words use **Text → Styled text**). It places itself where it does not hide your head

Drag the right edge of an item in the timeline to change its length, or drag the item to move it. Size, position and motion are in the panel on the right. More comic looks: **Effects → Effects**, categories **Manga style** and **American comic style**.

## 6. Music and volume
1. **Media → My media**, then **Music library**. Listen with the play button, add with ＋
2. Press **Volume** above the timeline, then **Auto-balance**

![Volume](tutorial/3-volume.en.jpg)

Speech goes to a standard level, music to a level that does not fight it.

## 7. Export
Press **Export**, top right. A link to the finished video appears next to it. The file is in your Movies/Videos folder under `BeatCut/<project>/studio/exports`.

![Result](tutorial/4-result.jpg)

This example was made with exactly these steps: a 19.7-second clip, 14.4 seconds after cutting silences. The person is AI-generated and the voice is synthetic.

For several shapes at once: in **Settings** tick 9:16, 1:1 and 16:9 next to **Export several** and press **Export in order**.

---

## Try next
| To do this | Go to |
|---|---|
| Plan shots before filming | **Storyboard** → **Paste script**, one shot per line |
| Turn a sentence into a moving comic card | **Storyboard**, switch that shot to an effect card |
| Apply a whole style | **Templates → Apply template** |
| Keep this look for the next video | **Save as template**, top right |
| Find the best parts of a long video | **Transcript** → **Pick highlights** |
| Blur the background, change exposure | **Effects → Effects**, search `camera` |
| Smooth skin, light make-up | **Effects → Effects**, search `skin` |
| Continue in Premiere or DaVinci Resolve | **Text → Captions & voice-over**, download EDL or FCPXML |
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
| **Not enough memory** | Close browser tabs and large programs. The preview resumes by itself; press export again |
| The install stopped halfway | Open it again; it continues where it stopped |
| Rough edges around the person | Filming on green `#00B140` or blue `#0047BB` helps most; light it evenly and step away from it |
| Many wrong words in captions | Save names and brands in **Word list**, then transcribe again |
| **Too crowded**, **Same picture for too long** | Only advice; you can export anyway |
| Not sure what is missing | Run `python3 app/studio/checkup.py` |

Still stuck? Open an [issue](../../../issues) with your system and the message on screen. Remove personal details from file names first.
