"""Excel (.xlsx) importer for the Sterling -80 freezer inventory."""
import re
from datetime import date, datetime
from zipfile import BadZipFile

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

VALID_RACK_SHELVES = set("ABCDE")
ROW_LETTERS = "ABCDEFGHIJ"

_SHEET_COORD_RE = re.compile(
    r"^\s*([1-5])\s*-\s*([1-5])(?:\s*-\s*[1-5])?\s*[-\s]+([A-Za-z])\s*([1-5])(?:\b|[^0-9])"
)
_CELL_COORD_RE = re.compile(r"([1-5])\s*-\s*([1-5])\s*-\s*([A-Za-z])\s*([1-5])")
_FULL_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})(?!\d)")
_KNOWN_PEOPLE = {"orly", "keren", "rachel", "etai", "yael", "hi", "olga", "shirel", "maya"}
_MEDIA_HINTS = ("dmem", "rpmi", "mccoy", "f-12", "f12", "emem", "mem", "dmso", "fbs", "g418", "pbs", "opti")


def _clean_text(val):
    if val is None:
        return ""
    text = str(val).replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"[ \t]+", " ", text).strip()


def _collapse_line(val):
    return re.sub(r"\s+", " ", _clean_text(val)).strip()


def _parse_date_value(val):
    """Return (iso_date, was_invalid)."""
    if val is None or (isinstance(val, str) and not val.strip()):
        return "", False
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d"), False
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d"), False

    s = str(val).strip()
    # Handle compact 6-digit YYMMDD dates (e.g. 251126 -> 2025-11-26)
    if re.fullmatch(r"\d{6}", s):
        try:
            return datetime.strptime(s, "%y%m%d").strftime("%Y-%m-%d"), False
        except ValueError:
            return "", True

    m = _FULL_DATE_RE.search(s)
    if m:
        p1, p2, p3 = m.group(1), m.group(2), m.group(3)
        year = int(p3) + 2000 if len(p3) == 2 else int(p3)
        if 2000 <= year <= 2035:
            try:
                return date(year, int(p2), int(p1)).strftime("%Y-%m-%d"), False
            except ValueError:
                return "", True

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        try:
            return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d"), False
        except ValueError:
            return "", True

    return "", True


def _extract_embedded_date(text):
    """Extract a valid DD/MM/YY(YY) or DD.MM.YY(YY) date from free text."""
    m = _FULL_DATE_RE.search(text)
    if not m:
        return "", text
    iso, bad = _parse_date_value(m.group(0))
    if bad or not iso:
        return "", text
    cleaned = (text[:m.start()] + " " + text[m.end():]).strip()
    cleaned = re.sub(r"[\s,;|\-]+$", "", cleaned)
    cleaned = re.sub(r"^[\s,;|\-]+", "", cleaned)
    return iso, re.sub(r"[ \t]+", " ", cleaned).strip()


def _detect_coord(sheet_name, ws):
    """Prefer sheet name coordinate (copied templates often leave stale C3 values)."""
    sname = sheet_name.strip()
    if sname.lower().startswith("template"):
        return None, None, "Template sheet"

    m = _SHEET_COORD_RE.match(sname)
    if m:
        s, r, rs, d = int(m.group(1)), int(m.group(2)), m.group(3).upper(), int(m.group(4))
        if rs not in VALID_RACK_SHELVES:
            return None, None, f"Invalid drawer '{rs}' (valid drawers in app are A-E)"
        note = None
        if re.match(r"^\s*\d\s*-\s*\d\s*-\s*\d\s*[-\s]+[A-Za-z]\d", sname):
            note = f"Normalized coordinate typo in sheet name '{sheet_name}' -> {s}-{r}-{rs}{d}"
        return (s, r, rs, d), note, None

    for col in (3, 5):
        val = _collapse_line(ws.cell(1, col).value)
        cm = _CELL_COORD_RE.search(val)
        if cm:
            s, r, rs, d = int(cm.group(1)), int(cm.group(2)), cm.group(3).upper(), int(cm.group(4))
            if rs not in VALID_RACK_SHELVES:
                return None, None, f"Invalid drawer '{rs}' (valid drawers in app are A-E)"
            return (s, r, rs, d), None, None

    return None, None, "No valid freezer coordinate (e.g. 4-1-A1) found"


def _detect_style(sheet_name, title, ws):
    combined = f"{sheet_name} {title}".lower()
    if "pink" in combined:
        return "Pink box"
    if "purple" in combined or "violet" in combined:
        return "Purple box"
    if "blue" in combined:
        return "Blue box"
    if "green" in combined:
        return "Green box"
    if "cardboard" in combined:
        return "Cardboard Box"

    # Match deliberate box-header fills (ignore FF8989 used by the blank template)
    fill = ws.cell(1, 3).fill
    if fill and fill.fill_type and fill.start_color and fill.start_color.type == "rgb":
        rgb = str(fill.start_color.rgb or "").upper()
        if rgb.endswith("00B0F0"):
            return "Blue box"
        if rgb.endswith("00B050"):
            return "Green box"
        if rgb.endswith("FFC5C5"):
            return "Pink box"
    return "Plastic Box"


def _detect_title(sheet_name, ws, coord_str):
    for col in (4, 5, 6, 7):
        val = _collapse_line(ws.cell(1, col).value)
        if val and not _CELL_COORD_RE.fullmatch(val):
            return val
    c3 = _collapse_line(ws.cell(1, 3).value)
    if c3 and not _CELL_COORD_RE.search(c3) and not re.fullmatch(r"[1-5]\s*-\s*[1-5]\s*-?", c3):
        return c3
    stripped = re.sub(r"^\s*\d\s*-\s*\d(?:\s*-\s*\d)?\s*[-\s]+[A-Za-z]\s*\d\s*", "", sheet_name).strip()
    return stripped or f"Box {coord_str}"


def _find_grid_header(ws):
    for r in range(8, min(ws.max_row + 1, 18)):
        vals = [ws.cell(r, c).value for c in range(3, 13)]
        if vals[0] == 1 and vals[1] == 2 and vals[2] == 3:
            return r, 10 if vals[9] == 10 else 9
    return None, None


def _parse_4row_cell(ws, base_r, col, coord_str, well, warnings):
    name = _collapse_line(ws.cell(base_r, col).value)
    if not name:
        return None
    raw_date = ws.cell(base_r + 1, col).value
    raw_media = ws.cell(base_r + 2, col).value
    raw_person = ws.cell(base_r + 3, col).value

    freeze_date = ""
    media_parts = []
    person = _collapse_line(raw_person)

    if raw_date is not None and _collapse_line(raw_date):
        iso, bad = _parse_date_value(raw_date)
        if not bad:
            freeze_date = iso
        else:
            d_txt = _collapse_line(raw_date)
            if any(h in d_txt.lower() for h in _MEDIA_HINTS):
                media_parts.append(d_txt)
            else:
                warnings.append(f"{coord_str} {well}: unrecognized date '{d_txt}' kept in notes")
                media_parts.append(f"Date: {d_txt}")

    if raw_media is not None and _collapse_line(raw_media):
        if isinstance(raw_media, (datetime, date)):
            iso, _ = _parse_date_value(raw_media)
            if not freeze_date and iso:
                freeze_date = iso
        else:
            m_txt = _collapse_line(raw_media)
            iso, bad = _parse_date_value(m_txt)
            if not bad and not freeze_date:
                freeze_date = iso
            elif m_txt.lower() in _KNOWN_PEOPLE and not person:
                person = m_txt
            else:
                media_parts.append(m_txt)

    return {
        "well": well,
        "name": name,
        "freeze_date": freeze_date,
        "media": " | ".join(media_parts),
        "person": person,
    }


def _parse_1row_cell(raw_val):
    text = _clean_text(raw_val)
    if not text or text.lower() in {"x", "-", "empty", "none"}:
        return None

    lines = [_collapse_line(ln) for ln in text.split("\n") if _collapse_line(ln)]
    if not lines:
        return None

    low_all = " ".join(lines).lower()
    if "plasmid:" in low_all or "bacteria:" in low_all:
        freeze_date = ""
        name = ""
        details = []
        for ln in lines:
            iso, rem = _extract_embedded_date(ln)
            if iso and not freeze_date:
                freeze_date = iso
                ln = rem
            if not ln:
                continue
            if ln.lower().startswith("plasmid:"):
                name = ln.split(":", 1)[1].strip()
            elif ln.lower().startswith("bacteria:"):
                b = ln.split(":", 1)[1].strip()
                if b:
                    details.append(b)
            elif ln.lower().startswith("selection:"):
                sel = ln.split(":", 1)[1].strip()
                if sel:
                    details.append(sel)
            else:
                details.append(ln)
        if not name:
            name = details.pop(0) if details else _collapse_line(text)
        return {
            "name": name,
            "freeze_date": freeze_date,
            "media": " | ".join(details),
            "person": "",
        }

    if len(lines) == 1:
        iso, rem = _extract_embedded_date(lines[0])
        return {
            "name": rem or lines[0],
            "freeze_date": iso,
            "media": "",
            "person": "",
        }

    name = lines[0]
    rest = lines[1:]
    if name.lower() in {"top10", "stbl3", "dh5a", "dh5α", "bl21"} and rest:
        host = name
        name = rest[0]
        rest = [host] + rest[1:]

    freeze_date = ""
    details = []
    for ln in rest:
        iso, rem = _extract_embedded_date(ln)
        if iso and not freeze_date:
            freeze_date = iso
            if rem:
                details.append(rem)
        else:
            details.append(ln)

    return {
        "name": name,
        "freeze_date": freeze_date,
        "media": " | ".join(details),
        "person": "",
    }


def import_excel(conn, file_obj, mode="replace"):
    """Import boxes and vials from a Stirling -80 Excel workbook into SQLite.

    mode:
      - 'replace': update matching boxes and keep all other existing boxes
      - 'skip':    keep existing boxes untouched, add only new coordinates
      - 'wipe':    delete all existing boxes before importing
    """
    if mode not in ("replace", "skip", "wipe"):
        raise ValueError(f"Unsupported import mode: {mode!r}")

    try:
        wb = openpyxl.load_workbook(file_obj, data_only=True)
    except (BadZipFile, InvalidFileException, OSError, KeyError) as exc:
        raise ValueError("Invalid or corrupted .xlsx file.") from exc

    report = {
        "mode": mode,
        "sheets_total": len(wb.sheetnames),
        "boxes_imported": 0,
        "boxes_updated": 0,
        "boxes_skipped_existing": 0,
        "vials_imported": 0,
        "skipped_sheets": [],
        "warnings": [],
    }

    parsed_boxes = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        coord, note, skip_reason = _detect_coord(sheet_name, ws)
        if skip_reason:
            report["skipped_sheets"].append({"sheet": sheet_name, "reason": skip_reason})
            continue
        if note:
            report["warnings"].append(note)

        s, r, rs, d = coord
        coord_str = f"{s}-{r}-{rs}{d}"
        hdr_row, size = _find_grid_header(ws)
        if not hdr_row:
            report["skipped_sheets"].append({
                "sheet": sheet_name,
                "reason": "Could not locate grid header (1..9)",
            })
            continue

        lbl1 = _collapse_line(ws.cell(hdr_row + 1, 1).value).lower()
        is_4row = "cell line" in lbl1
        step = 4 if is_4row else 1

        if not is_4row and size == 9:
            j_row = hdr_row + 10
            if _collapse_line(ws.cell(j_row, 2).value).upper() == "J":
                if any(_clean_text(ws.cell(j_row, 3 + ci).value) for ci in range(10)):
                    size = 10

        vials = []
        for ri in range(size):
            row_idx = hdr_row + 1 + ri * step
            for ci in range(size):
                well = f"{ROW_LETTERS[ri]}{ci + 1}"
                col_idx = 3 + ci
                if is_4row:
                    v = _parse_4row_cell(ws, row_idx, col_idx, coord_str, well, report["warnings"])
                else:
                    parsed = _parse_1row_cell(ws.cell(row_idx, col_idx).value)
                    v = {"well": well, **parsed} if parsed else None
                if v:
                    vials.append(v)

        if not vials:
            report["skipped_sheets"].append({"sheet": sheet_name, "reason": "Empty box (0 vials)"})
            continue

        title = _detect_title(sheet_name, ws, coord_str)
        style = _detect_style(sheet_name, title, ws)
        parsed_boxes.append({
            "code": coord_str, "shelf": s, "rack": r, "rack_shelf": rs, "depth": d,
            "title": title, "style": style, "size": size, "vials": vials,
        })

    # Write atomically so partial imports never corrupt freezer.db
    with conn:
        if mode == "wipe":
            conn.execute("DELETE FROM boxes")

        for b in parsed_boxes:
            existing = conn.execute(
                "SELECT id FROM boxes WHERE shelf=? AND rack=? AND rack_shelf=? AND depth=?",
                (b["shelf"], b["rack"], b["rack_shelf"], b["depth"]),
            ).fetchone()

            if existing:
                if mode == "skip":
                    report["boxes_skipped_existing"] += 1
                    continue
                conn.execute("DELETE FROM boxes WHERE id=?", (existing["id"],))
                report["boxes_updated"] += 1
            else:
                report["boxes_imported"] += 1

            cur = conn.execute(
                "INSERT INTO boxes (shelf, rack, rack_shelf, depth, title, style, size) "
                "VALUES (?,?,?,?,?,?,?)",
                (b["shelf"], b["rack"], b["rack_shelf"], b["depth"], b["title"], b["style"], b["size"]),
            )
            box_id = cur.lastrowid
            conn.executemany(
                "INSERT INTO vials (box_id, well, name, freeze_date, media, person) "
                "VALUES (?,?,?,?,?,?)",
                [(box_id, v["well"], v["name"], v["freeze_date"], v["media"], v["person"])
                 for v in b["vials"]],
            )
            report["vials_imported"] += len(b["vials"])

    return report