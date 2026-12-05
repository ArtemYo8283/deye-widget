# Third-party notices

The Deye Widget source code is released under the MIT License (see `LICENSE`).

The Windows build (`DeyeWidget.exe` and its installer) bundles the components below. Their full licence texts are installed in the `licenses` folder next to the program.

| Component | Licence | Notes |
|---|---|---|
| [Python](https://www.python.org/) runtime and standard library | PSF License | `python-LICENSE.txt` |
| [Tcl/Tk](https://www.tcl.tk/) (via tkinter) | Tcl/Tk license (BSD-style) | `tcl-tk-license.txt` |
| [Pillow](https://python-pillow.org/) | MIT-CMU (HPND) | `pillow-LICENSE.txt` |
| [pystray](https://github.com/moses-palmer/pystray) | GNU LGPL v3 | `pystray-COPYING.LGPL.txt`, `pystray-COPYING.txt` (GPL v3, referenced by the LGPL) |
| [six](https://github.com/benjaminp/six) (pystray dependency) | MIT | `six-LICENSE.txt` |
| [PyInstaller](https://pyinstaller.org/) bootloader | GPL v2 with the bootloader exception | The exception allows distributing bundled programs under any licence |

The installer is built with [Inno Setup](https://jrsoftware.org/isinfo.php), whose licence permits distributing installers made with it.

**pystray (LGPL v3).** pystray is used unmodified. You can replace it with your own version: install it with `pip` and rebuild the program from this repository's source with `python build.py`, or run the program from source.

## Trademarks

"Deye" and "Solarman" are trademarks of their respective owners. These names are used only to describe compatibility. This project is not affiliated with, endorsed by or sponsored by either company.
