import hashlib
import io
from pathlib import Path

from PIL import Image

from .store import atomic, check_dimensions


def detect(image, number):
    """Locate closed, nearly white interiors with dark lettering and a blank rim."""
    import cv2 as cv
    import numpy as np
    sample = image.copy()
    sample.thumbnail((1050, 10000))
    gray = cv.cvtColor(np.asarray(sample), cv.COLOR_RGB2GRAY)
    white = (gray >= 230).astype(np.uint8)
    count, labels, stats, _ = cv.connectedComponentsWithStats(white, connectivity=4)
    width, height = sample.size
    results = {}
    for index in range(1, count):
        x, y, w, h, area = map(int, stats[index])
        if min(w, h) < width * .046 or area < width ** 2 * .006 or area < .35 * w * h:
            continue
        if min(x, y, width-x-w, height-y-h) <= 1 or h > width * 1.5:
            continue
        mask = (labels[y:y+h, x:x+w] == index).astype(np.uint8)
        contours, _ = cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        inside = cv.drawContours(np.zeros_like(mask), contours, -1, 1, cv.FILLED)
        ink = (gray[y:y+h, x:x+w] < 130) & (inside > 0)
        if not .009 < ink.mean() < .32:
            continue
        ys, xs = np.where(ink)
        ax, bx = int(xs.min()), int(xs.max()) + 1
        ay, by = int(ys.min()), int(ys.max()) + 1
        if bx - ax < w * .18 or by - ay < h * .08:
            continue
        distance = cv.distanceTransform(np.pad(mask, 1), cv.DIST_L2, 3)
        sy, sx = np.unravel_index(distance.argmax(), distance.shape)
        def point(px, py):
            return [round(1000 * px / width), round(1000 * py / height)]
        def region(x0, y0, x1, y1):
            left, top = point(max(0, x0), max(0, y0))
            right, bottom = point(min(width, x1), min(height, y1))
            return [left, top, max(1, right-left), max(1, bottom-top)]
        pad = max(5, round(width * .012))
        # Intersect the central scanlines to keep a centered text box inside
        # the balloon. The narrow tail lies outside these scanlines.
        bands = []
        for row in range(round(h*.25), round(h*.75)+1):
            filled = np.flatnonzero(inside[row])
            if len(filled) >= w*.45:
                bands.append((row,int(filled[0]),int(filled[-1])+1))
        text_box = region(x+ax-pad, y+ay-pad, x+bx+pad, y+by+pad)
        if len(bands) >= h*.4:
            safe_left = max(band[1] for band in bands) + pad
            safe_right = min(band[2] for band in bands) - pad
            if safe_right-safe_left >= w*.5:
                text_box = region(x+safe_left,y+bands[0][0],x+safe_right,y+bands[-1][0]+1)
        key = f"P{number:04d}-B{len(results)+1:02d}"
        results[key] = dict(box=text_box,
                            erase=region(x-pad, y-pad, x+w+pad, y+h+pad),
                            seed=point(x+int(sx)-1, y+int(sy)-1), mode="bubble")
        # Separate stacked text blocks when their blank gap is substantially
        # larger than normal line spacing. Both share the same balloon interior.
        active = np.flatnonzero(ink.any(axis=1))
        runs = np.split(active,np.flatnonzero(np.diff(active)>1)+1)
        substantial = [r for r in runs if len(r)>=3]
        if len(substantial)>=2:
            threshold = max(width*.031, np.median([len(r) for r in substantial])*1.25)
            groups = np.split(active,np.flatnonzero(np.diff(active)>threshold)+1)
            if 1 < len(groups) <= 4 and all(len(g)>=8 for g in groups):
                common = results.pop(key)
                for group in groups:
                    lo,hi = int(group[0]),int(group[-1])+1
                    cols = np.flatnonzero(ink[lo:hi].any(axis=0))
                    group_id = f"P{number:04d}-B{len(results)+1:02d}"
                    results[group_id] = {**common,"box":region(x+cols[0]-pad,y+lo-pad,x+cols[-1]+1+pad,y+hi+pad)}
        if len(results) >= 150:
            break
    return results


def resolve_anchor(edit, page, mapping):
    edit = dict(edit)
    if "anchor" in edit:
        key = edit.pop("anchor")
        if not isinstance(key, str) or key not in mapping.get("anchors", {}):
            raise ValueError("Unknown bubble ID for this page. Check the manifest.")
        edit = {**mapping["anchors"][key], **edit}
    if "strip" in edit:
        strip = next((s for s in mapping.get("strips", []) if s["clean"] == edit["strip"]), None)
        if not strip:
            raise ValueError("Unknown strip. Copy the exact clean image path.")
        sw, sh = strip["size"]
        y0, y1 = strip["y_px"]
        def point(pair):
            if not isinstance(pair, list) or len(pair) != 2 or any(type(v) is not int for v in pair):
                raise ValueError("Expected a pixel coordinate pair.")
            x, y = pair
            if not (0 <= x <= sw and 0 <= y <= sh):
                raise ValueError("Point outside the clean strip.")
            return [round(x * 1000 / sw), round((y0 + y * (y1-y0) / sh) * 1000 / page["height"])]
        for key in ("box", "erase"):
            if key in edit:
                coords = edit[key]
                if not isinstance(coords, list) or len(coords) != 4 or any(type(v) is not int for v in coords):
                    raise ValueError("Use four pixel coordinates.")
                x, y, w, h = coords
                left, top = point([x, y])
                right, bottom = point([x+w, y+h])
                edit[key] = [left, top, right-left, bottom-top]
        if "seed" in edit:
            edit["seed"] = point(edit["seed"])
        if "polygon" in edit:
            if not isinstance(edit["polygon"], list):
                raise ValueError("Invalid polygon.")
            edit["polygon"] = [point(pair) for pair in edit["polygon"]]
    return edit


def cut_sheet(path, plans, directory):
    pending = [e for edits in plans.values() for e in edits if "crop" in e and "sprite" not in e]
    if not pending:
        return
    if not path:
        raise ValueError("Select the matching sheet PNG before validating.")
    import cv2 as cv
    import numpy as np
    with Image.open(path) as opened:
        check_dimensions(*opened.size)
        sheet = opened.convert("RGBA")
    total = 0
    for edit in pending:
        x, y, w, h = edit["crop"]
        total += w*h
        if x+w > sheet.width or y+h > sheet.height or total > 60_000_000:
            raise ValueError("Sheet crop outside image or combined crop area too large.")
        tile = sheet.crop((x, y, x+w, y+h))
        if edit["key"] != "alpha":
            rgba = np.array(tile)
            red, green, blue = rgba[:, :, :3].astype(np.int16).transpose(2, 0, 1)
            if edit["key"] == "green":
                strength = green - np.maximum(red, blue)
                background = (strength > 35) & (green > 75)
            else:
                background = np.maximum.reduce([red, green, blue]) < 48
            # Only remove background connected to a crop edge. Preserve enclosed ink.
            padded = np.pad(background.astype(np.uint8), 1, constant_values=1)
            cv.floodFill(padded, None, (0, 0), 2)
            outside = padded[1:-1, 1:-1] == 2
            rgba[outside, 3] = 0
            if edit["key"] == "green":
                rim = cv.dilate(outside.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
                rgba[rim, 1] = np.minimum(green[rim], np.maximum(red[rim], blue[rim]))
            tile = Image.fromarray(rgba)
        if not tile.getbbox():
            raise ValueError("A sheet crop is completely transparent. Check its coordinates and key.")
        data = io.BytesIO()
        tile.save(data, "PNG")
        content = data.getvalue()
        name = "bubble-" + hashlib.sha256(content).hexdigest() + ".png"
        with atomic(Path(directory) / name) as temporary:
            temporary.write_bytes(content)
        edit["sprite"] = name
