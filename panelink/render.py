from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageColor, ImageDraw, ImageFilter
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QImage, QPainter, QPen, QTextBlockFormat, QTextCharFormat,
    QTextCursor, QTextDocument, QTextOption,
)

from .store import atomic


def pixel_box(box, width, height):
    x, y, w, h = box
    left, top = x * width // 1000, y * height // 1000
    return left, top, max(left + 1, (x + w) * width // 1000), max(top + 1, (y + h) * height // 1000)


def paint_mask_stroke(painter, stroke, size, origin, fill):
    width,height = size
    left,top = origin
    points = [(min(width-1,x*width//1000)-left,min(height-1,y*height//1000)-top)
              for x,y in stroke["points"]]
    diameter = max(2,round(min(size)*stroke["width"]/1000))
    radius = (diameter+1)//2
    if len(points)>1:
        painter.line(points,fill=fill,width=diameter,joint="curve")
    for x,y in points:
        painter.ellipse((x-radius,y-radius,x+radius,y+radius),fill=fill)


def soften_mask(mask, distance):
    if not distance:
        return mask
    import cv2 as cv
    import numpy as np

    binary = (np.asarray(mask)>0).astype(np.uint8)
    inner = cv.distanceTransform(np.pad(binary,1),cv.DIST_L2,5)[1:-1,1:-1]
    return Image.fromarray(np.clip(inner*255/distance,0,255).astype(np.uint8))


def patch_region(edit, width, height):
    if brush := edit.get("brush"):
        points = [(min(width-1, x*width//1000), min(height-1, y*height//1000))
                  for x,y in brush["points"]]
        diameter = max(2, round(min(width,height) * brush["width"] / 1000))
        radius = (diameter + 1)//2
        left = max(0,min(x for x,_ in points)-radius)
        top = max(0,min(y for _,y in points)-radius)
        right = min(width,max(x for x,_ in points)+radius+1)
        bottom = min(height,max(y for _,y in points)+radius+1)
        mask = Image.new("L",(right-left,bottom-top))
        painter = ImageDraw.Draw(mask)
        paint_mask_stroke(painter,brush,(width,height),(left,top),255)
        for cut in edit.get("cuts",[]):
            paint_mask_stroke(painter,cut,(width,height),(left,top),0)
        return (left,top,right,bottom),mask
    polygon = edit.get("polygon") if edit["mode"] != "bubble" else None
    if polygon:
        points = [(min(width - 1, x * width // 1000), min(height - 1, y * height // 1000)) for x, y in polygon]
        left, right = min(x for x, _ in points), max(x for x, _ in points)
        top, bottom = min(y for _, y in points), max(y for _, y in points)
        region = left, top, right + 1, bottom + 1
        mask = Image.new("L", (right - left + 1, bottom - top + 1))
        ImageDraw.Draw(mask).polygon([(x - left, y - top) for x, y in points], fill=255)
        return region, mask
    region = pixel_box(edit.get("erase", edit["box"]), width, height)
    return region, None


def bubble_mask(patch, seed):
    import cv2 as cv
    import numpy as np

    if patch.width < 6 or patch.height < 6:
        return None
    pixels = np.asarray(patch)
    gray = cv.cvtColor(pixels, cv.COLOR_RGB2GRAY)
    x, y = seed
    if not 0 < x < patch.width - 1 or not 0 < y < patch.height - 1:
        return None
    # Similarity to a sampled interior background isolates both light and dark balloons.
    reference = int(gray[y, x])
    candidates = (np.abs(gray.astype(np.int16) - reference) <= 28).astype(np.uint8)
    cv.floodFill(candidates, None, (x, y), 2, flags=4)
    selected = (candidates == 2).astype(np.uint8)
    if any(edge.any() for edge in (selected[0], selected[-1], selected[:, 0], selected[:, -1])):
        return None
    contours, _ = cv.findContours(selected, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    outline = max(contours, key=cv.contourArea)
    area = cv.contourArea(outline)
    if area < max(20, patch.width * patch.height * .035):
        return None
    mask = cv.drawContours(np.zeros_like(selected), [outline], 0, 255, cv.FILLED)
    inset = max(1, min(5, round(min(patch.size) * .012)))
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * inset + 1, 2 * inset + 1))
    return Image.fromarray(cv.erode(mask, kernel))


def repair_balloon_outline(image, edit, region):
    """Find the drawn boundary when the background color crosses the balloon."""
    import cv2 as cv
    import numpy as np

    left, top, right, bottom = region
    margin = max(12, round(image.width * .055))
    left, top = max(0, left-margin), max(0, top-margin)
    right, bottom = min(image.width, right+margin), min(image.height, bottom+margin)
    if (right-left)*(bottom-top) > 5_000_000:
        return False
    pixels = np.asarray(image.crop((left, top, right, bottom)))
    gray = cv.cvtColor(pixels, cv.COLOR_RGB2GRAY)
    kernel_size = min(61, max(11, round(image.width * .019) | 1))
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (kernel_size, kernel_size))
    dark_strokes = cv.morphologyEx(gray, cv.MORPH_BLACKHAT, kernel)
    light_strokes = cv.morphologyEx(gray, cv.MORPH_TOPHAT, kernel)
    x0, y0, x1, y1 = pixel_box(edit["box"], *image.size)
    x0, x1 = max(0, x0-left), min(gray.shape[1], x1-left)
    y0, y1 = max(0, y0-top), min(gray.shape[0], y1-top)
    if x1 <= x0 or y1 <= y0:
        return False
    x, y = edit["seed"]
    seed = (x * image.width // 1000 - left, y * image.height // 1000 - top)
    center = ((x0+x1)//2, (y0+y1)//2)
    close_size = max(3, min(11, round(image.width*.003) | 1))
    closure = cv.getStructuringElement(cv.MORPH_ELLIPSE,(close_size,close_size))
    points = [seed, center]
    points.extend((x0+(x1-x0)*col//4,y0+(y1-y0)*row//4)
                  for col in (1,3) for row in (1,3))
    best_area = 0
    best = None
    for threshold in (16, 10, 23, 28):
        walls = cv.morphologyEx((dark_strokes >= threshold).astype(np.uint8), cv.MORPH_CLOSE, closure)
        count, labels, stats, _ = cv.connectedComponentsWithStats((walls==0).astype(np.uint8),connectivity=4)
        for px, py in points:
            if not (0 <= py < walls.shape[0] and 0 <= px < walls.shape[1]):
                continue
            label = labels[py,px]
            if not label:
                continue
            x, y, width, height, area = stats[label]
            edges = (x == 0, y == 0, x+width == walls.shape[1], y+height == walls.shape[0])
            crosses_search_edge = (
                (x == 0 and left > 0) or (y == 0 and top > 0)
                or (x+width == walls.shape[1] and right < image.width)
                or (y+height == walls.shape[0] and bottom < image.height)
            )
            if crosses_search_edge or sum(edges) > 1 or area <= best_area:
                continue
            inside = labels == label
            if inside[y0:y1,x0:x1].mean() >= .55:
                best, best_area = inside, area
    if best is None:
        return False
    inside = best
    contours, _ = cv.findContours(inside.astype(np.uint8),cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
    hull = cv.drawContours(np.zeros_like(walls),contours,-1,1,cv.FILLED)
    rim = max(1, round(image.width*.002))
    interior = cv.erode(hull,np.ones((rim*2+1,rim*2+1),np.uint8)) > 0
    # White lettering in dark balloons, dark lettering in light balloons.
    background = np.median(gray[inside])
    # Choose the polarity from the ink in this balloon's lettering
    # area. A blue or gray background alone does not imply white ink.
    sample = np.s_[y0:y1,x0:x1]
    light_ink = (light_strokes[sample] >= 26) & (gray[sample] > background + 22)
    dark_ink = (dark_strokes[sample] >= 26) & (gray[sample] < background - 22)
    bright = light_ink.sum() > dark_ink.sum()
    contrast = light_strokes if bright else dark_strokes
    candidates = contrast >= (17 if bright else 18)
    strokes = candidates & interior
    coverage = strokes.sum() / max(1,interior.sum())
    if not .002 <= coverage <= .23:
        return False
    # Thin strokes close to the border can touch the flood barrier.
    # Recover the rest of a connected glyph if its core is inside.
    count, labels, stats, _ = cv.connectedComponentsWithStats(candidates.astype(np.uint8))
    glyphs = np.zeros(count,dtype=np.uint8)
    inside_counts = np.bincount(labels[strokes],minlength=count)
    max_glyph = max(32, round(image.width*.074))
    for index in np.flatnonzero(inside_counts):
        _, _, width, height, area = stats[index]
        if max(width,height) <= max_glyph and inside_counts[index] >= area * .35:
            glyphs[index] = 1
    spread = 11 if bright else 5
    mask = cv.dilate((strokes | (glyphs[labels] > 0)).astype(np.uint8),np.ones((spread,spread),np.uint8))
    near = cv.dilate(interior.astype(np.uint8),np.ones((rim*3+1,rim*3+1),np.uint8))
    mask = mask * near * 255
    repaired = cv.inpaint(pixels,mask.astype(np.uint8),5 if bright else 4,cv.INPAINT_TELEA)
    if bright:
        repaired = cv.GaussianBlur(repaired,(7,7),0)
    image.paste(Image.fromarray(repaired),(left,top),Image.fromarray(mask.astype(np.uint8)))
    return True


def complete_strokes(image, region, fill):
    """Extend a flat mask only over nearby glyphs, excluding long contours."""
    import cv2 as cv
    import numpy as np

    x0,y0,x1,y1 = region
    margin = min(220,max(8,round(image.width*.075)))
    bounds = (max(0,x0-margin),max(0,y0-margin),
              min(image.width,x1+margin),min(image.height,y1+margin))
    patch = image.crop(bounds)
    left,top = x0-bounds[0],y0-bounds[1]
    right,bottom = x1-bounds[0],y1-bounds[1]
    delta = np.max(np.abs(np.asarray(patch).astype(np.int16)-np.array(fill,dtype=np.int16)),axis=2)
    if (delta[top:bottom,left:right] < 26).mean() < .54:
        return
    dark = (delta>52).astype(np.uint8)
    # Group disconnected parts of a syllable and adjacent letters on the same line.
    radius = max(2,min(24,round(image.width*.009)))
    groups = cv.dilate(dark,cv.getStructuringElement(cv.MORPH_ELLIPSE,(radius*2+1,radius*2+1)))
    count,labels,stats,_ = cv.connectedComponentsWithStats(groups)
    near = set(np.unique(labels[top:bottom,left:right]))
    eligible = np.zeros(count,dtype=np.uint8)
    for index in near:
        if not index:
            continue
        x,y,w,h,_ = stats[index]
        if x<=0 or y<=0 or x+w>=patch.width or y+h>=patch.height:
            continue
        if w > (x1-x0)*1.5+radius*2 or h > (y1-y0)*1.7+radius*2:
            continue
        eligible[index]=1
    mask = eligible[labels]
    mask[top:bottom,left:right] = 1
    # Clear pale antialiasing at a crop boundary even if the dark ink ends inside.
    rim = max(1,min(5,round(image.width*.002)))
    band = mask[max(0,top-rim):bottom+rim,max(0,left-rim):right+rim]
    nearby = delta[max(0,top-rim):bottom+rim,max(0,left-rim):right+rim]
    band[nearby < 64] = 1
    # Keep panel rules and balloon contours that cross the search window.
    # A physical page seam can split a glyph, so it is not a search boundary.
    count,parts,stats,_ = cv.connectedComponentsWithStats(dark)
    protect = np.zeros(count,dtype=np.uint8)
    for index in range(1,count):
        x,y,w,h,_ = stats[index]
        crosses = ((x == 0 and bounds[0] > 0) or (y == 0 and bounds[1] > 0)
                   or (x+w == patch.width and bounds[2] < image.width)
                   or (y+h == patch.height and bounds[3] < image.height))
        if crosses and max(w,h) > margin:
            protect[index] = 1
    mask[cv.dilate(protect[parts],np.ones((5,5),np.uint8)) > 0] = 0
    image.paste(fill,bounds,Image.fromarray(mask*255))
    return True


def clean_region(image, edit):
    mode = edit["mode"]
    if mode == "overlay":
        if "erase" in edit or "polygon" in edit:
            return "Overlay ignores the erase mask. Choose a cleanup mode or use Repair."
        return None
    region, mask = patch_region(edit, *image.size)
    if mask is not None and not mask.getbbox():
        return None
    feather = round(min(image.size)*edit.get("feather",0)/1000)
    left, top, right, bottom = region
    patch = image.crop(region)
    if min(patch.size) < 2:
        return "Cleanup region is too small."
    if mode == "blur":
        radius = max(1, round(min(image.size)*edit.get("blur",8)/1000))
        blurred = patch.filter(ImageFilter.GaussianBlur(radius))
        if feather:
            mask = soften_mask(mask or Image.new("L",patch.size,255), feather)
        image.paste(blurred, region, mask)
        return None
    if mode in ("inpaint", "ink_repair", "light_ink_repair"):
        import cv2 as cv
        import numpy as np

        if patch.width * patch.height > 2_000_000:
            return "Inpaint needs a tighter mask around the source lettering."
        margin = 16
        padded = (max(0, left - margin), max(0, top - margin),
                  min(image.width, right + margin), min(image.height, bottom + margin))
        context = image.crop(padded)
        complete = Image.new("L", context.size)
        complete.paste(mask if mask is not None else 255,
                       (left - padded[0], top - padded[1], right - padded[0], bottom - padded[1]))
        if not complete.getbbox() or complete.getextrema()[0] == 255:
            return "Inpaint needs surrounding pixels to sample."
        pixels = np.asarray(context)
        repair_mask = np.asarray(complete)
        if mode != "inpaint":
            gray = cv.cvtColor(pixels, cv.COLOR_RGB2GRAY)
            span = min(51,max(7,round(image.width*.014) | 1))
            kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE,(span,span))
            transform = cv.MORPH_TOPHAT if mode == "light_ink_repair" else cv.MORPH_BLACKHAT
            strokes = cv.morphologyEx(gray,transform,kernel)
            letters = cv.dilate((strokes > 45).astype(np.uint8),np.ones((3,3),np.uint8))
            repair_mask = np.where(letters,repair_mask,0).astype(np.uint8)
            if not repair_mask.any():
                return "No matching lettering strokes found. Adjust the erase region or place a caption nearby."
        restored = cv.inpaint(pixels, repair_mask, 4, cv.INPAINT_TELEA)
        image.paste(Image.fromarray(restored), padded[:2], soften_mask(Image.fromarray(repair_mask),feather))
        return None
    if mode == "bubble":
        if patch.width * patch.height > 8_000_000:
            return "Bubble search needs a smaller region."
        seed = edit.get("seed")
        if seed is None:
            return "Choose a seed on clean balloon interior."
        seed = seed[0] * image.width // 1000 - left, seed[1] * image.height // 1000 - top
        mask = bubble_mask(patch, seed)
        if mask is None:
            if repair_balloon_outline(image, edit, region):
                return None
            return "Bubble boundary could not be verified. Redraw the erase area or choose a different cleanup mode."
        fill = patch.getpixel(seed)
    else:
        samples = patch.crop((0, 0, patch.width, 1)).getcolors(patch.width)
        from itertools import chain
        from collections import Counter

        sides = (patch.crop((0, patch.height - 1, patch.width, patch.height)),
                 patch.crop((0, 0, 1, patch.height)),
                 patch.crop((patch.width - 1, 0, patch.width, patch.height)))
        counts = Counter(dict((rgb, count) for count, rgb in samples))
        counts.update(chain.from_iterable(side.get_flattened_data() for side in sides))
        fill = counts.most_common(1)[0][0]
    if "fill" in edit:
        fill = ImageColor.getrgb(edit["fill"])
    if feather:
        mask = soften_mask(mask or Image.new("L",patch.size,255),feather)
    if mode == "solid" and mask is None and edit.get("expand",True) and patch.width*patch.height <= 4_000_000:
        if complete_strokes(image,region,fill):
            return None
    if mask is not None:
        image.paste(fill, region, mask)
    else:
        image.paste(fill, region)
    return None


def lettering(edit, width, size, family):
    document = QTextDocument()
    document.setUndoRedoEnabled(False)
    document.setDocumentMargin(0)
    family = {"Ames":"Ames","sans":"Segoe UI","serif":"Georgia"}.get(edit.get("font"),family)
    if family == "Ames" and not QFontDatabase.hasFamily("Ames"):
        family = "Comic Neue"
    font = QFont(family)
    font.setPixelSize(size)
    font.setBold(edit.get("bold",edit["style"] == "emphasis"))
    font.setItalic(edit.get("italic",edit["style"] == "whisper"))
    font.setUnderline(edit.get("underline",False))
    font.setStretch(edit.get("stretch",100))
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing,size*edit.get("tracking",0)/100)
    document.setDefaultFont(font)
    option = QTextOption()
    alignment = {"left":Qt.AlignmentFlag.AlignLeft,"right":Qt.AlignmentFlag.AlignRight}.get(
        edit.get("align"),Qt.AlignmentFlag.AlignHCenter)
    option.setAlignment(alignment)
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    direction = {"ltr": Qt.LayoutDirection.LeftToRight, "rtl": Qt.LayoutDirection.RightToLeft}
    option.setTextDirection(direction.get(edit["direction"], Qt.LayoutDirection.LayoutDirectionAuto))
    document.setDefaultTextOption(option)
    cursor = QTextCursor(document)
    paragraph = QTextBlockFormat()
    paragraph.setAlignment(alignment)
    paragraph.setLineHeight(edit.get("leading",104), QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    cursor.setBlockFormat(paragraph)
    ink = QColor(edit["ink"])
    character = QTextCharFormat()
    character.setForeground(ink)
    if edit.get("outline","none") != "none":
        outline = QColor(edit["outline"])
        pen = QPen(outline)
        pen.setWidthF(max(1.0, size * edit.get("stroke",8)/100))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        character.setTextOutline(pen)
    cursor.insertText(edit["text"], character)
    document.setTextWidth(width)
    return document


def draw_text(painter, edit, width, height, family):
    left, top, right, bottom = pixel_box(edit["box"], width, height)
    import math
    padding = max(1, min(right-left,bottom-top) * edit.get("padding",8)/100)
    # Rotated text is fit to the local, rotated box chosen by the letterer.
    available_w, available_h = max(1, right - left - 2 * padding), max(1, bottom - top - 2 * padding)
    preferred = {"small": .025, "medium": .038, "auto": .05, "large": .09}[edit["size"]]
    page_scale = min(width, height)
    speech = not edit.get("annotation") and (
        edit.get("dialogue") or edit["mode"] == "bubble" and edit["style"] in ("dialogue", "whisper")
    )
    if speech and not edit.get("manual_alignment"):
        edit = {**edit, "align": "center"}
    if speech and edit["size"] == "auto" and edit.get("scale", 100) == 100:
        preferred = min(.041, max(.015, min(available_w * .115, available_h * .43) / page_scale))
    minimum = max(5, round(page_scale * .009))
    low, high = minimum, max(minimum, round(page_scale * preferred * edit.get("scale",100)/100))
    angle = math.radians(edit["rotation"])
    shear = math.tan(math.radians(edit.get("skew",0)))
    cosine, sine = math.cos(angle), math.sin(angle)
    # Bound both transformed axes inside the destination, including a 90-degree turn.
    width_limit = min(available_w / max(abs(cosine),.0001),available_h / max(abs(sine),.0001))
    fitted = None
    while low <= high:
        size = (low + high) // 2
        h = size
        fits = False
        for _ in range(6):
            line_width = min(width_limit,
                             (available_w-abs(cosine*shear-sine)*h)/max(abs(cosine),.0001),
                             (available_h-abs(sine*shear+cosine)*h)/max(abs(sine),.0001))
            if line_width < 1:
                break
            candidate = lettering(edit,line_width,size,family)
            h = candidate.size().height()
            w = candidate.size().width()
            if (abs(cosine)*w + abs(cosine*shear-sine)*h <= available_w+.05 and
                    abs(sine)*w + abs(sine*shear+cosine)*h <= available_h+.05):
                fits = True
                break
        if fits:
            fitted = candidate
            low = size + 1
        else:
            high = size - 1
    if fitted is None:
        return "Text will not fit. Enlarge the lettering box or shorten the line."
    painter.save()
    painter.translate(QPointF((left + right) / 2, (top + bottom) / 2))
    painter.rotate(edit["rotation"])
    painter.shear(shear,0)
    painter.translate(QPointF(-fitted.size().width()/2, -fitted.size().height()/2))
    fitted.drawContents(painter)
    painter.restore()
    return None


def render_page(source, edits, family, cleanup_only=False, precleaned=False, lettered=False, skip_cleanup=False):
    with Image.open(source) as opened:
        image = opened.convert("RGB")
    warnings, blocked = [], set()
    active = [(index,edit) for index,edit in enumerate(edits,1) if bool(edit.get("over_finished")) == lettered]
    for index, edit in active:
        if skip_cleanup or (precleaned and not edit.get("cleanup_on_replacement")):
            continue
        if warning := clean_region(image, edit):
            warnings.append(f"Edit {index}. {warning}")
            blocked.add(index)
    if cleanup_only:
        active = []
    for index, edit in active:
        if "sprite" in edit and index not in blocked:
            x, y, right, bottom = pixel_box(edit["box"], *image.size)
            with Image.open(Path(source).parent / edit["sprite"]) as tile:
                scaled = tile.resize((right-x,bottom-y),Image.Resampling.LANCZOS)
                image.paste(scaled,(x,y),scaled.getchannel("A"))
    width, height = image.size
    qimage = QImage(image.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888).convertToFormat(
        QImage.Format.Format_RGB32)
    painter = QPainter(qimage)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    try:
        for index, edit in active:
            if edit["text"] and "sprite" not in edit and index not in blocked:
                if warning := draw_text(painter, edit, width, height, family):
                    warnings.append(f"Edit {index}. {warning}")
    finally:
        painter.end()
    return qimage, warnings


def export_pdf(library, project, destination, translated):
    import img2pdf

    if translated and any(str(page["number"]) not in project["plans"] for page in project["pages"]):
        raise ValueError("Prepare all pages before exporting a translated chapter.")
    with TemporaryDirectory(prefix="panelink-") as directory:
        images, diagnostics = [], []
        for page in project["pages"]:
            number = page["number"]
            source = library.original(project, number)
            cleaned = library.cleaned_page(project, number) if translated else None
            source = cleaned or source
            edits = project["plans"].get(str(number), []) if translated else []
            lettered = bool(cleaned and str(number) in project.get("lettered_pages", []))
            if edits:
                image, warnings = render_page(source, edits, project["font"],
                                              precleaned=cleaned is not None, lettered=lettered)
                diagnostics.extend(f"Page {number} · {warning}" for warning in warnings)
                path = Path(directory) / source.name
                if not image.save(str(path), "PNG"):
                    raise OSError(f"Could not write page {number}.")
                source = path
            images.append(str(source))
        if diagnostics:
            raise ValueError("Resolve these edits before exporting:\n\n" + "\n".join(diagnostics[:30])
                             + (f"\n… and {len(diagnostics) - 30} more." if len(diagnostics) > 30 else ""))
        with atomic(destination) as temporary, temporary.open("wb") as output:
            img2pdf.convert(images, outputstream=output,
                            layout_fun=img2pdf.get_fixed_dpi_layout_fun((216, 216)),
                            title=project["title"], creator="Panelink")
