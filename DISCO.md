# 全局蹦迪灯（Disco Light）

[English](DISCO.en.md) | 中文

> **注意：这是一个拓展玩具，只供娱乐把玩，不建议日常使用。**
> 日常听歌请使用 `soundglow_bridge.py`（显示真实专辑封面）。本工具会让灯持续闪烁纯色，且会接管系统全部音频，不适合作为常规播放方式。

一个与 `soundglow_bridge.py` **完全独立**的小工具：不管声音来自哪个播放器（网易云、QQ 音乐、Spotify、浏览器、游戏），都会把系统里正在响的声音推到 HomePod，并让 Sound Glow 灯按固定节拍在深红、深绿、深蓝之间循环跳变。

它不识别播放器、不读 Now Playing、不读真实封面，只认系统音频和自制纯色封面。

## 前提

- 与桥接脚本相同：已配置好 `runtime/state/local-config.json`，并放置好 DualPod 参考运行时（`cliairplay` 与 `audiotee`）。
- 共享同一份本机配置，但使用独立的 FIFO 与日志文件名，两者互不干扰。
- HomePod 同一时刻只承载一个 AirPlay 会话：本工具与 `soundglow_bridge.py` 不会同时生效，用哪个就只运行哪个。

## 用法

```bash
python3 disco_light.py                         # 默认：每 1.5 秒换色，本机静音，声音只从 HomePod 出
python3 disco_light.py --interval 0.5          # 每 0.5 秒换色
python3 disco_light.py --no-mute               # 本机保留声音（HomePod 也响，两边可能重叠）
python3 disco_light.py --ip X.X.X.X            # 指定 HomePod IP
python3 disco_light.py --volume 35             # 设置 HomePod 初始音量
python3 disco_light.py --latency 1200          # 卡顿明显时调高缓冲
```

按 `Ctrl+C` 退出并释放会话。

## 参数

| 参数 | 说明 |
|---|---|
| `--interval` | 换色间隔秒数，范围 0.1–60，默认 1.5（可小于 1） |
| `--no-mute` | 本机保留声音；默认不加，本机静音、声音只走 HomePod |
| `--ip` | 覆盖本机配置中的 HomePod 地址 |
| `--volume` | HomePod 初始音量 0–100，默认 50（设为 0 会静音） |
| `--latency` | 接收端缓冲深度 600–3000 ms，默认 600 |

## 工作原理

- `audiotee` 不带 `--include-processes`，即全局捕获所有进程的系统音频。
- 默认加 `--mute`：被捕获的本机声音静音，只从 HomePod 出；`--no-mute` 则本机照常出声，HomePod 也响，两者可能重叠或回声。
- `cliairplay` 建立 AirPlay 2 会话推流；三张自制纯色封面以 `ARTWORK=` 单独下发循环，不动播放时间线。
- 三色封面内嵌为 base64，运行时生成到被忽略的目录，无版权问题、不入库。

## 与桥接脚本的区别

| | `soundglow_bridge.py` | `disco_light.py` |
|---|---|---|
| 音频来源 | 仅网易云主进程 | 系统所有进程 |
| 封面 | 真实专辑封面 | 深红/深绿/深蓝循环 |
| 依赖播放器 | 是 | 否 |
| 用途 | 正常听歌 | 玩灯效 |

两者是完全独立的两个程序，代码互不引用。
