"""Checks GitHub for a release newer than the running build and installs it --
port of taplock-windows' updates.py, plus the Homebrew path from taplock-app.

Unauthenticated GitHub API calls are limited to 60 an hour per IP; the app
checks at launch and once a day, far below that. A dismissed version stays
hidden until a newer one is published.

How the update is installed depends on where this process runs from:

- Windows, packaged: the new exe is downloaded next to the running one, the
  running one is renamed out of the way (Windows refuses to delete or overwrite
  a running exe but allows renaming it), the download moves into place and a
  detached relauncher starts it once we have quit.
- macOS, packaged, running from the bundle Homebrew installed: `brew upgrade
  --cask` replaces the bundle on disk, then the app quits and reopens itself.
  brew would normally quit the app first (the cask's `uninstall quit:`), but it
  never quits an app it finds among its own parent processes. Only the bundle
  the Caskroom symlink points at qualifies: a copy running from anywhere else
  (a dev build, a hand-copied app) is not what brew replaces.
- Anything else, including a source checkout, gets the release page.

Everything runs on the Qt loop: QNetworkAccessManager for the API call and the
download, QProcess for brew. No threads.
"""

import ctypes
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QProcessEnvironment, QSettings, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

log = logging.getLogger(__name__)

REPO = "ugurcandede/Lumea"
DOWNLOAD_URL = f"https://github.com/{REPO}/releases/latest/download/Lumea-windows.exe"
CHECK_INTERVAL_MS = 24 * 3600 * 1000
_API = f"https://api.github.com/repos/{REPO}/releases/latest"
_TIMEOUT_MS = 10_000
_DOWNLOAD_TIMEOUT_MS = 120_000
# Tells the relaunched exe to wait for this process to release the
# single-instance socket instead of bowing out (see main.py).
AFTER_UPDATE_ARG = "--after-update"
_CASK = "lumea"
_BUNDLE_NAME = "Lumea.app"


@dataclass(frozen=True)
class Update:
    version: str
    url: str


def is_newer(candidate, current):
    """Numeric dot-separated comparison: 1.10.0 is newer than 1.9.3. Non-numeric
    parts ("dev.abc1234", "0.0.0-local") count as 0, so source runs and local
    builds see the banner -- handy for testing it."""

    def parts(text):
        return [int(p) if p.isdigit() else 0 for p in text.split(".")]

    a, b = parts(candidate), parts(current)
    width = max(len(a), len(b))
    return a + [0] * (width - len(a)) > b + [0] * (width - len(b))


def parse_release(data, current, dismissed=None):
    """The release in `data` if newer than `current` and not dismissed."""
    try:
        release = json.loads(data)
        tag, url = release["tag_name"], release["html_url"]
    except (ValueError, KeyError, TypeError):
        return None
    latest = tag[1:] if tag.startswith("v") else tag
    if not is_newer(latest, current) or latest == dismissed:
        return None
    return Update(latest, url)


def check_failure(status, remaining, reset):
    """Why a release check failed, in words for the Settings row.

    GitHub allows 60 unauthenticated API calls an hour per IP -- shared by every
    Lumea (and anything else) behind that IP -- and answers 403 or 429 with the
    reset time once they're used up."""
    if status in (403, 429) and remaining == "0" and reset.isdigit():
        when = datetime.fromtimestamp(int(reset)).strftime("%H:%M")
        return f"GitHub's hourly limit for this network is used up. Try again after {when}."
    return "Couldn't reach GitHub. Try again later."


def current_version():
    return QCoreApplication.applicationVersion() or "dev"


def dismissed_version():
    return QSettings().value("update_dismissed_version", None)


def dismiss(latest):
    QSettings().setValue("update_dismissed_version", latest)


def packaged():
    """True in a built app (Nuitka leaves __compiled__ in every module it
    compiled), False in a source run."""
    return "__compiled__" in globals()


def app_exe():
    """The program the user launched: Lumea.exe on Windows (the file an update
    replaces), Lumea.app/Contents/MacOS/Lumea on macOS. Not sys.executable: in
    Nuitka's onefile that is the interpreter unpacked into the cache folder."""
    return Path(sys.argv[0]).resolve()


def bundled(relative):
    """A data file shipped with the app (version.txt, assets/...).

    In the macOS bundle it lives in Contents/Resources: CI moves it there, because
    codesign seals a non-code file in Contents/MacOS through extended attributes,
    which unzip and `xattr -cr` (the Homebrew cask runs it) strip, breaking the
    app's seal. Everywhere else -- the Windows build, source runs -- it sits next
    to the modules."""
    here = Path(__file__).resolve().parent
    if here.name == "MacOS" and here.parent.name == "Contents":
        return here.parent / "Resources" / relative
    return here / relative


def install_kind():
    """"exe" (Windows self-swap), "brew" (macOS Homebrew) or None (release page)."""
    if not packaged():
        return None
    if sys.platform == "win32":
        return "exe"
    if sys.platform == "darwin" and brew_prefix() is not None:
        return "brew"
    return None


# ---- macOS / Homebrew ------------------------------------------------------

def _bundle():
    # Lumea.app/Contents/MacOS/Lumea -> Lumea.app
    return app_exe().parents[2]


def brew_prefix():
    """The Homebrew prefix managing this app, if this process runs from the
    bundle brew installed (the target of the Caskroom symlink)."""
    running = _bundle()
    for prefix in ("/opt/homebrew", "/usr/local"):
        caskroom = Path(prefix, "Caskroom", _CASK)
        if not os.access(f"{prefix}/bin/brew", os.X_OK) or not caskroom.is_dir():
            continue
        if any((d / _BUNDLE_NAME).resolve() == running for d in caskroom.iterdir()):
            return prefix
    return None


def installed_version():
    """The version of the bundle on disk, read fresh -- after an upgrade it
    differs from the one this process loaded at launch."""
    try:
        return (_bundle() / "Contents/Resources/version.txt").read_text().strip()   # see bundled()
    except OSError:
        return ""


def brew_log_path():
    return Path.home() / "Library/Logs" / f"{_CASK}-update.log"


def _relaunch_mac(bundle):
    # Reopen once this process has gone. By path, not bundle id: another copy
    # with the same id may be registered with LaunchServices.
    script = f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 0.2; done; open '{bundle}'"
    subprocess.Popen(["/bin/sh", "-c", script], start_new_session=True)


# ---- Windows / exe swap ----------------------------------------------------

def cleanup_previous(exe=None):
    """Remove the exe a previous update renamed out of the way."""
    exe = Path(exe or app_exe())
    try:
        exe.with_name(exe.name + ".old").unlink(missing_ok=True)
    except OSError:
        pass  # still locked or not ours to delete; try again next launch


def cleanup_old_unpacks():
    """Delete the unpack folders older versions left behind.

    Nuitka's onefile unpacks each version once into <cache>/ugurcandede/Lumea/<version>
    (build.yml: --onefile-tempdir-spec) and reuses it on every launch, so an update
    leaves the previous version's folder. Anything not in that exact layout is left
    alone; a folder still locked by a closing process goes on a later launch."""
    if "__compiled__" not in globals():
        return
    here = Path(__file__).resolve().parent
    root = here.parent
    if root.name != "Lumea" or root.parent.name != "ugurcandede":
        return
    for folder in root.iterdir():
        if folder.is_dir() and folder != here and re.fullmatch(r"\d+(\.\d+)+", folder.name):
            shutil.rmtree(folder, ignore_errors=True)


class _Guid(ctypes.Structure):
    _fields_ = [("data1", ctypes.c_ulong), ("data2", ctypes.c_ushort), ("data3", ctypes.c_ushort),
                ("data4", ctypes.c_ubyte * 8)]


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", _Guid), ("pid", ctypes.c_ulong)]


class _PropVariant(ctypes.Structure):
    # A PROPVARIANT holding a string (VT_LPWSTR); the rest of its union is padding.
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("text", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


def _guid(text):
    u = uuid.UUID(text)
    return _Guid(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))


_APP_MODEL = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"   # the System.AppUserModel.* properties


def pin_to_exe(window):
    """Make a taskbar / Start pin of the running window launch app_exe().

    The process Windows sees is Nuitka's unpacked copy, <cache>/ugurcandede/Lumea/
    <version>/Lumea.exe, which the next update deletes (cleanup_old_unpacks); left to
    itself the shell pins that, and the pin breaks on every update. These window
    properties tell it what to pin instead: the exe the user launched, which an update
    replaces in place."""
    exe = app_exe()
    values = {5: "ugurcandede.Lumea",          # ID: without it the relaunch ones are ignored
              2: f'"{exe}"',                  # RelaunchCommand
              3: f"{exe},0",                  # RelaunchIconResource
              4: "Lumea"}                     # RelaunchDisplayNameResource
    store = ctypes.c_void_p()
    if ctypes.windll.shell32.SHGetPropertyStoreForWindow(
            ctypes.c_void_p(int(window.winId())), ctypes.byref(_guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")),
            ctypes.byref(store)) != 0:
        log.warning("no property store for the window: pins will point at the unpacked exe")
        return
    vtbl = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents   # IPropertyStore
    set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PropertyKey),
                                   ctypes.POINTER(_PropVariant))(vtbl[6])
    for pid, text in values.items():
        set_value(store, _PropertyKey(_guid(_APP_MODEL), pid), _PropVariant(31, 0, 0, 0, text))
    ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[7])(store)      # Commit
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(store)     # Release


def swap_executable(exe, new):
    """Put `new` where `exe` is, keeping the running exe as `<exe>.old`.
    Rolls back and re-raises if the second step fails."""
    exe, new = Path(exe), Path(new)
    old = exe.with_name(exe.name + ".old")
    old.unlink(missing_ok=True)
    os.rename(exe, old)
    try:
        os.rename(new, exe)
    except OSError:
        os.rename(old, exe)
        raise


def _relaunch_windows(exe):
    # The new exe is already in place (renaming the running one is allowed), so
    # start it directly: no cmd, no console window, no fixed sleep.
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe), AFTER_UPDATE_ARG], creationflags=flags, close_fds=True,
                     env=clean_environment())


def clean_environment():
    """This process's environment minus PyInstaller's own bookkeeping.

    The onefile bootloader passes its unpack folder (_MEI...) to children through
    _PYI_* variables. The new exe sits at the same path as this one, so it would
    take itself for our child and run from *our* folder -- which is deleted when
    we exit, leaving it without its tray icon, TLS libraries and the rest.
    PYINSTALLER_RESET_ENVIRONMENT tells it to start from scratch instead. (Builds
    are Nuitka now, which ignores these; this still matters while the app doing
    the update is an older, PyInstaller-built one -- but that runs its own copy of
    this function, so it only helps from the release that shipped it onwards.)
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_")}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


class UpdateChecker(QObject):
    found = Signal(object)        # Update, or None when up to date
    check_failed = Signal(str)    # why, for the Settings row (the banner keeps what it showed)
    installed = Signal()          # the new build is in place and relaunching; quit now
    install_failed = Signal(str)  # "not_in_brew_yet" | "brew_error" | "download" | "exe_swap"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._nam = QNetworkAccessManager(self)

    def check(self, manual=False):
        """``manual`` (the Settings button) also re-offers a dismissed version."""
        request = QNetworkRequest(QUrl(_API))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setTransferTimeout(_TIMEOUT_MS)
        reply = self._nam.get(request)

        def done():
            reply.deleteLater()
            if reply.error() != QNetworkReply.NetworkError.NoError:
                log.debug("update check failed: %s", reply.errorString())
                self.check_failed.emit(check_failure(
                    reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute),
                    bytes(reply.rawHeader("X-RateLimit-Remaining")).decode(),
                    bytes(reply.rawHeader("X-RateLimit-Reset")).decode()))
                return  # keep whatever was shown; the daily check tries again
            dismissed = None if manual else dismissed_version()
            self.found.emit(parse_release(bytes(reply.readAll()), current_version(), dismissed))

        reply.finished.connect(done)

    def install(self):
        kind = install_kind()
        if kind == "exe":
            self._install_exe()
        elif kind == "brew":
            self._install_brew(brew_prefix())

    def _install_exe(self):
        exe = app_exe()
        new = exe.with_name(exe.name + ".new")
        request = QNetworkRequest(QUrl(DOWNLOAD_URL))
        request.setTransferTimeout(_DOWNLOAD_TIMEOUT_MS)
        reply = self._nam.get(request)

        def done():
            reply.deleteLater()
            data = bytes(reply.readAll())
            # A redirect to an error page must never replace the app.
            if reply.error() != QNetworkReply.NetworkError.NoError or not data.startswith(b"MZ"):
                self.install_failed.emit("download")
                return
            try:
                new.write_bytes(data)
                swap_executable(exe, new)
                _relaunch_windows(exe)
            except OSError:
                new.unlink(missing_ok=True)
                self.install_failed.emit("exe_swap")
                return
            self.installed.emit()

        reply.finished.connect(done)

    def _install_brew(self, prefix):
        log_path = brew_log_path()
        script = (
            f'echo "--- $(date)" >> "{log_path}"\n'
            # brew's auto-update runs at most once a day, so the tap can still
            # hold the previous cask; refresh it first. Offline, try anyway.
            f'"{prefix}/bin/brew" update --quiet >> "{log_path}" 2>&1\n'
            f'"{prefix}/bin/brew" upgrade --cask {_CASK} >> "{log_path}" 2>&1\n'
        )
        env = QProcessEnvironment.systemEnvironment()
        # Launched from Finder the app has no shell PATH; brew needs git and curl.
        env.insert("PATH", f"{prefix}/bin:/usr/bin:/bin:/usr/sbin:/sbin")
        env.insert("HOMEBREW_NO_ENV_HINTS", "1")
        process = QProcess(self)
        process.setProcessEnvironment(env)
        current = current_version()

        def finished(code, _status):
            process.deleteLater()
            if code == 0 and is_newer(installed_version(), current):
                _relaunch_mac(_bundle())
                self.installed.emit()
                return
            # Success with an unchanged bundle means brew had no newer version
            # yet -- the tap is bumped a few minutes after the GitHub release.
            self.install_failed.emit("not_in_brew_yet" if code == 0 else "brew_error")

        process.finished.connect(finished)
        process.start("/bin/sh", ["-c", script])
