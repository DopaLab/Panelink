import shutil
import struct
import subprocess
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile

from PIL import Image
from PySide6.QtGui import QImage
from .render import render_page
from .store import atomic
from .widgets import ASSETS


def rar_block(stream, kind, flags, payload):
    header = struct.pack("<BHH", kind, flags, len(payload) + 7) + payload
    stream.write(struct.pack("<H", zlib.crc32(header) & 0xffff) + header)


def write_rar(output, files):
    # RAR 4 stored members. The page encoders already compress the image data.
    with output.open("wb") as stream:
        stream.write(bytes.fromhex("526172211a0700"))
        rar_block(stream, 0x73, 0, bytes(6))
        for file in files:
            size = file.stat().st_size
            crc = 0
            with file.open("rb") as source:
                for chunk in iter(lambda: source.read(1024*1024), b""):
                    crc = zlib.crc32(chunk, crc)
                source.seek(0)
                name = file.name.encode("ascii")
                info = struct.pack("<IIBIIBBHI", size, size, 2, crc, 0x58210000, 20, 0x30, len(name), 32)
                rar_block(stream, 0x74, 0x8000, info + name)
                shutil.copyfileobj(source, stream)
        rar_block(stream, 0x7b, 0, b"")


FORMATS = {"JPEG":"jpg", "PNG":"png", "WebP":"webp", "AVIF":"avif", "HEIC":"heic"}
ARCHIVES = ("CBZ","ZIP","CBR","RAR","7Z")


def export_archive(library, project, destination, container, fmt, translated=True):
    if container not in ARCHIVES or fmt not in FORMATS:
        raise ValueError("Unknown export format.")
    if fmt == "HEIC":
        import pillow_heif
        pillow_heif.register_heif_opener()
    with TemporaryDirectory(prefix="panelink-export-") as tmp:
        folder = Path(tmp)
        files = []
        for page in sorted(project["pages"], key=lambda page:page["number"]):
            number = page["number"]
            source = library.original(project,number)
            cleaned = library.cleaned_page(project,number) if translated else None
            source = cleaned or source
            target = folder / f"{number:04d}.{FORMATS[fmt]}"
            if translated and str(number) not in project["plans"]:
                raise ValueError(f"Page {number} still needs review.")
            edits = project["plans"].get(str(number),[]) if translated else []
            lettered = bool(cleaned and str(number) in project.get("lettered_pages", []))
            if edits:
                rendered,warnings = render_page(source,edits,project["font"],
                                                precleaned=cleaned is not None,lettered=lettered)
                if warnings:
                    raise ValueError(f"Page {number}: " + " ".join(warnings))
                rgb = rendered.convertToFormat(QImage.Format.Format_RGB888)
                page_image = Image.frombytes("RGB",(rgb.width(),rgb.height()),rgb.constBits(),"raw","RGB",rgb.bytesPerLine())
                del rgb, rendered
            else:
                page_image = Image.open(source)
            with page_image:
                page_image.save(target, format="HEIF" if fmt=="HEIC" else fmt.upper(), quality=92)
            files.append(target)
        with atomic(destination) as staged:
            if container in ("RAR","CBR"):
                write_rar(staged, files)
            elif container=="7Z":
                packed = folder/"pages.7z"
                subprocess.run([str(ASSETS/"7zip"/"7z.exe"),"a","-t7z","-mx=0",str(packed),
                                *[p.name for p in files]],cwd=folder, check=True,capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                shutil.copyfile(packed,staged)
            else:
                with ZipFile(staged,"w",ZIP_STORED) as archive:
                    for file in files:
                        archive.write(file,file.name)
