#!/bin/bash
# Mac 點兩下就開；Linux 跑 ./start.sh。關掉這個視窗就結束。第一次會問要不要下載需要的東西，全部放在這個資料夾的 .runtime/。
cd "$(dirname "$0")" || exit 1
RUN="${BEATCUT_RUNTIME:-$PWD/.runtime}"
PORT="${BEATCUT_PORT:-8765}"

sum256() { if command -v sha256sum > /dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
bye() { echo; read -r -p "按 Enter 關閉"; exit 1; }
fresh() { [ -x "$RUN/venv/bin/python" ] && [ "$(cat "$RUN/ready" 2>/dev/null)" = "$(sum256 requirements.lock)" ]; }
own() {   # 電腦裡本來就裝齊的人，直接用自己的 Python
    command -v python3 > /dev/null || return 1
    if [ "$(uname -s)" = Darwin ] && [ "$(command -v python3)" = /usr/bin/python3 ]; then
        xcode-select -p > /dev/null 2>&1 || return 1                # 新 Mac 的 python3 是空殼，一叫就跳安裝視窗
    fi
    python3 -B app/studio/checkup.py > /dev/null 2>&1
}

if [ -n "${BEATCUT_PYTHON:-}" ]; then
    PY="$BEATCUT_PYTHON"
elif ! fresh && [ -z "${BEATCUT_RUNTIME:-}" ] && own; then
    PY=python3
else
    fresh || bash tools/setup.sh || bye
    PY="$RUN/venv/bin/python"
    export PATH="$RUN/bin:$PATH"
fi
"$PY" -B app/studio/checkup.py || { echo; echo "先照上面補齊，再點一次。"; bye; }
if [ -z "${BEATCUT_NO_OPEN:-}" ]; then
    (sleep 2; if command -v xdg-open > /dev/null; then xdg-open "http://127.0.0.1:$PORT/"; else open "http://127.0.0.1:$PORT/"; fi) > /dev/null 2>&1 &
fi
exec "$PY" -B app/studio/server.py --port "$PORT"
