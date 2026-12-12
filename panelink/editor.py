from copy import deepcopy
from collections import defaultdict
from difflib import SequenceMatcher
import re
import unicodedata

from .render import render_page


def region_box(edit, cleanup):
    if cleanup and edit["mode"] == "overlay":
        return None
    if not cleanup and not (edit["text"] or edit.get("sprite")):
        return None
    return edit.get("erase", edit["box"]) if cleanup else edit["box"]


def move_region(edit, cleanup, dx, dy):
    moved = deepcopy(edit)
    region = region_box(moved, cleanup)
    if not region:
        return moved
    left, top, width, height = region
    points = []
    if cleanup:
        points.extend(moved.get("polygon", []))
        points.extend(moved.get("brush", {}).get("points", []))
        for cut in moved.get("cuts", []):
            points.extend(cut["points"])
        if "seed" in moved:
            points.append(moved["seed"])
    xs = [left,left+width,*[point[0] for point in points]]
    ys = [top,top+height,*[point[1] for point in points]]
    dx = max(-min(xs),min(1000-max(xs),dx))
    dy = max(-min(ys),min(1000-max(ys),dy))
    for point in points:
        point[0] += dx
        point[1] += dy
    if not cleanup and moved["mode"] != "overlay":
        moved.setdefault("erase", moved["box"])
    moved["erase" if cleanup else "box"] = [left+dx,top+dy,width,height]
    if cleanup:
        moved["cleanup_on_replacement"] = True
    return moved


def history_frame(before, after, before_terms, after_terms):
    pages = {key: before.get(key) for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
    frame = {"pages":pages}
    if before_terms != after_terms:
        frame["proposals"] = before_terms
    return frame


def apply_history(frame, plans, proposals):
    updated = plans.copy()
    for key, edits in frame["pages"].items():
        if edits is None:
            updated.pop(key,None)
        else:
            updated[key] = edits
    return updated, frame.get("proposals", proposals)


def chapter_errors(library, project):
    result = []
    for page in project["pages"]:
        number = str(page["number"])
        edits = project["plans"].get(number)
        if not edits:
            continue
        cleaned = library.cleaned_page(project,page["number"])
        source = cleaned or library.original(project,page["number"])
        lettered = bool(cleaned and number in project.get("lettered_pages",[]))
        try:
            _, warnings = render_page(source,edits,project["font"],
                                      precleaned=cleaned is not None,lettered=lettered)
        except (OSError,ValueError) as error:
            warnings = [str(error)]
        result.extend(f"Page {number} · {warning}" for warning in warnings)
    return result


WORDS = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)


def normalized_words(text):
    return tuple(WORDS.findall(unicodedata.normalize("NFKC",text).casefold().replace("’","'")))


def glossary_issues(project, glossary):
    expected = defaultdict(list)
    exact = set()
    for entry in glossary:
        spelling = entry["translated"].strip()
        words = normalized_words(spelling)
        if words and len("".join(words)) >= 4 and entry["kind"] in ("Character","Term"):
            exact.add(words)
            expected[(len(words),words[0][0])].append((words,spelling))
    sizes = {key[0] for key in expected}
    warnings = []
    for page in sorted(project["plans"],key=int):
        for index, edit in enumerate(project["plans"][page],1):
            raw = WORDS.findall(edit["text"])
            words = normalized_words(edit["text"])
            if len(raw) != len(words):
                continue
            matches = set()
            for start, word in enumerate(words):
                for length in sizes:
                    candidate = words[start:start+length]
                    if len(candidate) != length or candidate in exact or not any(token[:1].isupper() for token in raw[start:start+length]):
                        continue
                    value = " ".join(candidate)
                    for standard, display in expected.get((length,word[0]),[]):
                        joined = " ".join(standard)
                        if abs(len(value)-len(joined)) <= 2 and SequenceMatcher(None,value,joined,autojunk=False).ratio() >= .83:
                            matches.add((" ".join(raw[start:start+length]),display))
            warnings.extend(f"Page {page} · Edit {index}. Possible glossary spelling “{found}” → “{wanted}”."
                            for found,wanted in sorted(matches))
    return warnings
