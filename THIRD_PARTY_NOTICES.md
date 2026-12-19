# Third-party notices

Lonesome itself is under the [MIT License](LICENSE). It uses, and the packaged `Lonesome.exe` contains, the following software.

| Component | License | Source |
| --- | --- | --- |
| Qt 6 and PySide6 | LGPL-3.0 | <https://code.qt.io/cgit/pyside/pyside-setup.git/>, <https://code.qt.io/cgit/qt/> |
| Python | PSF-2.0 | <https://github.com/python/cpython> |
| PyWinRT (`winrt-*`) | MIT | <https://github.com/pywinrt/pywinrt> |
| pycaw | MIT | <https://github.com/AndreMiras/pycaw> |
| comtypes | MIT | <https://github.com/enthought/comtypes> |
| psutil | BSD-3-Clause | <https://github.com/giampaolo/psutil> |
| PyInstaller bootloader | GPL-2.0 with an exception for bundled apps | <https://github.com/pyinstaller/pyinstaller> |
| Space Grotesk | OFL-1.1 | <https://github.com/floriankarsten/space-grotesk>, [license text](src/lonesome/assets/fonts/OFL.txt) |

## Using your own build of Qt

Qt and PySide6 are used unmodified, as separate libraries. To run Lonesome with a different or modified version, install that version of `PySide6-Essentials` into a virtual environment and run the app from source, or build your own executable with `packaging/lonesome.spec`.
