# Let your HomePod glow

[![IIIA-4](https://img.shields.io/badge/IIIA-4-8E61E5)](https://ersansan233.github.io/IIIA/)

中文 | [English](README.en.md)

让 **网易云音乐** 在 HomePod mini 上显示 Sound Glow（声音光晕）灯效。

HomePod 的灯效颜色取自当前播放曲目的专辑封面。网易云音乐经 AirPlay 投送时不会把封面交给 HomePod，因此灯效不亮或不显示颜色。本项目在 Mac 上拦下网易云的音频与封面，用 AirPlay 2 协议一并推送到 HomePod，使声音继续从 HomePod 播出，同时灯效显示当前曲目的真实封面主色。

## 效果

- 声音从 HomePod 输出，本机不再发声，无回声
- 灯效取当前曲目的真实专辑封面主色
- 切歌时自动跟随曲目更换颜色

## 系统要求

- macOS 14.2 或更高（实测 27.0.1，Apple Silicon）
- HomePod 或 HomePod mini，固件 27.2 或更高（实测 27.2.1）
- 网易云音乐 Mac 客户端（实测 3.1.15）
- Mac 与 HomePod 位于同一局域网
- 第三方参考项目 DualPod 提供的运行时工具（`cliairplay`、`audiotee`），需自行下载，见下节

无需管理员密码、无需修改「家庭」App 设置、无需安装后台服务。首次运行时系统会请求一次「录制系统音频」授权，用于抓取网易云的音频；这是唯一需要的额外权限。

**从终端启动时需注意**：若通过「终端」（Terminal）等 App 手动运行本程序，须先到「系统设置 → 隐私与安全性 → 屏幕录制与系统音频录制」中，把你所用的终端 App 勾选授权，否则抓不到音频，HomePod 只会亮灯而不出声。授权后需重启终端生效。

## 首次配置

HomePod 的地址与 AirPlay 连接参数属于设备专属信息，只保存在本机、不进入版本控制。首次使用需创建本机配置：

```bash
cp runtime/state/local-config.example.json runtime/state/local-config.json
```

然后编辑 `local-config.json`，填入三项：

- `homepod_ip`：HomePod 的局域网 IP。可用 `dns-sd -G v4 <设备名>.local` 查询。
- `airplay_txt`：HomePod 的 AirPlay TXT 记录。可用 `dns-sd -Z _airplay._tcp local` 找到 `model=AudioAccessory…` 那条设备，取其中的 TXT 字符串整段填入。
- `dualpod_runtime`：DualPod 运行时目录的路径，指向其中的 `DualPod.app/Contents/Resources/runtime`。留空则使用默认路径 `~/Documents/GitHub/_references/DualPod/DualPod.app/Contents/Resources/runtime`。

`local-config.json` 已被 `.gitignore` 排除，不会被提交。也可用 `--ip X.X.X.X` 临时覆盖地址，用 `--volume 0-100` 设置 HomePod 初始音量（默认 50，设为 0 会静音）。

### 播放稳定性

程序把 AirPlay 时序跑在单调时钟上，避免系统时间被校准时造成音乐卡顿或前后窜。若网络状况不佳、卡顿仍偶有发生，可调高接收端缓冲：

```bash
python3 soundglow_bridge.py --latency 1200
```

`--latency` 为 AirPlay 接收端缓冲深度，范围 600–3000 ms，默认 600。数值越大越能吸收网络抖动，但切歌后颜色与声音的响应会相应变慢。运行时若检测到时间线重置，程序会在终端给出提示及建议值。

### 准备 DualPod 运行时

`cliairplay` 与 `audiotee` 来自第三方项目 [DualPod](https://github.com/NightLightTw/dualpod)，不属于本仓库，不随本项目分发。请自行从其 Releases 下载并解压，将其中的 `DualPod.app` 放到一个固定位置（默认 `~/Documents/GitHub/_references/DualPod/`），再在 `local-config.json` 的 `dualpod_runtime` 中指向该 `app` 内的 `Contents/Resources/runtime` 目录。程序运行时会检查这两个二进制是否存在，缺失则提示。

## 使用方法

1. 打开网易云音乐并开始播放。
2. 在终端运行：

   ```bash
   python3 soundglow_bridge.py
   ```

   需要调整音量时加 `--volume`，例如 `python3 soundglow_bridge.py --volume 35`。

3. 程序会自动接管 HomePod 的 AirPlay 会话，推送音频与当前曲目封面。切歌时自动更新。
4. 按 `Ctrl+C` 停止，HomePod 会话随之释放。

若 HomePod 被其他播放源抢占（例如你在手机上用别的 App 切到这台 HomePod），程序会检测到会话断开并提示退出。待对方停止播放后，运行恢复脚本重新接管：

```bash
./reconnect.sh
```

## 工作原理

HomePod 的 Sound Glow 灯色取自 AirPlay 会话中「正在播放」的专辑封面。要让灯效显示网易云的真实封面，必须接管这个会话，把音频和封面一起送上去。

程序由三个部分组成：

| 组件 | 作用 |
| --- | --- |
| `nowplaying-cli` | 从 macOS 媒体信息中心读取网易云当前曲目的标题、艺人与封面 |
| `audiotee`（来自 DualPod） | 用 Core Audio 进程抽头抓取网易云进程的音频，并用静音原路径避免本机回声 |
| `cliairplay`（来自 DualPod） | 以 AirPlay 2 协议把音频与封面推送到 HomePod |

推送顺序是关键：先发送 `START` 使会话进入播放态，再发送曲目元数据，约两秒后单独发送封面。缺少 `START` 时，HomePod 只会显示暗白色待机灯；只送元数据不送封面时同样不显示真实颜色。

音频经由网络协议直接送达 HomePod，不经过 macOS 的声音输出设备，因此系统「声音」设置里仍显示默认输出设备为扬声器，看不到 HomePod。这是正常现象。

## 已知限制

- HomePod 同一时刻只承载一个 AirPlay 会话。本程序接管会话期间，其他设备无法向这台 HomePod 投送；被其他播放源抢占后需手动运行 `./reconnect.sh` 恢复。
- 音频经进程抽头与网络转发，存在约 200 毫秒延迟，听音乐不受影响，不适合看视频。
- 网络抖动较大时可能仍有轻微卡顿；可用 `--latency` 调高缓冲缓解，代价是切歌响应变慢。
- 只抓取网易云主进程，需保持网易云处于运行状态。
- 网络环境变化（切换 Wi-Fi、HomePod 断电或重启）后需重新运行恢复脚本。
- HomePod 的 IP 与 TXT 记录保存在本机 `runtime/state/local-config.json`（未纳入版本控制）；换设备或网络后需按「首次配置」更新，也可用 `--ip` 参数临时指定地址。

## 目录结构

```
.
├── soundglow_bridge.py              主程序
├── reconnect.sh                     会话断开后的恢复脚本
├── nowplaying-cli/                  读取媒体信息的工具（本地编译）
└── runtime/state/
    ├── local-config.example.json    本机配置模板（可入库，占位符）
    ├── local-config.json            本机实际配置（含设备信息，不入库）
    └── cover-test.jpg               测试时自动生成的自制封面（不入库）
```

## 测试模式

在不抓取音频的情况下，验证灯效链路是否成立：

```bash
python3 soundglow_bridge.py --test
```

程序会自行生成一张 100×100 的自制测试封面（左紫右橙，无版权），写到 `runtime/state/cover-test.jpg` 并推送。若 HomePod 顶部亮起紫色或橙色，说明灯效链路正常。该封面在运行时生成，不随仓库分发。

## 相关：全局蹦迪灯

另有一个完全独立的拓展玩具 `disco_light.py`：不绑定播放器，捕获系统所有声音推到 HomePod，封面循环深红/深绿/深蓝让灯蹦迪。**仅供娱乐把玩，不建议日常使用**；日常听歌请用主程序。与本项目代码互不依赖，详见 [DISCO.md](DISCO.md)。

## 许可证

本项目采用 GPL-3.0。第三方组件分别遵循各自的许可证：`nowplaying-cli` 见 `nowplaying-cli/LICENSE`；`cliairplay`、`audiotee` 与 DualPod 遵循其各自仓库中的许可证。

## 致谢

- [nowplaying-cli](https://github.com/kirtan-shah/nowplaying-cli) — 读取系统媒体信息
- [airplay-cli](https://github.com/music-assistant/airplay-cli) — AirPlay 2 发送端
- [audiotee](https://github.com/makeusabrew/audiotee) — 进程音频抽头
- [DualPod](https://github.com/NightLightTw/dualpod) — 上述工具的整合与灯效触发方案参考
