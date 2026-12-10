# Let your HomePod glow

[![IIIA-4](https://img.shields.io/badge/IIIA-4-8E61E5)](https://ersansan233.github.io/IIIA/)

[中文](README.md) | English

Make **NetEase Cloud Music** display the Sound Glow light effect on a HomePod mini.

The HomePod derives its light color from the album artwork of the currently playing track. When NetEase Cloud Music streams over AirPlay, it does not hand the artwork to the HomePod, so the effect stays dark or shows no color. This project intercepts the audio and artwork from NetEase Cloud Music on a Mac, then pushes both to the HomePod over the AirPlay 2 protocol — sound keeps playing from the HomePod while the light shows the real cover color of the current track.

## Features

- Audio plays from the HomePod; the Mac goes silent, with no echo
- The light takes the real album cover's dominant color of the current track
- Colors follow automatically when you switch tracks

## Requirements

- macOS 14.2 or later (tested on 27.0.1, Apple Silicon)
- HomePod or HomePod mini with firmware 27.2 or later (tested on 27.2.1)
- NetEase Cloud Music Mac client (tested on 3.1.15)
- Mac and HomePod on the same local network
- Runtime tools `cliairplay` and `audiotee` from the third-party [DualPod](#preparing-the-dualpod-runtime) project; download them yourself

No administrator password, no changes to the Home app, and no background service are required. On first run, macOS asks once for "Record System Audio" permission, which is used to capture NetEase Cloud Music's audio. This is the only extra permission needed.

**When launching from a terminal**: if you run the program manually from an App such as Terminal, you must first grant that terminal App permission under "System Settings → Privacy & Security → Screen & System Audio Recording". Otherwise the audio cannot be captured and the HomePod lights up but produces no sound. Restart the terminal after granting permission for it to take effect.

## First-time setup

The HomePod's address and AirPlay connection parameters are device-specific and stay on your machine, never in version control. Create the local config on first use:

```bash
cp runtime/state/local-config.example.json runtime/state/local-config.json
```

Then edit `local-config.json` and fill in three fields:

- `homepod_ip`: the HomePod's LAN IP. Query with `dns-sd -G v4 <device-name>.local`.
- `airplay_txt`: the HomePod's AirPlay TXT record. Use `dns-sd -Z _airplay._tcp local` to find the device with `model=AudioAccessory…` and paste its TXT string in full.
- `dualpod_runtime`: path to the DualPod runtime directory, pointing to `DualPod.app/Contents/Resources/runtime`. Leave empty to use the default `~/Documents/GitHub/_references/DualPod/DualPod.app/Contents/Resources/runtime`.

`local-config.json` is excluded by `.gitignore` and will not be committed. You can also use `--ip X.X.X.X` to override the address temporarily, and `--volume 0-100` to set the HomePod's initial volume (default 50; 0 mutes).

### Playback stability

The program runs the AirPlay timing on a monotonic clock, so a system clock adjustment cannot cause stuttering or forward/backward jumps in the music. If occasional stutter remains on an unstable network, increase the receiver buffer:

```bash
python3 soundglow_bridge.py --latency 1200
```

`--latency` is the AirPlay receiver buffer depth, in the range 600–3000 ms (default 600). A higher value absorbs more network jitter, but the color and audio response after a track change will be slower. When a timeline reset is detected at runtime, the program prints a notice in the terminal with a suggested value.

### Preparing the DualPod runtime

`cliairplay` and `audiotee` come from the third-party project [DualPod](https://github.com/NightLightTw/dualpod); they are not part of this repository and are not distributed with it. Download and unzip them from its Releases, place the contained `DualPod.app` in a fixed location (default `~/Documents/GitHub/_references/DualPod/`), then point `dualpod_runtime` in `local-config.json` to the `Contents/Resources/runtime` directory inside that app. At startup the program checks that both binaries exist and reports an error if either is missing.

## Usage

1. Open NetEase Cloud Music and start playback.
2. In a terminal, run:

   ```bash
   python3 soundglow_bridge.py
   ```

   To adjust the volume, add `--volume`, e.g. `python3 soundglow_bridge.py --volume 35`.

3. The program takes over the HomePod's AirPlay session and pushes the audio and current track's cover. Colors update automatically on track changes.
4. Press `Ctrl+C` to stop; the HomePod session is released.

If the HomePod is taken over by another playback source (for example, you switch another App to this HomePod on your phone), the program detects the disconnect and exits with a notice. Once the other source stops, run the recovery script to take over again:

```bash
./reconnect.sh
```

## How it works

The HomePod's Sound Glow color comes from the album artwork in the AirPlay session's "Now Playing" info. To show NetEase Cloud Music's real artwork, the program must take over that session and push the audio and artwork together.

Three components are involved:

| Component | Role |
| --- | --- |
| `nowplaying-cli` | Reads the current NetEase Cloud Music track's title, artist, and artwork from macOS's media information center |
| `audiotee` (from DualPod) | Captures NetEase Cloud Music's process audio with a Core Audio process tap and mutes the original path to avoid local echo |
| `cliairplay` (from DualPod) | Pushes audio and artwork to the HomePod over the AirPlay 2 protocol |

The push order matters: send `START` first to put the session in the playing state, then the track metadata, then the artwork on its own about two seconds later. Without `START`, the HomePod only shows a dim white standby light; sending metadata without the artwork likewise shows no real color.

Audio reaches the HomePod directly over the network protocol and does not pass through a macOS sound output device, so the system "Sound" settings still show the default output as the speakers and the HomePod is not listed. This is expected.

## Known limitations

- The HomePod carries only one AirPlay session at a time. While this program holds the session, no other device can stream to that HomePod; after being taken over, run `./reconnect.sh` manually to recover.
- Audio goes through a process tap and network forwarding, adding about 200 ms of latency. Fine for music, not suitable for video.
- Heavy network jitter may still cause slight stutter; raise the buffer with `--latency` at the cost of slower track changes.
- Only the NetEase Cloud Music main process is captured; keep NetEase Cloud Music running.
- After network changes (switching Wi-Fi, or the HomePod power-cycling), rerun the recovery script.
- The HomePod's IP and TXT record are stored locally in `runtime/state/local-config.json` (not in version control); update them per "First-time setup" after changing device or network, or use `--ip` to specify an address temporarily.

## Directory structure

```
.
├── soundglow_bridge.py              main program
├── reconnect.sh                     recovery script for session disconnects
├── nowplaying-cli/                  tool for reading media info (compiled locally)
└── runtime/state/
    ├── local-config.example.json    local config template (committed, placeholders)
    ├── local-config.json            actual local config (device data, not committed)
    └── cover-test.jpg               self-made test cover generated at runtime (not committed)
```

## Test mode

Verify the light-effect chain without capturing audio:

```bash
python3 soundglow_bridge.py --test
```

The program generates its own 100×100 self-made test cover (purple on the left, orange on the right, copyright-free), writes it to `runtime/state/cover-test.jpg`, and pushes it. If the top of the HomePod lights up purple or orange, the light-effect chain works. The cover is generated at runtime and is not distributed with the repository.

## Related: global disco light

A fully independent extension toy `disco_light.py` is also available: player-agnostic, it captures all system audio to the HomePod and loops dark red/green/blue covers to make the light dance. **For entertainment only, not recommended for everyday use**; use the main program for normal listening. It shares no code with this project; see [DISCO.en.md](DISCO.en.md).

## License

This project uses GPL-3.0. Third-party components follow their own licenses: `nowplaying-cli` see `nowplaying-cli/LICENSE`; `cliairplay`, `audiotee`, and DualPod follow the licenses in their respective repositories.

## Acknowledgments

- [nowplaying-cli](https://github.com/kirtan-shah/nowplaying-cli) — reading system media info
- [airplay-cli](https://github.com/music-assistant/airplay-cli) — AirPlay 2 sender
- [audiotee](https://github.com/makeusabrew/audiotee) — process audio tap
- [DualPod](https://github.com/NightLightTw/dualpod) — integration of the above tools and reference for the light-effect trigger
