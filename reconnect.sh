#!/bin/bash
# 恢复 SoundGlow 桥接：HomePod 被其他播放源抢占、会话断开后运行此脚本。
# 用法：./reconnect.sh

cd "$(dirname "$0")" || exit 1

echo "[恢复] 清理可能残留的旧进程..."
pkill -f "python3 -u soundglow_bridge.py" 2>/dev/null
pkill -f "cliairplay-macos-arm64" 2>/dev/null
pkill -x audiotee 2>/dev/null
sleep 1
echo "[恢复] 重新启动桥接程序（Ctrl+C 停止）..."
exec python3 -u soundglow_bridge.py
