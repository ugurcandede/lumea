<div align="center">

<img src="assets/icon.png" alt="Lumea" width="128" />

# Lumea

**Desktop control for ELK-BLEDOM / MELK Bluetooth LED strips — drive multiple strips at once with a live color picker,
presets, effects and a system tray. Plugins add your PC's RGB, music mode and a phone remote.**

![Version](https://img.shields.io/github/v/release/ugurcandede/Lumea?style=flat-square&label=version&color=blue)
![Windows](https://img.shields.io/badge/Windows-0078D6?style=flat-square&logo=windows&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-000000?style=flat-square&logo=apple&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue?style=flat-square)

</div>

## Requirements

- Windows, or macOS on Apple Silicon
- Bluetooth turned on
- A strip advertising as `ELK-BLE`, `MELK`, or `ELK-BULB`
- *(optional, PC RGB)* an MSI board with a Mystic Light USB controller, a SteelSeries Apex 3 keyboard and/or a Rival 650
  mouse — driven by the MSI / SteelSeries plugins via `hidapi` (Windows only)

## Install

### macOS (Apple Silicon)

```bash
brew tap ugurcandede/tap
brew install --cask lumea
```

The cask clears Gatekeeper for you. To update later: `brew upgrade --cask lumea`.

### Windows

Download [`Lumea-windows.exe`](https://github.com/ugurcandede/lumea/releases/latest) and run it. On the SmartScreen prompt, choose **More info → Run anyway**.

### Run from source

Python 3.11 or later:

```bash
pip install -r requirements.txt
python main.py
```

> If `pip install` can't find a PySide6 wheel for the newest Python, use a 3.11–3.13 interpreter.

> **macOS, running from source:** Bluetooth access requires an `NSBluetoothAlwaysUsageDescription` entry in the
> *interpreter's* app bundle (the packaged app ships with it). Without it macOS terminates the process on the first
> scan, so Lumea refuses to scan and shows the one-time fix in its status line, e.g. for python.org's 3.13:
>
> ```bash
> plutil -insert NSBluetoothAlwaysUsageDescription -string "Lumea controls Bluetooth LED strips." \
>   /Library/Frameworks/Python.framework/Versions/3.13/Resources/Python.app/Contents/Info.plist
> ```

## Usage

1. **Scan** — lists nearby strips.
2. **Tick** the strips you want, then press **Connect**. Double-click a row to set an **alias**; the bin icon (or
   right-click › **Forget this strip**) forgets a saved strip.
3. Pick the target with the **Editing** chips — **All** ticked strips, or any you pick — then use the **color picker**
   (or type a hex colour), **brightness** and **power**; commands go to every connected target at once.
4. **Presets** — the 12 dots: left-click applies, right-click saves the current color.
5. **Disconnect** (the same button, once everything ticked is linked) drops every connection.
6. **Settings** (the icon in the title bar, or the tray menu): theme (auto / light / dark), tray icon colour, usage stats,
   updates, about, and **Manage plugins**.

Closing the window keeps the app in the **system tray**. Checked devices, aliases, presets and the last color are saved
and restored on launch, and dropped links auto-reconnect. After a minute without changes Lumea releases the Bluetooth
links, so idle strips don't compete with your headphones; the next command reconnects them (effects and music keep
them up).

## Features

- Control **multiple strips at once**
- Per-device **aliases**
- **Live color** picker with 12 savable **presets**
- **System tray** — runs in the background; quick colours, power and settings from the menu, icon can reflect the current color
- **Light / dark theme**, following the system or fixed
- Settings persistence and auto-reconnect
- **Updates itself** — the exe swaps in place on Windows, Homebrew on macOS
- **MSI motherboard RGB** *(Windows, plugin)* — a Mystic Light controller as a device in the list, driverless
- **SteelSeries RGB** *(Windows, plugin)* — an Apex 3 keyboard and/or Rival 650 mouse as devices in the list, driverless
- **Effects** — Rainbow, Breathe and Cycle on every device, with a speed control
- **Music mode** *(plugin)* — the lights follow whatever your PC is playing, on Windows and macOS 13+
- **System monitor** *(Windows, plugin)* — the lights follow GPU temperature or CPU usage (average or busiest core), green → yellow → red by default
- **Plugins** — optional add-ons, installed from Settings › Manage plugins, such as **Remote control** from your phone

## MSI motherboard RGB (plugin · Windows)

If your PC is an MSI board with a **Mystic Light** USB controller, Lumea can control its RGB too — no MSI Center, no kernel driver. Install **MSI Mystic Light** from Settings › Manage plugins: the controller appears in the device list as **MSI Mystic Light** (always "Connected"). Tick it to make it part of **All**, or click its row to edit it on its own — colour, brightness, power and effects, like a strip.

- **Driverless** — pure USB HID via [`hidapi`](https://pypi.org/project/hidapi/) (Windows only).
- **Static color only.** Lumea never sends firmware effect/mode bytes — those are undocumented and have bricked some boards. Writes are volatile, so a reboot restores your BIOS lighting. Lumea's own effects stream static colours, so they work on it too.
- **Case fans:** if they run off a case controller (e.g. MSI Gungnir), set that controller to **motherboard control** (JARGB) mode so they follow Lumea.
- Verified on an **MSI MPG Z790 CARBON WIFI**. Same-variant Mystic Light USB boards should work; anything else is detected and left untouched.

## SteelSeries RGB (plugin · Windows)

If a SteelSeries **Apex 3** keyboard or **Rival 650** mouse is plugged in, Lumea can drive its lighting too — no SteelSeries GG, no driver. Install **SteelSeries** from Settings › Manage plugins: each appears as its own device row (**SteelSeries Apex 3** / **SteelSeries Rival 650**, always "Connected"). Tick it to make it part of **All**, or click its row to edit it on its own.

- **Driverless** — pure USB HID via [`hidapi`](https://pypi.org/project/hidapi/), like the MSI plugin.
- **Static color only**, following the picker and Lumea's effects. No brick risk (plain HID output reports; nothing is written to onboard flash).
- Verified on an **Apex 3** and a **Rival 650**. Other SteelSeries models are ignored.

## System monitor (plugin · Windows)

Install **System monitor** from Settings › Manage plugins, then pick **GPU temp** or **CPU usage** in its row under Effect: the lights the picker drives turn from a cool to a hot colour as the PC works harder. Everything comes from Windows itself — no monitoring app, no driver, no admin rights.

- **GPU temp** — what Task Manager shows, from the graphics driver (any vendor whose driver reports it).
- **CPU usage** — **Average** of all cores (Task Manager's number) or the **Busiest core** (shows a game held back by one thread).
- Everything sits in a popover behind one line in the editor: **Refresh** (0.5–5 s) sets how often it reads (for CPU usage also how long it averages); **Range**: drag the two handles; **Blend**: **Smooth** slides from cool to hot across the range, **Zones** is cool below it, middle inside, hot above; **Colors**: cool, middle and hot, from your presets.
- No CPU **temperature**: Windows has no way to read it without a kernel driver or a monitoring app.
- Like Music, it takes over the lights while on: picking an effect or Music turns it off, and the other way round.

## Effects

The **Effect** chips under Brightness animate every device the picker drives: **Rainbow** turns through the
colour wheel, starting from your colour, **Breathe** fades the picked colour in and out, **Cycle** glides through your
presets. **Speed** sets the pace. Only one effect or music mode runs at a time; Bluetooth strips get about 12 frames a
second.

## Music mode (plugin)

Install **Music mode** from Settings › Manage plugins: a **Music** row appears under Effect and makes the lights
follow the system audio — on Windows a WASAPI loopback via
[`PyAudioWPatch`](https://pypi.org/project/PyAudioWPatch/), on macOS 13+ ScreenCaptureKit's audio capture; no
microphone, no virtual audio driver. Commands go to the same targets as the picker.

- **macOS asks for Screen & System Audio Recording** the first time a mode starts; allow Lumea, then relaunch it.
  That is the only way macOS lets an app hear the system audio — there is no audio-only permission, and the
  microphone isn't part of it. Lumea reads the audio alone; the screen isn't looked at, recorded or sent anywhere.
  Running from source, the permission goes to whatever runs Python (your terminal or IDE).

- **Pulse** — the picked color, brightness following the music.
- **Spectrum** — bass drives red, mids green, treble blue.
- **Beat** — steps through your presets on every beat.
- **Flow** — the hue keeps turning, faster the louder the music.
- **Meter** — like a VU meter: the color says how loud, from your quiet color through the middle one to the peak
  one (green, yellow, red by default; pick them under **Colors**).
- **It adapts to the track.** The light follows how loud the music is now compared with its last few seconds, so a
  quiet track lights up like a loud one. **Brightness** alone sets how bright the peaks get. Silence and steady noise
  (hiss, room tone) stay dark; a held chord or a vocal lights like the rest.
- **Low / High limit** — the two handles on the level bar: the part of the music the light responds to. Quieter
  than the low limit stays dark, louder than the high limit is full. Drag the low one right to keep only the strong
  beats; drag the high one left for more light. Both act at once. (Flow's dim drift fades as the low limit rises.)
- **Gain** — **−** / **+** turn the music down or up before the limits, by up to 20% in steps of 5%, the same factor
  either way (+20%: ×1.2, −20%: ÷1.2): more gain lets more of it past the limits, less lets less (with tight
  limits, −20% can keep the light dark). Hold a button to keep stepping.
- **Spread** — widens the music's ups and downs before the limits, so its loud moments reach the high limit
  (full) and its quiet ones the low limit (dark) more often; 0 is the music as heard. In Spectrum it pulls Low, Mid
  and High apart instead, so the color follows whichever band leads. Gain and the limits never change Spectrum's
  colors, only how bright they are.
- The light rises at once with a beat and falls back quickly, so it is dark again between beats.
- **Low / Mid / High** — the sliders under each part of the spectrum: how much each band drives the light, relative
  to the strongest; Spectrum's red, green and blue follow them.
- **Auto** — listens for about 8 seconds and sets Spread and Low / Mid / High for what's playing in the current
  mode (the band carrying the rhythm leads); Gain and the limits stay as you set them.
- **The live view**, in two parts. **Listens to**: the spectrum shows where the sound is, low to high. **Reacts**: the
  level bar marks how loud it is now against the last few seconds, after Gain and Spread, between the two limit
  handles: left of the low one the light is dark, right of the high one full; the bar fills up to the mark, bright
  between the limits for what the light gets. In Meter a VU meter in its colors
  sits under it; the dot at its end shows the color being sent.
- **Off**: click the lit mode chip again.
- **Bluetooth strips may lag behind the music.** BLE only carries so many color updates a second, and fewer the more
  strips are connected; frames it can't keep up with are dropped. The USB devices (MSI, SteelSeries) follow closely.
- Listens to the default output device at the moment Music starts; after switching speakers or headphones, turn Music
  off and pick the mode again.

## Plugins

Settings › **Manage plugins** lists optional add-ons; install one and switch it on. Updates are installed from the same
page, without a new Lumea release (see [plugins/README.md](plugins/README.md) for how they work and how to
write one). **Random color** is the small example to start from.

**Remote control** drives Lumea from a phone, tablet or another computer's browser on the same network: colour,
brightness, presets, effects, every plugin that offers controls (Music, System monitor), the strips and devices, and
the app's settings. Switch it on, then scan the
QR shown under it (or open the address and enter the 6-digit PIN; each PIN pairs one browser, then a new one is shown;
five wrong PINs lock the sender out for a minute).
Windows asks once to let Lumea through the firewall: allow it on private networks. If several PCs run it, the page
lists them and switches between them; each pairs on its own. Under **Options** the paired browsers are listed (each
can be forgotten), **Reset pairings** forgets them all, and the port can be changed if something else uses it.

## Privacy

Once a day Lumea sends an anonymous ping to Google Analytics: a random install id, the app name and version (plus the
timestamp and session fields GA needs to count a ping). Days
missed offline are sent late, at most two. Nothing else — **no device names, no addresses, no colors.** Turn it off
any time by unchecking **Send anonymous usage stats** in settings.

## Layout

```
main.py            entry point: QApplication + qasync event loop
ui.py              LedController: device list, editor, presets, effects, settings, system tray
ble.py             scan(); ElkBledom (one strip); DeviceManager (many strips, fan-out)
protocol.py        the strip's byte frames + scale_rgb (client-side brightness)
effects.py         Rainbow / Breathe / Cycle colour maths
colorpicker.py     embedded SV-square + hue-bar color picker
icon.py            app icon + dynamic tray icon
theme.py           light / dark palettes and the stylesheet
updates.py         self-update: exe swap on Windows, Homebrew on macOS
analytics.py       one anonymous daily ping (opt-out in Settings)
plugin_api.py      LumeaAPI, the one surface plugins use
plugin_host.py     downloads, loads and runs plugins
plugin_runtime.py  libraries bundled for plugins (hidapi, numpy, …)
plugins/           the plugins: msi, steelseries, music, remote-control, random_color (see plugins/README.md)
tools/plugins.py   maintains and checks plugins/version.json
docs/              the guide and FAQ, which the website (ugurcandede.github.io/apps/lumea) reads at its build
```

---

<p align="center">
   <a href="https://github.com/ugurcandede">
    <img src="https://img.shields.io/badge/Built%20with%20%E2%9D%A4%20by-@ugurcandede-181717?logo=github&logoColor=white" alt="Built with love by @ugurcandede">
  </a>
</p>

<p align="center">
  <sub>Not affiliated with the makers of ELK-BLEDOM / MELK devices, or with MSI / Mystic Light or SteelSeries.</sub>
</p>
