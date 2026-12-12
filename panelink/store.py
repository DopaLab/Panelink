import hashlib
import json
import os
import tempfile
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from PIL import Image, ImageOps

MAX_PIXELS = 40_000_000
MAX_PAGES = 750


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


@contextmanager
def atomic(destination):
    destination = Path(destination)
    fd, name = tempfile.mkstemp(prefix=".panelink-", dir=destination.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        yield temporary
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def save(path, value):
    with atomic(path) as temporary:
        temporary.write_bytes(encode(value))


def load(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def filename(name):
    cleaned = "".join(character if character.isalnum() or character in " -_" else "_" for character in name)
    return ("Panelink - " + cleaned.strip()[:90]).rstrip()


class Library:
    def __init__(self, root):
        self.root = Path(root)
        self.chapters = self.root / "chapters"
        self.memory = self.root / "glossaries"
        self.chapters.mkdir(parents=True, exist_ok=True)
        self.memory.mkdir(exist_ok=True)

    def projects(self):
        projects = [load(path) for path in self.chapters.glob("*/chapter.json")]
        return sorted(projects, key=lambda item: (item["series"].casefold(), item["title"].casefold()))

    def folder(self, project):
        return self.chapters / project["id"]

    def original(self, project, page):
        return self.folder(project) / f"{page:04d}.png"

    def cleaned_page(self, project, page):
        name = project.get("clean_pages", {}).get(str(page))
        return self.folder(project) / name if name else None

    def persist(self, project):
        save(self.folder(project) / "chapter.json", project)

    def glossary_path(self, project):
        scope = f'{project["series"].casefold()}\0{project["target"].casefold()}'
        key = hashlib.sha256(scope.encode("utf-8")).hexdigest()
        return self.memory / f"{key}.json"

    def glossary(self, project):
        return load(self.glossary_path(project), [])

    def set_glossary(self, project, terms):
        save(self.glossary_path(project), terms)

    def series_preferences(self, project):
        return load(self.glossary_path(project).with_suffix(".preferences.json"), "")

    def set_series_preferences(self, project, text):
        save(self.glossary_path(project).with_suffix(".preferences.json"), text)

    def create(self, details, sources, dpi=216):
        import shutil

        project = {
            **details, "id": uuid.uuid4().hex, "pages": [], "plans": {},
            "handoffs": {}, "proposals": [],
        }
        destination = self.folder(project)
        destination.mkdir()
        try:
            if len(sources) == 1 and sources[0].suffix.lower() == ".pdf":
                self.read_pdf(project, sources[0], dpi)
            else:
                for source in sources:
                    try:
                        with Image.open(source) as opened:
                            check_dimensions(*opened.size)
                            image = ImageOps.exif_transpose(opened)
                            record_page(self, project, image, source.name)
                    except (OSError, ValueError) as error:
                        raise ValueError(f"{source.name}: {error}") from error
            if not project["pages"]:
                raise ValueError("Choose a source with at least one page.")
            self.persist(project)
        except Exception:
            shutil.rmtree(destination)
            raise
        return project

    def read_pdf(self, project, source, dpi):
        import pypdfium2 as pdfium

        with pdfium.PdfDocument(source) as document:
            if len(document) > MAX_PAGES:
                raise ValueError(f"A chapter can contain up to {MAX_PAGES} pages.")
            for index in range(len(document)):
                with closing(document[index]) as page:
                    width, height = page.get_size()
                    if width <= 0 or height <= 0:
                        raise ValueError(f"PDF page {index + 1} has invalid dimensions.")
                    scale = min(dpi / 72, (MAX_PIXELS * .98 / (width * height)) ** .5,
                                30_000 / max(width, height))
                    with closing(page.render(scale=scale)) as bitmap:
                        record_page(self, project, bitmap.to_pil(), f"PDF page {index + 1}")


def check_dimensions(width, height):
    if width <= 0 or height <= 0 or width * height > MAX_PIXELS or max(width, height) > 30_100:
        raise ValueError("This page exceeds the 40-megapixel or 30,100-pixel edge limit.")


def record_page(library, project, image, name):
    number = len(project["pages"]) + 1
    if number > MAX_PAGES:
        raise ValueError(f"A chapter can contain up to {MAX_PAGES} pages.")
    width, height = image.size
    check_dimensions(width, height)
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        image = Image.new("RGB", image.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    else:
        image = image.convert("RGB")
    destination = library.original(project, number)
    profile = image.info.get("icc_profile")
    if profile:
        from PIL import ImageCms
        import io
        try:
            image = ImageCms.profileToProfile(image, io.BytesIO(profile), ImageCms.createProfile("sRGB"))
        except (OSError, ValueError, ImageCms.PyCMSError):
            pass
    image.save(destination, format="PNG")
    project["pages"].append({"number": number, "width": width, "height": height, "name": name})
