# BeatCut

**Edit videos on your own computer, with an asset library built in and comic effects that never cover your face.**

[中文](README.md) | [Tutorial](docs/TUTORIAL.en.md) | [Architecture](docs/ARCHITECTURE.en.md) | [For AI assistants](docs/MCP.en.md)

![Demo](docs/demo.gif)

The person in the demo is AI-generated; the green backdrop on the left was composited in.

> The interface is in English and Traditional Chinese. It follows your browser's language; the **EN / 中** button at the top right switches it. The project started in Taiwan, so some ready-made word stickers are drawn in Chinese.

## What makes it different
**1. A library that is ready when you open it**
- 168 comic backgrounds, words, stickers, variety-show captions, green-screen overlays and sounds, plus 115 sound effects and 30 songs. All CC0: commercial use, no credit needed.
- One click sets things up: comic backgrounds go behind the person, green is removed, big words land where they do not hide the head.
- Stickers and words move: eight looping motions such as shake, bounce and pulse, usable on your own images too.
- Drop your own pack into `packs/` and it shows up. Assets without a licence are not listed.

**2. Japanese and American comic effects, drawn behind the person**
- 39 of them, 22 with six colour schemes each: speed lines, impact words, power aura, shojo, comic cover and more.
- People and faces are found automatically; text and effects keep clear of them.

![Library](docs/tutorial/2-library.en.jpg)

## Start
Get the whole project first: **Code → Download ZIP** on this page (about 190 MB, assets included), then unzip it.

| Computer | How to open it | If the system blocks it |
|---|---|---|
| Mac | double-click `start.command` | System Settings → Privacy & Security → Open Anyway |
| Windows 10, 11 | double-click `start.bat` | More info → Run anyway |
| Linux | run `./start.sh` | |

The first run lists what it needs and how big it is (about 140–280 MB), downloads only after you agree, checks every file, and keeps everything in `.runtime/` inside this folder. Delete that folder to uninstall. The installer speaks Chinese: press Enter to agree, or type `n` to cancel. The system may block it because this project is not registered with Apple or Microsoft.

**For automatic captions**, run `bash tools/setup.sh captions` (Mac, Linux) or `start.bat captions` (Windows). The speech model (about 490 MB) goes into `.cache/huggingface` in your user folder; to remove it, delete the `Systran--faster-whisper-small` folder there.

**By hand:** you need Python 3.10+ and [ffmpeg](https://ffmpeg.org/download.html).
```
pip install -r requirements.txt
python3 app/studio/checkup.py      # tells you what is missing and where to get it; installs nothing
python3 app/studio/server.py       # open http://127.0.0.1:8765
```
Projects live in `BeatCut` inside your Movies/Videos folder; set `BEATCUT_HOME` to change that.

## Also included
- Cutting, silence and filler removal, editing by deleting words in the transcript, speed, beat sync
- On-device captions in Traditional Chinese and English
- Vertical, square and wide export in one go, framed around the face
- A storyboard: lay out shots before you film, swap the footage in later
- One-click sound levels, camera-style exposure and blur, skin and make-up touch-up that never changes face shape
- 40 templates, and a free [MCP server](docs/MCP.en.md) so an AI assistant can edit for you

## Your footage stays on your computer
Editing, cut-outs, captions and export all run locally. No account, no tracking. The network is used only to install, or to fetch a font or the speech model, and only when you ask for it.

## Known limits
- The ready-made word stickers and variety-show captions have Chinese drawn into the picture. For English words, use the styled text effects, where you type your own. The installer, the MCP tool descriptions and the code comments are still in Chinese.
- People have used it on one Apple-silicon Mac only. Windows, Linux and Intel Macs have been installed and exported on automatically by GitHub test machines, but nobody has reported back yet. Please [report problems](../../issues).
- Export needs memory: 16 GB recommended. When there is too little it does not start, and says why. On Windows it cannot pause midway; it warns, then stops.
- On ordinary backgrounds the bundled small model can miss edges in dark scenes, matching colours or overlapping people. A flat, evenly lit green `#00B140` or blue `#0047BB` backdrop gives the cleanest result.
- It avoids people and faces, not products held in the hand.
- Automatic captions were checked with 20 seconds of computer speech only (97% of characters right). Real voices and noisy rooms will be worse; read them before you export.

## Licence
Code MIT, asset pack CC0-1.0. Fonts, models and sounds: [THIRD_PARTY.md](THIRD_PARTY.md). To add assets or effects, see [CONTRIBUTING.md](CONTRIBUTING.md).

Made by [jiarong0423](https://github.com/jiarong0423) with Claude, see [AUTHORS.md](AUTHORS.md).
