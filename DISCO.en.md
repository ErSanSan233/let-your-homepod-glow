# Disco Light (global)

中文 | [English](DISCO.md)

> **Note: this is an extension toy, for entertainment only. It is not recommended for everyday use.**
> For normal listening, use `soundglow_bridge.py` (which shows the real album cover). This tool keeps the light flashing solid colors and takes over all system audio, so it is not suitable as a regular playback method.

A tool **fully independent** of `soundglow_bridge.py`: whatever produces sound on the Mac (NetEase Cloud Music, QQ Music, Spotify, a browser, a game), the system audio is pushed to the HomePod and the Sound Glow light cycles through dark red, dark green and dark blue at a fixed beat.

It does not identify the player, read Now Playing, or read real artwork — only system audio and self-made solid-color covers.

## Requirements

- Same as the bridge: `runtime/state/local-config.json` configured and the DualPod reference runtime (`cliairplay` and `audiotee`) in place.
- Shares the local config but uses separate FIFO and log filenames, so the two tools do not interfere.
- A HomePod hosts only one AirPlay session at a time: this tool and `soundglow_bridge.py` cannot be in effect together. Run whichever you want.

## Usage

```bash
python3 disco_light.py                         # switch color every 1.5 seconds, mute the Mac, sound from the HomePod only
python3 disco_light.py --interval 0.5          # switch every 0.5 seconds
python3 disco_light.py --no-mute               # keep Mac audio (the HomePod also plays; the two may overlap)
python3 disco_light.py --ip X.X.X.X            # override the HomePod address
python3 disco_light.py --volume 35             # set the initial HomePod volume
python3 disco_light.py --latency 1200          # increase the buffer if stuttering is noticeable
```

Press `Ctrl+C` to quit and release the session.

## Options

| Option | Description |
|---|---|
| `--interval` | Switch interval in seconds, 0.1–60, default 1.5 (values below 1 allowed) |
| `--no-mute` | Keep Mac audio; by default the Mac is muted and sound goes only to the HomePod |
| `--ip` | Override the HomePod address from the local config |
| `--volume` | Initial HomePod volume 0–100, default 50 (0 mutes) |
| `--latency` | Receiver buffer depth 600–3000 ms, default 600 |

## How it works

- `audiotee` runs without `--include-processes`, capturing system audio from all processes.
- By default `--mute` is applied: captured Mac audio is silenced locally and plays only from the HomePod. With `--no-mute`, the Mac keeps playing while the HomePod also plays, which may overlap or echo.
- `cliairplay` establishes the AirPlay 2 stream; three self-made solid-color covers are sent individually as `ARTWORK=` in a loop, leaving the playback timeline untouched.
- The covers are embedded as base64, generated into an ignored directory at runtime, copyright-free and never committed.

## Difference from the bridge

| | `soundglow_bridge.py` | `disco_light.py` |
|---|---|---|
| Audio source | NetEase Cloud Music main process only | All system processes |
| Artwork | Real album cover | Dark red/green/blue, looping |
| Requires a player | Yes | No |
| Purpose | Normal listening | Light show |

The two are fully independent programs with no code reference to each other.
