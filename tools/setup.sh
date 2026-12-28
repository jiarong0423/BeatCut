#!/bin/bash
# Mac、Linux 的安裝（start.command 會自己叫）：先問，再下載 uv，其他交給 install.py。全部放在這個資料夾的 .runtime/。
#   bash tools/setup.sh            裝基本的
#   bash tools/setup.sh captions   加裝自動上字幕
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
export BEATCUT_RUNTIME="${BEATCUT_RUNTIME:-$HERE/.runtime}"
export BEATCUT_RUNTIME_LIST="${BEATCUT_RUNTIME_LIST:-$HERE/tools/runtime.txt}"
RUN="$BEATCUT_RUNTIME"
export UV_PYTHON_INSTALL_DIR="$RUN/python" UV_CACHE_DIR="$RUN/cache" UV_NO_CONFIG=1
case "$(uname -s)" in Darwin) SYSTEM=mac;; Linux) SYSTEM=linux;; *) SYSTEM=other;; esac
case "$(uname -m)" in arm64|aarch64) CHIP="$SYSTEM-arm64";; *) CHIP="$SYSTEM-x86_64";; esac

stop() { echo; echo "沒有裝完：$1"; echo "已經裝好的會留著，再點一次會接著裝。"; exit 1; }

agree() {
    [ -z "${BEATCUT_YES:-}" ] || return 0
    echo; printf '%s' "要下載嗎？（按 Enter 開始，輸入 n 取消）"
    read -r answer || answer=n
    case "$answer" in n|N|no|NO) echo "沒有下載任何東西。"; exit 2;; esac
}

sum256() { if command -v sha256sum > /dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }

finish() { "$RUN/bin/uv" run --no-project --managed-python --python 3.12 "$HERE/tools/install.py" "$@"; }

if [ "${1:-}" = captions ]; then
    [ -x "$RUN/bin/uv" ] || stop "先點兩下打開一次工作台，裝好基本的"
    echo "加裝自動上字幕：faster-whisper 和聽寫模型（small），約 600 MB。"
    agree
    finish captions
    exit
fi

grep -q "^uv $CHIP " "$BEATCUT_RUNTIME_LIST" || stop "沒有這種電腦（$CHIP）的版本，請照 README 自己裝"
command -v curl > /dev/null || stop "少了 curl，先用系統的套件工具裝好它"
size="$(awk -v c="$CHIP" '$2==c {t+=$3} END {print t}' "$BEATCUT_RUNTIME_LIST")"
while IFS= read -r line; do line="${line//\{SIZE\}/$size}"; echo "${line//\{DIR\}/$RUN}"; done < "$HERE/tools/first_time.txt"
agree

mkdir -p "$RUN/bin" "$RUN/cache" || stop "這個資料夾不能寫入，先把工作台搬到「文件」或「下載」"
if [ ! -x "$RUN/bin/uv" ]; then
    read -r _ _ size want url <<< "$(grep "^uv $CHIP " "$BEATCUT_RUNTIME_LIST")"
    echo "下載 uv（約 $size MB）"
    curl -fL --progress-bar -o "$RUN/cache/uv.part" "$url" || { sleep 3; curl -fL --progress-bar -o "$RUN/cache/uv.part" "$url"; } || stop "uv 下載失敗，先看網路"
    [ "$(sum256 "$RUN/cache/uv.part")" = "$want" ] || stop "uv 的內容和預期的不一樣，不使用"
    tar -xzf "$RUN/cache/uv.part" -C "$RUN/bin" --strip-components 1 || stop "uv 解不開"
fi
finish base "$CHIP"
