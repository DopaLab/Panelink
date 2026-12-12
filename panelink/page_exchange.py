import re
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, PngImagePlugin

from .store import atomic, check_dimensions

TOKEN = re.compile(r"panelink-([a-f0-9]{12})", re.IGNORECASE)
TAG = "Panelink repair ticket"


def export_page(source, destination, token):
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text(TAG, token)
    with Image.open(source) as image, atomic(destination) as temp:
        image.save(temp, "PNG", pnginfo=metadata)


def identify_page(file, tickets, current_page=None):
    with Image.open(file) as image:
        token = image.info.get(TAG)
    match = TOKEN.search(Path(file).stem)
    filename_token = match[1].lower() if match else None
    if token or filename_token:
        if token and filename_token and token != filename_token:
            raise ValueError("The filename and embedded page ticket disagree.")
        key = token or filename_token
        if key not in tickets:
            raise ValueError("This repair ticket belongs to another chapter or has been replaced.")
        return key
    if len(tickets) == 1:
        return next(iter(tickets))
    current_tickets = [key for key, page in tickets.items() if page == current_page]
    if len(current_tickets) == 1:
        return current_tickets[0]
    raise ValueError("Choose the return file with its original Panelink ticket in the filename.")


def lettering_brief(project, page):
    lines = [edit for edit in project["plans"].get(str(page), []) if edit["text"].strip()]
    if not lines:
        raise ValueError("This page has no saved translation yet. Import its translation first.")
    title = f'{project["series"]} / {project["title"]} / page {page}'
    instructions = (
        "Using your image generator, letter this exact page with the locked translations below. "
        "Match the original font and feel. Copy every Translation exactly. "
        "Return the complete page at its original aspect ratio and resolution."
    )
    blocks = []
    for index, edit in enumerate(lines, 1):
        coordinates = ", ".join(map(str, edit["box"]))
        block = [f"{index}. Box ({coordinates}) in full-page thousandths [left, top, width, height]"]
        if edit["source"].strip():
            block.append("Source: " + edit["source"])
        if edit.get("annotation"):
            block.append("Placement: keep the source art and add a caption beside the original.")
        block.append("Translation:\n" + edit["text"])
        blocks.append("\n".join(block))
    return f"{title}\n\n{instructions}\n\n" + "\n\n".join(blocks) + "\n"


def import_page(file, folder, page):
    width, height = page["width"], page["height"]
    with Image.open(file) as image:
        check_dimensions(*image.size)
        image = ImageOps.exif_transpose(image)
        if abs((image.width / image.height) / (width / height) - 1) > .01:
            raise ValueError("The image has a different aspect ratio. Return the full page with its original framing.")
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
        else:
            image = image.convert("RGB")
        if image.size != (width, height):
            image = image.resize((width, height), Image.Resampling.LANCZOS)
        name = f"clean-{uuid4().hex}.png"
        with atomic(folder / name) as temp:
            image.save(temp, "PNG")
    return name
