"""Build DeyeWidget.exe (PyInstaller) and the installer DeyeWidget-Setup-<ver>.exe (Inno Setup).

Usage:  python build.py
Needs:  pip install -r requirements.txt pyinstaller   +   Inno Setup 6 (ISCC.exe)
Result: dist\\DeyeWidget-Setup-<ver>.exe
"""
import glob
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from deye_widget import __version__ as VERSION  # noqa: E402
BUILD = os.path.join(ROOT, "build")
DIST = os.path.join(ROOT, "dist")


def step(msg):
    print(f"\n=== {msg}", flush=True)


def make_icon():
    step("icon")
    from deye_widget.render import app_icon
    os.makedirs(BUILD, exist_ok=True)
    ico = os.path.join(BUILD, "icon.ico")
    app_icon(256).save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return ico


def version_file():
    """Windows version resource for DeyeWidget.exe (product name and version in file properties)."""
    nums = tuple(int(x) for x in VERSION.split(".")[:4])
    nums += (0,) * (4 - len(nums))
    strings = {
        "CompanyName": "Chornyi Artem",
        "FileDescription": "Deye Widget",
        "FileVersion": VERSION,
        "InternalName": "DeyeWidget",
        "LegalCopyright": "Copyright (c) 2026 Chornyi Artem. MIT License.",
        "OriginalFilename": "DeyeWidget.exe",
        "ProductName": "Deye Widget",
        "ProductVersion": VERSION,
    }
    entries = ",\n          ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
          {entries}])]),
    VarFileInfo([VarStruct('Translation', [0x0409, 1200])])
  ]
)
"""
    path = os.path.join(BUILD, "version_info.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def pyinstaller(ico):
    step("PyInstaller")
    shutil.rmtree(os.path.join(DIST, "DeyeWidget"), ignore_errors=True)
    subprocess.check_call([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
        "--name", "DeyeWidget", "--icon", ico, "--version-file", version_file(),
        "--hidden-import", "pystray._win32",
        "--exclude-module", "numpy",   # optional for Pillow, unused here (saves ~28 MB)
        "--distpath", DIST, "--workpath", os.path.join(BUILD, "pyinstaller"), "--specpath", BUILD,
        "--paths", ROOT,
        os.path.join(ROOT, "main.pyw"),
    ], cwd=ROOT)


def licenses():
    """Ship our licence and those of the bundled components next to the exe."""
    step("licenses")
    import importlib.metadata as md
    app = os.path.join(DIST, "DeyeWidget")
    out = os.path.join(app, "licenses")
    os.makedirs(out, exist_ok=True)
    shutil.copy(os.path.join(ROOT, "LICENSE"), os.path.join(app, "LICENSE.txt"))
    shutil.copy(os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), os.path.join(app, "THIRD_PARTY_NOTICES.md"))
    for dist in ("pystray", "pillow", "six"):
        d = md.distribution(dist)
        for f in d.files or []:
            name = os.path.basename(str(f))
            if any(x in name.upper() for x in ("LICENSE", "COPYING")):
                shutil.copy(d.locate_file(f), os.path.join(out, f"{dist}-{name}.txt"))
    shutil.copy(os.path.join(sys.base_prefix, "LICENSE.txt"), os.path.join(out, "python-LICENSE.txt"))
    tk_terms = glob.glob(os.path.join(sys.base_prefix, "tcl", "tk8*", "license.terms"))
    if tk_terms:
        shutil.copy(tk_terms[0], os.path.join(out, "tcl-tk-license.txt"))


def find_iscc():
    cands = glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup*\ISCC.exe")) + \
        glob.glob(r"C:\Program Files (x86)\Inno Setup*\ISCC.exe") + glob.glob(r"C:\Program Files\Inno Setup*\ISCC.exe")
    if not cands:
        sys.exit("ISCC.exe not found: install Inno Setup 6 (winget install JRSoftware.InnoSetup)")
    return cands[0]


def inno():
    step("Inno Setup")
    out = os.path.join(DIST, f"DeyeWidget-Setup-{VERSION}.exe")
    cmd = [find_iscc(), f"/DAppVersion={VERSION}", os.path.join(ROOT, "installer.iss")]
    for attempt in range(3):
        # antivirus scanners sometimes lock the freshly written setup file ("EndUpdateResource failed")
        if os.path.exists(out):
            os.remove(out)
        if subprocess.call(cmd, cwd=ROOT) == 0:
            return
        print(f"Inno Setup failed (attempt {attempt + 1}), retrying...", flush=True)
        time.sleep(3)
    sys.exit("Inno Setup failed")


if __name__ == "__main__":
    pyinstaller(make_icon())
    licenses()
    inno()
    out = os.path.join(DIST, f"DeyeWidget-Setup-{VERSION}.exe")
    step(f"done: {out} ({os.path.getsize(out) / 1e6:.1f} MB)")
