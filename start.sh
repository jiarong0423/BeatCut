#!/bin/bash
# Linux 用這個開；內容和 Mac 的 start.command 同一份。
exec bash "$(dirname "$0")/start.command" "$@"
