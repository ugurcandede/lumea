# Lumea plugins

Optional add-ons that users install from **Settings › Manage plugins** (a page with **Installed** and
**Available** lists). They are **not part of the Lumea build**: a
plugin is published by merging it to `master`, and every Lumea already installed can download it — no app
release, no update.

## How it works

```
repo (master)                                  user's PC
plugins/version.json  ──(Plugins page opens)─▶ list: name, version, Install / Update / Remove
plugins/<id>/…        ──(Install/Update)───▶   %APPDATA%\ugurcandede\Lumea\plugins\<id>\
                                               (macOS: ~/Library/Application Support/ugurcandede/Lumea/plugins/<id>/)
```

1. Opening the Plugins page fetches `plugins/version.json` from
   `https://raw.githubusercontent.com/ugurcandede/Lumea/refs/heads/master/plugins/version.json`
   (`plugin_host.INDEX_URL`).
2. **Install / Update** downloads every file listed for the plugin, checks each against its sha256, writes
   them to a staging folder and swaps it in. A failed download leaves the old copy untouched.
3. The plugin is loaded with `importlib` — no restart. A running plugin is stopped and restarted on update.
4. The on/off switch is remembered; enabled plugins start with the app (from disk, no network).

**Source runs** (`python main.py`) skip the download: plugins load straight from this folder, so you can try
one before publishing it. Install / Update / Remove are hidden then.

## The rule that's easy to forget

A plugin is plain Python, run by the Python **inside** `Lumea.exe` / `Lumea.app`. That Python has no pip, and
the build (Nuitka) put into it only the modules Lumea's own code imports — **standard library included**.

So a plugin can import only modules that are either

- imported by Lumea's own code (`PySide6.QtCore`, `json`, `asyncio`, `plugin_api`, …), or
- listed in [`plugin_runtime.py`](../plugin_runtime.py) — a never-called function whose imports exist just so
  the build bundles them.

Anything else fails with `ModuleNotFoundError` on users' machines, even though it works in a source run.

A library that exists on one platform only (`pyaudiowpatch` on Windows, `ScreenCaptureKit` on macOS) is imported
under `if sys.platform == ...` — in `plugin_runtime.py` and in the plugin alike. `check` still verifies it is
bundled, but leaves it out of `requires`, which every platform checks before installing.
Adding a module to `plugin_runtime.py` changes the app, so it takes **a Lumea release** before any plugin can
rely on it — do that first, plugin second.

You don't have to track this by hand: `python tools/plugins.py check` (CI runs it on every change) fails if a
plugin imports something that isn't bundled, and `index` records what each plugin needs from
`plugin_runtime.py` as `"requires"`. A Lumea build that lacks a required module shows **"Needs a newer Lumea"**
instead of installing the plugin.

## Writing a plugin

```
plugins/
  version.json
  my_plugin/
    __init__.py      defines class Plugin
    …                any other files (more modules, html, images)
```

```python
# plugins/my_plugin/__init__.py
class Plugin:
    def __init__(self, api):          # start; api is plugin_api.LumeaAPI
        self.api = api
        api.changed.connect(self.on_change)

    def on_change(self):
        print(self.api.state()["color"])

    def stop(self):                   # undo everything __init__ did: timers, sockets, signal connections
        self.api.changed.disconnect(self.on_change)

    def settings_widget(self):        # optional: a QWidget shown under the plugin's row on the Plugins page.
        ...                           # Called again on every refresh of the list: return a new widget each time.
                                      # It gets the page's width (~370 px) and is squeezed if it wants more;
                                      # don't force a width with setMinimumWidth, Qt would honour that and
                                      # clip the panel.

    def editor_widget(self):          # optional: a QWidget shown in the editor, under Effect. Asked once per
        ...                           # start and removed when the plugin stops (the Music plugin's row).
```

- Talk to the app **only** through `api` (`plugin_api.py`): `state()`, the `changed` / `frame` signals and the
  command methods. Don't import `ui`.
- To drive the lights like an effect: `api.begin_live(label)`, then `api.live_frame((r, g, b))` per tick,
  `api.end_live()` to stop. `state()["live"]` names the driver; when it no longer names yours, the app ended the
  session (an effect started, the power went off) and you stop producing frames.
- To put a device in the list, as the MSI and SteelSeries plugins do with their USB controllers:
  `api.add_device(device)` in `__init__`, `api.remove_device(device.id)` in `stop()`. `device` has `id` (stable:
  it keys the saved selection and colour), `name`, `subtitle` and `set_color(r, g, b)`, called synchronously with
  the brightness already applied. The app does the rest: the row and its checkbox, the **Editing** chip, power
  (black), effects, and spacing its pushes to a slow device by how long the last one took.
- To let other plugins — the remote control — see and drive yours: `api.register(name, state_fn, {command: fn})`.
  It shows as `state()["plugins"][name]` and runs through `api.call(name, command, args)`; the command checks
  its arguments, they come from a phone. Call `api.notify()` whenever that state moves. To appear on the remote,
  describe your controls under `"ui"` in that state (next section).

## Remote control

The remote's page draws a section for every registered plugin whose state has a `"ui"` key, from that
description alone: a new plugin shows up on phones without a change to the Remote control plugin. Return it from
`state_fn`, so it always matches the plugin's state; leave out what doesn't apply right now (the settings of a
mode that isn't running).

```python
"ui": {
    "label": "Music",            # the section's title; sections are sorted by it
    "live": True,                # this plugin drives the lights now (an "On" mark on the section)
    "uses_color": False,         # while live, does the light follow the picked colour? (no: the wheel dims)
    "controls": [...],           # always shown
    "settings": [...],           # optional: under a Settings fold
}
```

Every control is a dict with `type`, an optional `label` (a `choice` without one fills the line), an optional
`hint`, and — except `text` — a `command` it runs as `<name>.<command>` with `args` (optional, prepended) and
then the value. `disabled: True` greys it out.

| `type` | Fields | Runs |
|---|---|---|
| `choice` | `options` `[[value, text], ...]`, `value` | `command(*args, value)` |
| `range` | `min`, `max`, `step` (1), `value`, `unit` (`"%"`, `" °C"`) | `command(*args, value)`, at most every 80 ms while dragged |
| `interval` | one bar with two handles: `min`, `max`, `value` `[low, high]`, `gap` (0: how close they may get), `unit`, `mark` (optional: a reading shown on the bar) | `command(*args, "low", value)` or `command(*args, "high", value)`; the plugin moves the other one along if it has to |
| `stepper` | `min`, `max`, `step`, `value`, `unit`, `signed` (shows +) | `command(*args, value ± step)` |
| `colors` | `names` `["Quiet", ...]`, `values` `["#rrggbb", ...]` | `command(*args, index, "#rrggbb")` |
| `toggle` | `value` (bool) | `command(*args, checked)` |
| `button` | `label` is its text | `command(*args)` |
| `text` | `value` (a string) | — (a read-only line, e.g. a reading) |

A type the page doesn't know is skipped, so a newer plugin still works on an older remote, minus that control.
Music and System monitor are worked examples (`Plugin._ui`).
- Everything runs on the app's single event loop: no threads, no blocking calls. Use Qt (`QTimer`,
  `QNetworkAccessManager`, `QTcpServer`, …) or `async` code.
- Import your own modules relatively (`from . import page`); read your own files relative to `__file__`.
- If `__init__` raises, the plugin is switched off and the error is shown on the Plugins page.

## Publishing

1. Add or edit the entry in `version.json` — the four fields you own:

   ```json
   "my_plugin": {
     "name": "My plugin",
     "description": "One line shown on the Plugins page",
     "version": "1.0.0",
     "api": "3.0"
   }
   ```

   - `version`: bump it on every change, or installed copies won't be offered the update.
   - `api`: the `plugin_api.API_VERSION` you wrote against, as `"major.minor"`. A Lumea runs the plugin if the
     major matches and its minor is at least this. (`API_VERSION`: additions bump the minor; anything that
     could break an existing plugin bumps the major.)
   - `about` (optional): a longer plain-text paragraph (no markdown, ~250–500 characters). The app ignores it; the
     website shows it on the plugin's tile, so it stays in step with the plugin.

2. `python tools/plugins.py index` — fills in `files` (sha256 of every file) and `requires`.
3. `python tools/plugins.py check` — must print `ok`.
4. Merge to `master`. Changes under `plugins/` don't trigger an app build; the plugin is live as soon as GitHub's
   cache (a few minutes) catches up.

## Troubleshooting

| The Plugins page says | Meaning |
|---|---|
| Needs a newer Lumea | The plugin's `api` is newer than this build, or it requires a module this build doesn't bundle. Update Lumea. |
| Needs a plugin update | The installed copy was written for an older API major than this Lumea has. Press Update. |
| Install failed: … doesn't match the plugin list | GitHub's cache served a file older than `version.json`. Wait a few minutes and retry. |
| Couldn't start: … | `Plugin.__init__` raised; the log has the traceback. |
| Couldn't load the plugin list. | No network, or GitHub unreachable. Installed plugins still work. |

Trust: plugins are code downloaded from this repo's `master` and run with the user's rights — the same trust
the self-updater already places in this repo's releases. Anyone who can push to `master` can ship code to
every user, so protect the branch.
