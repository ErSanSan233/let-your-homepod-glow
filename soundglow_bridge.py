#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SoundGlow Bridge —— 把网易云音乐的播放与真实封面一起推送到 HomePod，点亮 Sound Glow。

思路：
  HomePod 同一时刻只承载一个 AirPlay 会话，且 Sound Glow 灯色取自该会话 Now Playing 封面。
  因此本程序接管这个会话：抓取网易云进程的声音，连同真实封面一起推上去。
  这样声音仍从 HomePod 出、灯效取真实封面主色，两者统一在一个会话里。

  数据流：
    网易云进程音频 --audiotee(process tap, --mute)--> pcm --cliairplay(AirPlay 2)--> HomePod
    网易云 Now Playing --nowplaying-cli--> 标题/艺人/封面 --> cliairplay cmdpipe (SENDMETA + ARTWORK)

权限：
  - 系统录音授权（Core Audio 进程抓取，系统弹窗一次）
  - 无需管理员密码、无需家庭 App 免密、无后台 daemon

用法：
  python3 soundglow_bridge.py                 # 正式运行
  python3 soundglow_bridge.py --test          # 用测试封面 + 静音流验证灯效链路（不抓音频）
  python3 soundglow_bridge.py --ip X.X.X.X    # 指定 HomePod IP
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
NP_CLI = os.path.join(BASE, "nowplaying-cli", "nowplaying-cli")
STATE_DIR = os.path.join(BASE, "runtime", "state")
LOG_DIR = os.path.join(BASE, "runtime", "logs")
CONFIG_FILE = os.path.join(STATE_DIR, "local-config.json")

# DualPod 是第三方参考项目，不随本仓库分发。其运行时目录由本机配置指定，
# 默认放在仓库同级的参考目录，可用 ~ 开头省略家目录。
DEFAULT_RUNTIME = os.path.expanduser(
    "~/Documents/GitHub/_references/DualPod/DualPod.app/Contents/Resources/runtime")

PORT = 7000
DACP = "1A2B3D4EA1B2C3D4"
SENDMETA_TO_ARTWORK_DELAY = 2.0
POLL_INTERVAL = 1.0
SILENCE_FRAME = b"\x00" * 17640  # 测试模式用：0.1 秒静音

# 测试封面：自制 100x100 JPEG（左紫右橙），无版权，随程序分发。
# 仅用于 --test 验证灯效链路，解码后写到被 .gitignore 忽略的运行时目录。
TEST_COVER_B64 = (
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMQD/2wBDAAgEBAQEBAUFBQUFBQYGBgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABjAAEBAQEAAAAAAAAAAAAAAAAABQYHAQEAAwEBAAAAAAAAAAAAAAAABgUDBwgQAQACAwEAAAAAAAAAAAAAAAAEAwa0NoQRAQABAgcBAAAAAAAAAAAAAAAEAwYBBTS0snU2c//AABEIAGQAZAMBIgACEQADEQD/2gAMAwEAAhEDEQA/AMmAni7AAAAbvDebg+jYtU0zDebg+jYtU3B7v9bcHb5luqqRwdFG+FLhgAK5qAAAA5iA9EouAAAA3eG83B9GxappmG83B9GxapuD3f624O3zLdVUjg6KN8KXDAAVzUAAABzEB6JRcAAABu8N5uD6Ni1TTMN5uD6Ni1TcHu/1twdvmW6qpHB0Ub4UuGAArmoAAADmID0Si4AAADd4bzcH0bFqmmYbzcH0bFqm4Pd/rbg7fMt1VSODoo3wpcMABXNQAAAHMQHolFwAAAG7w3m4Po2LVNMw3m4Po2LVNwe7/W3B2+ZbqqkcHRRvhS4YACuagAAAOYgPRKLgAAAN3hvNwfRsWqaZhvNwfRsWqbg93+tuDt8y3VVI4OijfClwwAFc1AAAAcxAeiUXAAAAbvDebg+jYtU0zDebg+jYtU3B7v8AW3B2+ZbqqkcHRRvhS4YACuagAAAP/9k="
)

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
    """墙钟与单调时钟的差值（纳秒）。

    传给 cliairplay 的 --clock-offset-ns 后，AirPlay 时序与 START_UNIX_MS 都基于
    单调时钟运行，不再随系统时间被 NTP 校时而跳变。这是播放稳定性的关键：
    墙钟一旦被校时，时间线会被向前 splice，听感上就是卡顿或前后窜。
    """
    return time.time_ns() - time.monotonic_ns()


def load_config():
    """从本机配置读取 HomePod 的地址与 AirPlay TXT 记录。

    配置文件 runtime/state/local-config.json 含设备标识，已被 .gitignore 排除，
    不会进入版本控制。首次使用请参考 local-config.example.json 创建。
    """
    if not os.path.exists(CONFIG_FILE):
        log("缺少本机配置文件: runtime/state/local-config.json")
        log("请复制 local-config.example.json 为 local-config.json，并填入你的 HomePod 信息。")
        sys.exit(1)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg["homepod_ip"], cfg["airplay_txt"], cfg.get("dualpod_runtime")
    except Exception as e:
        log(f"读取本机配置失败: {e}")
        sys.exit(1)


def resolve_tools(configured_runtime=None):
    """定位 DualPod 提供的 cliairplay 与 audiotee 二进制。

    参考项目不入库，路径取自本机配置；未配置时使用默认参考目录。
    """
    runtime = os.path.expanduser(configured_runtime) if configured_runtime else DEFAULT_RUNTIME
    cli = os.path.join(runtime, "airplay-cli", "bin", "cliairplay-macos-arm64")
    tee = os.path.join(runtime, "audiotee", ".build", "release", "audiotee")
    return cli, tee


def ensure_test_cover():
    """生成自制测试封面（100x100，左紫右橙）到运行时目录，返回路径。"""
    path = os.path.join(STATE_DIR, "cover-test.jpg")
    with open(path, "wb") as f:
        f.write(base64.b64decode(TEST_COVER_B64))
    return path


def find_netease_pids():
    """找出网易云主进程 PID（音频由主进程输出；helper 进程无法建立 tap）。"""
    try:
        out = subprocess.check_output(
            ["pgrep", "-f", "/Applications/NeteaseMusic.app/Contents/MacOS/NeteaseMusic$"],
            text=True,
        )
        pids = [int(x) for x in out.split()]
        if pids:
            return pids[:1]
        # 兜底：pgrep -f 主可执行名
        out = subprocess.check_output(["pgrep", "-x", "NeteaseMusic"], text=True)
        return [int(x) for x in out.split()][:1]
    except Exception:
        return []


def read_now_playing():
    try:
        out = subprocess.check_output(
            [NP_CLI, "get", "--json", "title", "artist", "album", "duration",
             "playbackRate", "artworkData", "clientBundleIdentifier"],
            stderr=subprocess.DEVNULL, timeout=5,
        )
        d = json.loads(out)
        if not d.get("title"):
            return None
        rate = d.get("playbackRate")
        if rate is not None and float(rate) == 0:
            return None
        bundle = d.get("clientBundleIdentifier") or ""
        if bundle and "netease" not in bundle.lower():
            return None
        return d
    except Exception:
        return None


def save_artwork(d, path):
    art = d.get("artworkData") or d.get("kMRMediaRemoteNowPlayingInfoArtworkData")
    if not art:
        return None
    try:
        raw = base64.b64decode(art)
        if not raw.startswith(b"\xff\xd8") or b"\xff\xd9" not in raw[-256:]:
            return None
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
        return path
    except Exception:
        return None


def write_silence(pcm_fd, stop):
    """测试模式：按固定节奏持续写静音维持会话。

    用目标时刻补偿 sleep 漂移；若按固定 sleep(0.1)，微小误差会累积，
    供给节奏偏离 44100 Hz，被 cliairplay 判为 delivery stall 而重锚定。
    """
    step = len(SILENCE_FRAME) / 4 / 44100.0  # 每帧块对应的秒数
    next_t = time.monotonic()
    try:
        while not stop.is_set():
            os.write(pcm_fd, SILENCE_FRAME)
            next_t += step
            delay = next_t - time.monotonic()
            if delay > 0:
                stop.wait(delay)
            else:
                next_t = time.monotonic()  # 已落后，重新对齐
    except (BrokenPipeError, OSError):
        pass


def main():
    ap = argparse.ArgumentParser(description="把网易云播放与真封面推送到 HomePod 点亮 Sound Glow")
    ap.add_argument("--test", action="store_true", help="测试模式：静音流+测试封面，不抓音频")
    ap.add_argument("--ip", help="HomePod IP（覆盖本机配置文件中的地址）")
    ap.add_argument("--volume", type=int, default=50, help="HomePod 初始音量 0-100（默认 50；设为 0 会静音）")
    ap.add_argument("--latency", type=int, default=600,
                    help="AirPlay 接收端缓冲深度 ms（600-3000，默认 600；卡顿明显时调高，切歌响应会变慢）")
    args = ap.parse_args()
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
    test_cover = ensure_test_cover()

    run_dir = os.path.join(BASE, "runtime", "session")
    os.makedirs(run_dir, exist_ok=True)
    cmd_pipe = os.path.join(run_dir, "cmd")
    pcm_pipe = os.path.join(run_dir, "pcm")
    for p in (cmd_pipe, pcm_pipe):
        if os.path.exists(p):
            os.remove(p)
        os.mkfifo(p)

    stamp = int(time.time())
    cli_log = open(os.path.join(LOG_DIR, f"cliairplay-{stamp}.log"), "wb")

    # ---- 音频源 ----
    audiotee_proc = None
    audio_stop = threading.Event()
    if args.test:
        log("测试模式：使用静音流")
        pcm_read_fd = os.open(pcm_pipe, os.O_RDWR)
        pcm_write_fd = os.open(pcm_pipe, os.O_WRONLY)
        threading.Thread(target=write_silence, args=(pcm_write_fd, audio_stop), daemon=True).start()
    else:
        pids = find_netease_pids()
        if not pids:
            log("错误：未找到网易云音乐进程，请先打开网易云")
            sys.exit(1)
        log(f"网易云进程 PID: {pids}")
        tee_log = open(os.path.join(LOG_DIR, f"audiotee-{stamp}.log"), "wb")
        # audiotee stdout 是裸 PCM，直接写进 pcm FIFO；stderr 是 JSON 日志
        tee_cmd = [audiotee, "--stereo", "--sample-rate", "44100",
                   "--chunk-duration", "0.02", "--mute",
                   "--include-processes"] + [str(p) for p in pids]
        log("启动 audiotee 抓取网易云音频（--mute 避免本机回声）...")
        # 先用 O_RDWR 打开读端（不阻塞），避免与 audiotee 写端互相等待
        pcm_read_fd = os.open(pcm_pipe, os.O_RDWR)
        tee_write_fd = os.open(pcm_pipe, os.O_WRONLY)
        audiotee_proc = subprocess.Popen(tee_cmd, stdout=tee_write_fd, stderr=tee_log)

    # ---- 启动 cliairplay ----
    # 时钟基准：让 AirPlay 时序跑在单调时钟上，避免墙钟校时造成时间线跳变。
    # START_UNIX_MS 必须用同一基准，否则二进制内部换算会产生偏差。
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

    def session_lost():
        """检测 AirPlay 会话是否已被抢占或断开。"""
        if proc.poll() is not None:
            return True
        try:
            txt = open(cli_log.name, "rb").read().decode("utf-8", "ignore")
            return "terminating native session" in txt
        except Exception:
            return False

    def read_log_text():
        try:
            with open(cli_log.name, "rb") as f:
                return f.read().decode("utf-8", "ignore")
        except Exception:
            return ""

    def cleanup(signum=None, frame=None):
        stop_all()
        sys.exit(0)

    def stop_all():
        audio_stop.set()
        try:
            send("ACTION=DISCONNECT")
        except Exception:
            pass
        for p in (proc, audiotee_proc):
            if p is None:
                continue
            try:
                p.terminate()
                p.wait(timeout=3)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        try:
            cli_log.close()
        except Exception:
            pass
        for p in (cmd_pipe, pcm_pipe):
            try:
                os.remove(p)
            except OSError:
                pass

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

    # 关键：ACTION=START 才会进入播放态，Sound Glow 才会渲染封面主色
    start_ms = now_ms() + 600
    send(f"START_UNIX_MS={start_ms}\nACTION=START")
    log(f"已发送 ACTION=START（时钟基准: 单调时钟 + {offset_ns} ns）；日志: {cli_log.name}")

    def push_track(title, artist, album, duration, cover_path):
        log(f"推送曲目: {title} / {artist} / {album}")
        meta = f"TITLE={title}\nARTIST={artist}\nITEMID={title}|{artist}\n"
        if duration and duration > 0:
            meta += f"DURATION={int(duration)}\n"
        meta += "ACTION=SENDMETA"
        send(meta)
        time.sleep(SENDMETA_TO_ARTWORK_DELAY)
        send(f"ARTWORK={cover_path}")
        log(f"已推送封面: {cover_path}")

    try:
        if args.test:
            push_track("SoundGlow 测试", "Bridge", "", 0, test_cover)
            log("测试推送完成，按 Ctrl+C 退出")
            while True:
                time.sleep(1)
        else:
            last_key = None
            last_reanchors = 0
            log("开始轮询网易云（仅推送网易云曲目）...")
            while True:
                if proc.poll() is not None:
                    log("=" * 56)
                    log("AirPlay 会话已断开（HomePod 被其他播放源抢占）")
                    log("程序已停止。要恢复，请运行: ./reconnect.sh")
                    log("=" * 56)
                    break
                if audiotee_proc and audiotee_proc.poll() is not None:
                    log("audiotee 意外退出，停止")
                    break
                # 监控音频时间线重置：计数上升说明发送端曾供给不及时，
                # 接收端用静音填补并前移时间线，听感上就是卡顿或前后窜。
                reanchors = read_log_text().count("[STATUS] REANCHOR")
                if reanchors > last_reanchors:
                    log(f"检测到 {reanchors - last_reanchors} 次音频时间线重置"
                        f"（累计 {reanchors} 次）——可能造成轻微卡顿。")
                    if reanchors >= 3 and args.latency < 3000:
                        log("如卡顿明显，建议提高缓冲：--latency 1200（切歌响应会相应变慢）")
                    last_reanchors = reanchors
                d = read_now_playing()
                if d:
                    title = d.get("title", "")
                    artist = d.get("artist", "")
                    album = d.get("album", "")
                    duration = d.get("duration", 0) or 0
                    key = f"{title}|{artist}|{album}"
                    if key != last_key:
                        cover = os.path.join(STATE_DIR, f"cover-{abs(hash(key))}.jpg")
                        saved = save_artwork(d, cover)
                        if saved:
                            push_track(title, artist, album, duration, saved)
                            last_key = key
                        else:
                            log("未取到封面，稍后重试")
                time.sleep(POLL_INTERVAL)
    finally:
        stop_all()


if __name__ == "__main__":
    main()
