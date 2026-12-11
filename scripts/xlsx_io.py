"""Minimal stdlib xlsx reader and writer.

Reader: enough for a Google Sheets xlsx export (shared strings, inline strings,
booleans, numbers, dates by number format). Writer: a plain multi-tab workbook
that Drive converts to a Google Sheet on upload. No openpyxl needed.
"""

import datetime as dt
import io
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}
R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

BUILTIN_DATE_FORMATS = set(range(14, 23)) | {45, 46, 47}
EXCEL_EPOCH = dt.datetime(1899, 12, 30)
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group(0)
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - 64)
    return index - 1


def _col_letters(index):
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _date_styles(zf):
    """Indexes of cellXfs entries whose number format is a date."""
    if "xl/styles.xml" not in zf.namelist():
        return set()
    root = ET.fromstring(zf.read("xl/styles.xml"))
    custom = {}
    for fmt in root.iterfind("m:numFmts/m:numFmt", NS):
        code = re.sub(r'"[^"]*"|\[[^\]]*\]', "", fmt.get("formatCode", "")).lower()
        custom[int(fmt.get("numFmtId"))] = bool(re.search(r"[dy]", code)) or ("m" in code and "h" not in code)
    dates = set()
    for i, xf in enumerate(root.iterfind("m:cellXfs/m:xf", NS)):
        fmt_id = int(xf.get("numFmtId", "0"))
        if fmt_id in BUILTIN_DATE_FORMATS or custom.get(fmt_id):
            dates.add(i)
    return dates


def _number(text, is_date):
    value = float(text)
    if is_date:
        stamp = EXCEL_EPOCH + dt.timedelta(days=value)
        return stamp.date().isoformat() if stamp.time() == dt.time(0) else stamp.isoformat(timespec="minutes")
    return int(value) if value.is_integer() else value


def read_xlsx(data):
    """Return {tab_name: [[cell, ...], ...]} with non-empty rows only, in sheet order."""
    zf = zipfile.ZipFile(io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data)
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).iterfind("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    date_styles = _date_styles(zf)
    rels = {r.get("Id"): r.get("Target") for r in
            ET.fromstring(zf.read("xl/_rels/workbook.xml.rels")).iterfind("rel:Relationship", NS)}
    workbook = ET.fromstring(zf.read("xl/workbook.xml"))
    tabs = {}
    for sheet in workbook.iterfind("m:sheets/m:sheet", NS):
        target = rels[sheet.get(R_ID)].lstrip("/")
        target = target if target.startswith("xl/") else "xl/" + target
        rows = []
        for row in ET.fromstring(zf.read(target)).iterfind("m:sheetData/m:row", NS):
            cells = {}
            for c in row.iterfind("m:c", NS):
                kind = c.get("t", "n")
                v = c.find("m:v", NS)
                if kind == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
                elif v is None or v.text is None:
                    continue
                elif kind == "s":
                    value = shared[int(v.text)]
                elif kind == "b":
                    value = v.text == "1"
                elif kind in ("str", "e"):
                    value = v.text
                else:
                    value = _number(v.text, int(c.get("s", "0")) in date_styles)
                cells[_col_index(c.get("r"))] = value
            if any(str(value).strip() for value in cells.values()):
                width = max(cells) + 1
                rows.append([cells.get(i, "") for i in range(width)])
        tabs[sheet.get("name")] = rows
    return tabs


def records(rows):
    """Header row + data rows -> list of dicts keyed by stripped header names."""
    if not rows:
        return []
    header = [str(h).strip() for h in rows[0]]
    out = []
    for row in rows[1:]:
        padded = list(row) + [""] * (len(header) - len(row))
        out.append({h: (v.strip() if isinstance(v, str) else v) for h, v in zip(header, padded) if h})
    return out


def _cell(ref, value):
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)):
        return f'<c r="{ref}"><v>{value}</v></c>'
    text = escape(INVALID_XML.sub("", str(value)))
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def write_xlsx(tabs):
    """tabs: list of (name, header, rows) where rows are lists or dicts. Returns xlsx bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(tabs) + 1))
        zf.writestr("[Content_Types].xml",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                    '<Default Extension="xml" ContentType="application/xml"/>'
                    '<Override PartName="/xl/workbook.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                    '<Override PartName="/xl/styles.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                    f'{overrides}</Types>')
        zf.writestr("_rels/.rels",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                    'Target="xl/workbook.xml"/></Relationships>')
        sheets = "".join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
                         for i, (name, _, _) in enumerate(tabs, 1))
        zf.writestr("xl/workbook.xml",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<workbook xmlns="{NS["m"]}" xmlns:r="{NS["r"]}"><sheets>{sheets}</sheets></workbook>')
        rels = "".join(f'<Relationship Id="rId{i}" '
                       'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                       f'Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(tabs) + 1))
        style_id = len(tabs) + 1
        rels += (f'<Relationship Id="rId{style_id}" '
                 'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                 'Target="styles.xml"/>')
        zf.writestr("xl/_rels/workbook.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<Relationships xmlns="{NS["rel"]}">{rels}</Relationships>')
        zf.writestr("xl/styles.xml",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<styleSheet xmlns="{NS["m"]}">'
                    '<fonts count="1"><font><sz val="10"/><name val="Arial"/></font></fonts>'
                    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
                    '<fill><patternFill patternType="gray125"/></fill></fills>'
                    '<borders count="1"><border/></borders>'
                    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                    '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
                    '</styleSheet>')
        for i, (_, header, rows) in enumerate(tabs, 1):
            lines = []
            for r, row in enumerate([header] + list(rows), 1):
                values = [row.get(h, "") for h in header] if isinstance(row, dict) else list(row)
                cells = "".join(_cell(f"{_col_letters(c)}{r}", v) for c, v in enumerate(values))
                lines.append(f'<row r="{r}">{cells}</row>')
            zf.writestr(f"xl/worksheets/sheet{i}.xml",
                        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                        f'<worksheet xmlns="{NS["m"]}"><sheetData>{"".join(lines)}</sheetData></worksheet>')
    return buf.getvalue()
