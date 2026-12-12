# Build Panelink on Windows

Install Python 3.12 x64. Use a virtual environment from the repository root.

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe main.py

Build the application with PyInstaller 6.22.3 and the installer with Inno Setup 6.

    .\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
    .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --name Panelink --icon panelink/assets/Panelink.ico --add-data "panelink/assets:panelink/assets" --collect-all pillow_heif --collect-all pypdfium2_raw --collect-all pypdfium2 --collect-binaries pikepdf --distpath .build/dist --workpath .build/build --specpath .build main.py
    & "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" Panelink.iss

The included installers are Windows x64. Site scripts are maintained independently under userscripts/.

## Third-party assets

- [Comic Neue](https://github.com/google/fonts/tree/main/ofl/comicneue) is bundled under the accompanying SIL Open Font License in panelink/assets/ComicNeue-OFL.txt.
- [7-Zip 24.08](https://github.com/ip7z/7zip/releases/tag/24.08) is bundled for 7z writing. Its notices are in panelink/assets/7zip/License.txt and its source is available from that release.
- Python dependencies are pinned in requirements.txt. The public installer includes available dependency notices.
