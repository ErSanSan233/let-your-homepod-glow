#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Disco Light —— 全局蹦迪灯：不管用什么播放，把系统声音推到 HomePod，封面循环深红/深绿/深蓝。

与 soundglow_bridge.py 完全独立，互不引用、互不影响：
  - 不识别播放器、不读取 Now Playing、不读真实封面，只认系统里正在响的声音。
  - audiotee 全局捕获所有进程的音频（不带 --include-processes）。
  - cliairplay 建立 AirPlay 会话推流，封面按固定节拍单独下发 ARTWORK= 循环三色。
  - 灯色取自封面主色，Sound Glow 随深红/深绿/深蓝反复跳变。

数据流：
  系统所有进程音频 --audiotee(process tap, 全局)--> pcm --cliairplay(AirPlay 2)--> HomePod
  自制深色封面（深红/深绿/深蓝）--ARTWORK= 循环--> cliairplay --> HomePod Sound Glow

用法：
  python3 disco_light.py                    # 默认：本机静音，声音只从 HomePod 出，每 1.5 秒换色
  python3 disco_light.py --no-mute          # 本机保留声音（HomePod 也响，两边可能重叠）
  python3 disco_light.py --interval 0.5     # 每 0.5 秒换色
  python3 disco_light.py --ip X.X.X.X       # 指定 HomePod IP
"""

import argparse
import base64
import json
import os
import signal
import subprocess
import sys
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(BASE, "runtime", "state")
LOG_DIR = os.path.join(BASE, "runtime", "logs")
CONFIG_FILE = os.path.join(STATE_DIR, "local-config.json")

# 与 soundglow_bridge.py 共用本机配置与参考工具，但使用独立 FIFO/日志文件名。
# --port 是 HomePod 的 AirPlay 目标端口，固定为 7000，不能改；HomePod 同一时刻
# 只承载一个 AirPlay 会话，两个脚本本就不会同时运行，端口相同不构成冲突。
DEFAULT_RUNTIME = os.path.expanduser(
    "~/Documents/GitHub/_references/DualPod/DualPod.app/Contents/Resources/runtime")
PORT = 7000
DACP = "1A2B3D4EA1B2C3D4"

# 三张自制深色纯色 JPEG（100x100：深红 #8B0000 / 深绿 #006400 / 深蓝 #00008B），无版权，内嵌随程序分发。
# 三张字节互不相同（cliairplay 会忽略与上一张字节相同的封面）。
DISCO_COVERS = [
    ("深红", "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMQD/2wBDAAgEBAQEBAUFBQUFBQYGBgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABNAAEBAAAAAAAAAAAAAAAAAAAABwEBAQEAAAAAAAAAAAAAAAAAAAUHEAEAAAAAAAAAAAAAAAAAAAAAEQEAAAAAAAAAAAAAAAAAAAAA/8AAEQgAZABkAwEiAAIRAAMRAP/aAAwDAQACEQMRAD8AlICO0UAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB//2Q=="),
    ("深绿", "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMQD/2wBDAAgEBAQEBAUFBQUFBQYGBgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABMAAEBAAAAAAAAAAAAAAAAAAAABwEBAQAAAAAAAAAAAAAAAAAAAAYQAQAAAAAAAAAAAAAAAAAAAAARAQAAAAAAAAAAAAAAAAAAAAD/wAARCABkAGQDASIAAhEAAxEA/9oADAMBAAIRAxEAPwCcgJ1KAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP//Z"),
    ("深蓝", "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMQD/2wBDAAgEBAQEBAUFBQUFBQYGBgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABNAAEBAAAAAAAAAAAAAAAAAAAABwEBAQEAAAAAAAAAAAAAAAAAAAQHEAEAAAAAAAAAAAAAAAAAAAAAEQEAAAAAAAAAAAAAAAAAAAAA/8AAEQgAZABkAwEiAAIRAAMRAP/aAAwDAQACEQMRAD8Ah4DRUYAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAD//2Q=="),
]

os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(STATE_DIR, exist_ok=True)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def get_my_ip():
    try:
        out = subprocess.check_output(["route", "-n", "get", "default"], text=True)
        iface = [l.split(":")[1].strip() for l in out.splitlines() if "interface:" in l][0]
        return subprocess.check_output(["ipconfig", "getifaddr", iface], text=True).strip()
    except Exception:
        return None


def host_clock_offset_ns():
    """墙钟与单调时钟的差值（纳秒），供 AirPlay 时序使用，避免校时造成时间线跳变。"""
    return time.time_ns() - time.monotonic_ns()


def load_config():
    """从本机配置读取 HomePod 地址、AirPlay TXT 与参考工具路径（不入库）。"""
    if not os.path.exists(CONFIG_FILE):
        log("缺少本机配置文件: runtime/state/local-config.json")
        log("请复制 local-config.example.json 为 local-config.json，并填入 HomePod 信息。")
        sys.exit(1)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg["homepod_ip"], cfg["airplay_txt"], cfg.get("dualpod_runtime")
    except Exception as e:
        log(f"读取本机配置失败: {e}")
        sys.exit(1)


def resolve_tools(configured_runtime=None):
    runtime = os.path.expanduser(configured_runtime) if configured_runtime else DEFAULT_RUNTIME
    cli = os.path.join(runtime, "airplay-cli", "bin", "cliairplay-macos-arm64")
    tee = os.path.join(runtime, "audiotee", ".build", "release", "audiotee")
    return cli, tee


def ensure_disco_covers():
    """生成三张纯色蹦迪封面到运行时目录，返回 [(颜色名, 路径), ...]。"""
    covers = []
    for name, b64 in DISCO_COVERS:
        path = os.path.join(STATE_DIR, f"cover-disco-{name}.jpg")
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64))
        covers.append((name, path))
    return covers


def disco_loop(send, covers, interval, stop):
    """按固定节拍循环单独下发封面，只发 ARTWORK=，不动播放时间线。

    用目标时刻补偿 sleep 漂移，保证节拍均匀；落后时重新对齐，避免堆积补推。
    """
    idx = 0
    next_t = time.monotonic()
    try:
        while not stop.is_set():
            name, path = covers[idx]
            send(f"ARTWORK={path}")
            log(f"[蹦迪] 封面 -> {name}")
            idx = (idx + 1) % len(covers)
            next_t += interval
            delay = next_t - time.monotonic()
            if delay > 0:
                stop.wait(delay)
            else:
                next_t = time.monotonic()
    except (BrokenPipeError, OSError):
        pass


def main():
    ap = argparse.ArgumentParser(description="全局蹦迪灯：捕获系统音频，封面循环深红/深绿/深蓝点亮 Sound Glow")
    ap.add_argument("--interval", type=float, default=1.5,
                    help="封面切换间隔秒（默认 1.5，可小于 1）")
    ap.add_argument("--no-mute", action="store_true",
                    help="本机保留声音（默认静音本机、声音只从 HomePod 出）")
    ap.add_argument("--ip", help="HomePod IP（覆盖本机配置文件中的地址）")
    ap.add_argument("--volume", type=int, default=50, help="HomePod 初始音量 0-100（默认 50；设为 0 会静音）")
    ap.add_argument("--latency", type=int, default=600,
                    help="AirPlay 接收端缓冲深度 ms（600-3000，默认 600；卡顿明显时调高）")
    args = ap.parse_args()
    if not 0.1 <= args.interval <= 60:
        log("错误：--interval 需在 0.1 到 60 秒之间")
        sys.exit(1)
    if not 600 <= args.latency <= 3000:
        log("错误：--latency 需在 600 到 3000 之间")
        sys.exit(1)

    config_ip, txt, configured_runtime = load_config()
    cliairplay, audiotee = resolve_tools(configured_runtime)
    for tool in (cliairplay, audiotee):
        if not os.path.exists(tool):
            log(f"缺少工具: {tool}")
            log("请按 README 的说明放置 DualPod 参考项目，或在 local-config.json 中指定 dualpod_runtime")
            sys.exit(1)
    host_ip = args.ip or config_ip
    my_ip = get_my_ip()
    if not my_ip:
        log("错误：无法确定本机 IP，请检查网络连接")
        sys.exit(1)

    run_dir = os.path.join(BASE, "runtime", "session")
    os.makedirs(run_dir, exist_ok=True)
    cmd_pipe = os.path.join(run_dir, "disco-cmd")
    pcm_pipe = os.path.join(run_dir, "disco-pcm")
    for p in (cmd_pipe, pcm_pipe):
        if os.path.exists(p):
            os.remove(p)
        os.mkfifo(p)

    stamp = int(time.time())
    cli_log = open(os.path.join(LOG_DIR, f"cliairplay-disco-{stamp}.log"), "wb")
    tee_log = open(os.path.join(LOG_DIR, f"audiotee-disco-{stamp}.log"), "wb")

    # ---- 音频源：全局捕获所有进程（不带 --include-processes）----
    tee_cmd = [audiotee, "--stereo", "--sample-rate", "44100", "--chunk-duration", "0.02"]
    if not args.no_mute:
        tee_cmd.append("--mute")
    log(f"启动 audiotee 全局捕获系统音频（{'本机保留声音' if args.no_mute else '本机静音，声音只走 HomePod'}）...")
    # 先用 O_RDWR 打开读端避免与写端互相等待；stdout 裸 PCM 直接写入 FIFO
    pcm_read_fd = os.open(pcm_pipe, os.O_RDWR)
    tee_write_fd = os.open(pcm_pipe, os.O_WRONLY)
    audiotee_proc = subprocess.Popen(tee_cmd, stdout=tee_write_fd, stderr=tee_log)

    # ---- 启动 cliairplay ----
    offset_ns = host_clock_offset_ns()

    def now_ms():
        return (time.monotonic_ns() + offset_ns) // 1_000_000

    cmd = [
        cliairplay, "--protocol", "airplay2", "--ap2-native", "--timing", "ntp",
        "--if", my_ip, "--dacp", DACP, "--port", str(PORT),
        "--latency", str(args.latency), "--volume", str(args.volume), "--debug", "5",
        "--clock-offset-ns", str(offset_ns),
        "--txt", txt, "--cmdpipe", cmd_pipe, host_ip,
    ]
    log(f"启动 cliairplay -> {host_ip} (本机 {my_ip})")
    proc = subprocess.Popen(cmd, stdin=pcm_read_fd, stdout=cli_log, stderr=subprocess.STDOUT)

    cmd_fd = os.open(cmd_pipe, os.O_RDWR)

    def send(s):
        os.write(cmd_fd, (s + "\n").encode("utf-8"))

    disco_stop = threading.Event()

    def read_log_text():
        try:
            with open(cli_log.name, "rb") as f:
                return f.read().decode("utf-8", "ignore")
        except Exception:
            return ""

    def stop_all():
        disco_stop.set()
        try:
            send("ACTION=DISCONNECT")
        except Exception:
            pass
        for p in (proc, audiotee_proc):
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        for f in (cli_log, tee_log):
            try:
                f.close()
            except Exception:
                pass
        for p in (cmd_pipe, pcm_pipe):
            try:
                os.remove(p)
            except OSError:
                pass

    def cleanup(signum=None, frame=None):
        stop_all()
        sys.exit(0)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    # 等待会话就绪
    log("等待 AirPlay 会话就绪...")
    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            content = open(cli_log.name, "rb").read().decode("utf-8", "ignore")
            if "[STATUS] connected" in content or "mrp path=command status=200" in content:
                break
        except Exception:
            pass
        if proc.poll() is not None:
            break
        time.sleep(0.5)

    if proc.poll() is not None:
        log(f"cliairplay 退出，返回码 {proc.returncode}")
        log(open(cli_log.name, "rb").read().decode("utf-8", "ignore")[-2000:])
        stop_all()
        sys.exit(1)

    # ACTION=START 进入播放态，灯才会渲染封面主色
    start_ms = now_ms() + 600
    send(f"START_UNIX_MS={start_ms}\nACTION=START")
    # 一次 SENDMETA 点亮灯（会把灯置白），之后由蹦迪线程用纯色封面覆盖
    send(f"TITLE=Disco Light\nARTIST=System Audio\nITEMID=disco-light\nACTION=SENDMETA")
    log(f"已开始播放；日志: {cli_log.name}")

    covers = ensure_disco_covers()
    threading.Thread(target=disco_loop,
                     args=(send, covers, args.interval, disco_stop), daemon=True).start()
    log(f"蹦迪模式：每 {args.interval} 秒循环 深红 -> 深绿 -> 深蓝，按 Ctrl+C 退出")

    last_reanchors = 0
    try:
        while True:
            if proc.poll() is not None:
                log("=" * 56)
                log("AirPlay 会话已断开（HomePod 被其他播放源抢占）")
                log("要恢复，请按 Ctrl+C 后重新运行本脚本")
                log("=" * 56)
                break
            if audiotee_proc.poll() is not None:
                log("audiotee 意外退出，停止")
                break
            reanchors = read_log_text().count("[STATUS] REANCHOR")
            if reanchors > last_reanchors:
                log(f"检测到 {reanchors - last_reanchors} 次音频时间线重置（累计 {reanchors} 次）"
                    "——可能造成轻微卡顿；如明显可调高 --latency")
                last_reanchors = reanchors
            time.sleep(1)
    finally:
        stop_all()


if __name__ == "__main__":
    main()
