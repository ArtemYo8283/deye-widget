"""Updates from GitHub Releases.

check()            -> latest release info, or None when there is no newer version
download(info)     -> path of the verified installer in %TEMP% (size + SHA-256 from the API)
launch(path, ...)  -> starts the installer silently; it asks for elevation (UAC), closes the
                      running widget, installs over it and starts the new version (/RELAUNCH=1).

Set DEYE_WIDGET_UPDATE_API to another URL (http(s) or file://) to test against a fake release.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request

from . import __version__

REPO = "ArtemYo8283/deye-widget"
API = os.environ.get("DEYE_WIDGET_UPDATE_API") or f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
ASSET_RE = re.compile(r"^DeyeWidget-Setup-.*\.exe$", re.I)
USER_AGENT = f"DeyeWidget/{__version__}"


class UpdateError(Exception):
    pass


def parse_version(s):
    """'v1.10.2' -> (1, 10, 2); anything unparsable -> ()."""
    m = re.match(r"^\s*v?(\d+(?:\.\d+)*)", s or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(remote, local=__version__):
    r, cur = parse_version(remote), parse_version(local)
    width = max(len(r), len(cur))
    return bool(r) and r + (0,) * (width - len(r)) > cur + (0,) * (width - len(cur))


def _get(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)


def latest(timeout=15):
    """Info about the latest published (non-draft, non-prerelease) release."""
    try:
        with _get(API, timeout) as r:
            data = json.load(r)
    except (OSError, ValueError) as e:
        raise UpdateError(str(e)) from e
    tag = data.get("tag_name") or ""
    asset = next((a for a in data.get("assets") or [] if ASSET_RE.match(a.get("name", ""))), None)
    digest = (asset or {}).get("digest") or ""
    return {
        "version": ".".join(map(str, parse_version(tag))) or tag,
        "tag": tag,
        "url": data.get("html_url") or RELEASES_URL,
        "notes": data.get("body") or "",
        "asset": None if asset is None else {
            "name": asset["name"], "url": asset["browser_download_url"], "size": int(asset.get("size") or 0),
            "sha256": digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else None,
        },
    }


def check(timeout=15):
    """Latest release info if it is newer than the running version, else None."""
    info = latest(timeout)
    return info if is_newer(info["tag"]) else None


def download(info, progress=None, cancel=None, timeout=30):
    """Download the installer to %TEMP% and verify it. Returns the file path."""
    asset = info.get("asset")
    if not asset:
        raise UpdateError("release has no installer")
    path = os.path.join(tempfile.gettempdir(), asset["name"])
    part = path + ".part"
    h = hashlib.sha256()
    done = 0
    try:
        with _get(asset["url"], timeout) as r, open(part, "wb") as f:
            total = asset["size"] or int(r.headers.get("Content-Length") or 0)
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateError("cancelled")
                chunk = r.read(64 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(done / total, 1.0))
    except OSError as e:
        _remove(part)
        raise UpdateError(str(e)) from e
    except UpdateError:
        _remove(part)
        raise
    if asset["size"] and done != asset["size"]:
        _remove(part)
        raise UpdateError(f"size mismatch: {done} != {asset['size']}")
    if asset["sha256"] and h.hexdigest() != asset["sha256"]:
        _remove(part)
        raise UpdateError("checksum mismatch")
    _remove(path)
    os.replace(part, path)
    return path


def launch(path, autostart):
    """Start the installer silently. Returns the Popen handle, or None if it could not start.

    The Inno Setup installer is "asInvoker" and asks for elevation itself, which lets it start
    the new version afterwards as the normal (non-elevated) user. Once elevated it closes the
    running widget; if the UAC prompt is declined it exits with a non-zero code and the widget
    keeps running.
    """
    # keep the user's choices: autostart as it is now, desktop icon as chosen at install time
    tasks = "autostart" if autostart else "!autostart"
    args = [path, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1", f"/MERGETASKS={tasks}"]
    try:
        return subprocess.Popen(args, cwd=os.path.dirname(path), close_fds=True)
    except OSError:
        return None


def cleanup():
    """Delete installers left in %TEMP% by earlier updates (versions not newer than this one)."""
    tmp = tempfile.gettempdir()
    try:
        names = os.listdir(tmp)
    except OSError:
        return
    for name in names:
        m = re.match(r"^DeyeWidget-Setup-(.+?)\.exe(\.part)?$", name, re.I)
        if m and (m.group(2) or not is_newer(m.group(1))):
            _remove(os.path.join(tmp, name))


def _remove(p):
    try:
        os.remove(p)
    except OSError:
        pass
