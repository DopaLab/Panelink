import hashlib
import io
import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

from .editor import region_box
from .handshake import checked_edit, rows
from .render import pixel_box
from .store import atomic, encode

REPAIR_PROMPT = """Fix only the issues listed below. Preserve approved work and the glossary. With a repair ZIP, read repair.json and its crops and return only JSON using response-template.json. Copy repair_id and each target ID exactly. Include a changes object for each target you fix. Coordinates are full-page thousandths. The manifest records each crop's position. Keep the translation unless the warning requires a wording change. Preserve outlines and artwork. Use a small adjacent overlay when cleanup would damage art. Setting mode to overlay switches off the old erase mask. Omit targets you cannot fix. With the report alone, propose corrections to the listed edits and ask for the affected crop if you need it. Leave every unlisted edit alone."""

LOCATION = re.compile(r"^Page (\d+)(?: · Edit (\d+)|,\s*edit (\d+))?", re.IGNORECASE)


def warning_location(text):
    match = LOCATION.match(text)
    if not match:
        return None, None
    index = match[2] or match[3]
    return int(match[1]), int(index)-1 if index else None


def signature(edit):
    return hashlib.sha256(encode(edit)).hexdigest()


def export_repairs(library, project, destination, ticket, warnings):
    targets = {}
    for warning in warnings:
        page, index = warning_location(warning)
        edits = project["plans"].get(str(page), [])
        if index is None or not 0 <= index < len(edits):
            continue
        target_id = f"P{page:04d}-E{index+1:03d}"
        if target_id not in targets:
            targets[target_id] = {"page":page,"index":index,"signature":signature(edits[index]),"issues":[]}
        targets[target_id]["issues"].append(warning)
    if not targets:
        raise ValueError("There are no saved regions with repairable warnings. Copy the report to share import issues.")
    with atomic(destination) as temp, ZipFile(temp,"w",ZIP_DEFLATED) as archive:
        manifest = []
        for key, target in targets.items():
            number = target["page"]
            edit = project["plans"][str(number)][target["index"]]
            original = library.cleaned_page(project,number) or library.original(project,number)
            with Image.open(original) as source:
                text = pixel_box(edit["box"], *source.size)
                mask = pixel_box(region_box(edit,True) or edit["box"], *source.size)
                padding = round(min(source.size)*.045)
                left, top = max(0,min(text[0],mask[0])-padding),max(0,min(text[1],mask[1])-padding)
                right = min(source.width,max(text[2],mask[2])+padding)
                bottom = min(source.height,max(text[3],mask[3])+padding)
                crop = source.crop((left,top,right,bottom)).convert("RGB")
                crop.thumbnail((1400,1400),Image.Resampling.LANCZOS)
                image = io.BytesIO()
                crop.save(image,"JPEG",quality=88)
                name = f"{key}.jpg"
                archive.writestr(name,image.getvalue())
                manifest.append({"id":key,"page":number,"issues":target["issues"],"edit":edit,"image":name,
                                 "crop_pixels":[left,top,right,bottom],"page_size":list(source.size)})
        archive.writestr("repair.json",encode({"repair_id":ticket,"targets":manifest}))
        archive.writestr("response-template.json",encode({"repair_id":ticket,
                           "fixes":[{"id":key,"changes":{}} for key in targets]}))
        archive.writestr("PROMPT.txt",REPAIR_PROMPT + "\n\n" + "\n".join(warnings))
    return targets


def parse_repairs(text, project):
    if len(text) > 8_000_000:
        raise ValueError("Repair response is too large.")
    text = text.strip().removeprefix("\ufeff")
    fence = re.fullmatch(r"\x60\x60\x60(?:json)?\s*(.*?)\s*\x60\x60\x60",text,re.I|re.S)
    try:
        data = json.loads(fence[1] if fence else text)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"Invalid repair JSON. {error}") from error
    token = data.get("repair_id") if isinstance(data,dict) else None
    tickets = project.get("repair_tickets",{})
    if not isinstance(token,str) or token not in tickets:
        raise ValueError("This response does not match an exported repair ZIP for this chapter.")
    fixes = data.get("fixes")
    if not isinstance(fixes,list) or not fixes or len(fixes)>len(tickets[token]):
        raise ValueError("Return at least one fix from the repair template.")
    plans, seen = {}, set()
    permitted = {"text","box","mode","erase","seed","polygon","fill","ink","size","scale","align",
                 "outline","stroke","padding","blur","annotation","rotation","bold","italic","font",
                 "direction","skew","stretch","leading","tracking","expand","feather"}
    for fix in fixes:
        key = fix.get("id") if isinstance(fix,dict) else None
        if not isinstance(key,str) or key in seen or key not in tickets[token]:
            raise ValueError("A repair target is duplicated or outside the repair ZIP.")
        seen.add(key)
        target = tickets[token][key]
        number, index = target["page"], target["index"]
        original = project["plans"].get(str(number), [])
        if index >= len(original) or signature(original[index]) != target["signature"]:
            raise ValueError(f"{key} changed since export. Make a new repair ZIP for that edit.")
        changes = fix.get("changes")
        if not isinstance(changes,dict) or not changes or changes.keys() - permitted:
            raise ValueError(f"{key} needs a nonempty changes object containing only editable properties.")
        before = original[index]
        merged = {**before,**changes}
        if merged["mode"] == "overlay":
            for name in ("erase","seed","polygon","brush","cuts"):
                merged.pop(name,None)
        after = checked_edit(merged,rows(project["pages"][number-1]))
        if "sprite" in before:
            after["sprite"] = before["sprite"]
        plans.setdefault(str(number),original.copy())[index] = after
    return plans, []
