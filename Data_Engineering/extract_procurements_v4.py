"""Procurement PDF -> JSON extractor (v4).

Place this script beside the `data/contracts` folder (DSGP_Data_Engineering) and run:

    python extract_procurements_v4.py                  # all folders
    python extract_procurements_v4.py --limit 10       # first 10 folders only
    python extract_procurements_v4.py --only 2025102259100 2026010767252

Requires: pip install pymupdf

What is new compared with v3
  * Footer removal only deletes the three footer lines (never page content).
  * Sections are located by their headings (Primary / Data Sheet / Schedule /
    Specifications / Submission form / Annexure / Evaluation) instead of the
    "second Item No 1" trick.
  * Data Sheet clauses, validity period, deadline, VAT rate and currency are extracted.
  * Technical specifications are parsed into structured rows (component,
    required value, mandatory flag) plus brand / warranty convenience fields.
  * Independent validation: schedule items are cross-checked against the
    Annexure-ps1 price-schedule table (item no, name, quantity, unit) and the
    technical-spec headers (name, quantity). All fields available in the
    scraped *_data.json are compared, not just three.
  * Dates are converted to ISO 8601 with the Sri Lanka offset (+05:30).
  * Raw page text is written to a separate *_raw_pages.json file so the main
    JSON stays small.
  * Report CSV lists REVIEW / ERROR folders first.
"""
from __future__ import annotations

import argparse
import csv
import html
from collections import Counter
import json
import re
import traceback
from datetime import datetime
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent
CONTRACTS = ROOT / 'data' / 'contracts'
EXTRACTION_METHOD = 'pymupdf_text_sections_v4'
SL_OFFSET = '+05:30'          # Sri Lanka Standard Time
WRITE_RAW_PAGES = True        # write <ref>_raw_pages.json (full page text, for traceability)

# --------------------------------------------------------------------------- #
# Label definitions
# --------------------------------------------------------------------------- #
PRIMARY_LABELS = {
    'procurement_method': r'Procurement\s+Method',
    'procurement_type': r'Procurement\s+Type',
    'project': r'Project',
    'buyer': r'Procurement\s+Entity',
    'title': r'Procurement\s+Title',
    'quotation_no': r'e-Quotation\s+No\.?',
    'funding': r'Funding',
    'description': r'Description',
    'submission_start': r'e-Quotation\s+(?:Submission\s+)?Start',
    'opening_date': r'e-Quotation\s+Opening',
    'closing_date': r'e-Quotation\s+Closing',
    'invitation_time': r'Invitation\s+Time',
}
DATE_FIELDS = ('submission_start', 'opening_date', 'closing_date', 'invitation_time')

ITEM_LABELS = {
    'item_name': r'Item\s+Name',
    'cpv_code': r'CPV\s*Code',
    'manufacturer_authorization': r"Manufacturer.s\s+Authorization\s+Letter",
    'unit': r'Unit',
    'quantity': r'Quantity',
    'allow_partial_quantities': r'Allow\s+Partial\s+Quantities',
    'final_destination': r'Final\s+Destination',
    'delivery_days_from_acceptance':
        r'Latest\s+Delivery\s+Date\s+from\s+the\s+date\s+of\s+Letter\s+of\s+acceptance',
    'transportation_services': r'Transportation\s+and\s+any\s+other\s+services',
}
def _loose(labels: dict) -> dict:
    """Allow zero spaces between the words of a label (PDF text sometimes glues words)."""
    return {k: v.replace(r'\s+', r'\s*') for k, v in labels.items()}


SPEC_HEAD_LABELS = {
    'item_name': r'Item\s+Name',
    'cpv_code': r'CPV\s*Code',
    'quantity': r'Quantity',
}

ITEM_LABELS = _loose(ITEM_LABELS)
SPEC_HEAD_LABELS = _loose(SPEC_HEAD_LABELS)

# Mapping to the scraped *_data.json "notice_fields"
SCRAPED_TEXT_MAP = [
    ('procurement_method', 'Procurement Method'),
    ('procurement_type', 'Procurement Type'),
    ('buyer', 'Procurement Entity'),
    ('title', 'Procurement Title'),
    ('quotation_no', 'e-Quotation No'),
    ('funding', 'Funding'),
]
SCRAPED_DATE_MAP = [
    ('submission_start', 'e-Quotation Submission Start'),
    ('opening_date', 'e-Quotation Opening'),
    ('closing_date', 'e-Quotation Closing'),
]

# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
FOOTER_RE = re.compile(
    r'(?im)^[ \t]*eGP[ \t]*\n'                                   # "eGP"
    r'|^[ \t]*Secretariat[ \t]*\n?'                              # "Secretariat"
    r'|Ref No:[ \t]*\d+[ \t]*\|[ \t]*Date & Time:[ \t]*\d{4}-\d{2}-\d{2} \d{2}:\d{2}[ \t]*\n?'
)
FOOTER_DATE_RE = re.compile(r'Date & Time:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})')


def compact(s) -> str:
    # html.unescape fixes entities that some portals leave in the PDF text, e.g. 'SIZE 1&QUOT;'
    return ' '.join(html.unescape(str(s or '')).split()).strip()


def norm_key(s) -> str:
    """Loose comparison key: upper-case letters and digits only."""
    return re.sub(r'[^A-Z0-9]', '', str(s or '').upper())


def to_iso(s):
    """'2025-11-07 11:00:00' -> '2025-11-07T11:00:00+05:30'. Returns None if unparseable."""
    s = compact(s)
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M'):
        try:
            return datetime.strptime(s, fmt).isoformat() + SL_OFFSET
        except ValueError:
            pass
    try:
        return datetime.strptime(s, '%Y-%m-%d').date().isoformat()
    except ValueError:
        return None


def remove_footer(text: str) -> str:
    """Remove only the eGP footer lines; never remove page content."""
    return FOOTER_RE.sub('', text)


def heading(text: str, pattern: str, start: int = 0):
    """Find a heading that sits alone on its own line (returns a re.Match or None)."""
    return re.compile(r'(?im)^[ \t]*' + pattern + r'[ \t]*$').search(text, start)


def split_labels(text: str, labels: dict) -> dict:
    """Return {key: value} where each value is the text between a label and the next label.
    Labels are only recognised at the start of a line and may span lines."""
    found = []
    for key, pattern in labels.items():
        for m in re.finditer(r'(?im)^[ \t]*' + pattern + r'(?![A-Za-z])[ \t]*', text):
            found.append((m.start(), m.end(), key))
    found.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    dedup = []
    for match in found:
        if dedup and match[0] < dedup[-1][1]:
            continue
        dedup.append(match)
    result = {}
    for i, (start, end, key) in enumerate(dedup):
        next_start = dedup[i + 1][0] if i + 1 < len(dedup) else len(text)
        value = compact(text[end:next_start])
        if key not in result or not result[key]:
            result[key] = value or None
    return result


def split_labels_ordered(text: str, labels: dict) -> dict:
    """Like split_labels, but the labels are searched IN ORDER (each one after the
    previous one). This stops a value that happens to look like a label (for example
    a unit of measure called "Unit", or a wrapped item name that starts with "Quantity")
    from being mistaken for a label. Labels missing from the text give None."""
    found, pos = [], 0
    for key, pattern in labels.items():
        m = re.compile(r'(?im)^[ \t]*' + pattern + r'(?![A-Za-z])[ \t]*').search(text, pos)
        if m:
            found.append((m.start(), m.end(), key))
            pos = m.end()
    result = {k: None for k in labels}
    for i, (_, end, key) in enumerate(found):
        nxt = found[i + 1][0] if i + 1 < len(found) else len(text)
        result[key] = compact(text[end:nxt]) or None
    return result


# --------------------------------------------------------------------------- #
# PDF reading
# --------------------------------------------------------------------------- #
def vertical_segments(page):
    """Vertical border segments of the page as [(x, y_top, y_bottom)]."""
    segs = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return segs
    for d in drawings:
        for it in d['items']:
            if it[0] == 'l':
                p1, p2 = it[1], it[2]
                if abs(p1.x - p2.x) < 0.8 and abs(p1.y - p2.y) > 5:
                    segs.append((p1.x, min(p1.y, p2.y), max(p1.y, p2.y)))
            elif it[0] == 're':
                r = it[1]
                if r.width < 1.5 and r.height > 5:
                    segs.append((r.x0, r.y0, r.y1))
    return segs


def column_border_at(segs, y):
    """x of the border between the 'Component' and 'Required Specification' columns at
    height y. Only a 3-column table row qualifies (outer left, 2 inner, outer right
    borders); in any other table the answer is None. Looking at the height of each line
    (not the whole page) keeps a second table on the same page from being mistaken
    for the specification table."""
    xs = sorted({round(x) for x, y0, y1 in segs if y0 - 1 <= y <= y1 + 1})
    merged = []
    for x in xs:
        if merged and x - merged[-1] <= 2:
            continue
        merged.append(x)
    return float(merged[1]) if len(merged) == 4 else None


def page_lines(page, segs):
    """[(text, x0, border)] for every text line, in the same order as page.get_text()."""
    out = []
    for b in page.get_text('dict').get('blocks', []):
        if b.get('type') != 0:
            continue
        for ln in b.get('lines', []):
            t = compact(''.join(sp['text'] for sp in ln['spans']))
            if t:
                y = (ln['bbox'][1] + ln['bbox'][3]) / 2
                out.append((t, ln['bbox'][0], column_border_at(segs, y)))
    return out


def read_pdf(path: Path) -> list:
    pages = []
    with pymupdf.open(path) as doc:
        for n, page in enumerate(doc, 1):
            raw = page.get_text(sort=False)
            segs = vertical_segments(page)
            pages.append({
                'page_number': n,
                'text': raw,
                'characters': len(raw.strip()),
                'needs_ocr_review': len(raw.strip()) < 35,
                'geom': page_lines(page, segs),   # kept in memory only
            })
    return pages


# --------------------------------------------------------------------------- #
# Section parsers
# --------------------------------------------------------------------------- #
def parse_primary(text: str, warnings: list) -> dict:
    p = split_labels(text, PRIMARY_LABELS)
    for k in PRIMARY_LABELS:
        p.setdefault(k, None)
    # 'Procurement Ref' and 'No.' are printed on separate lines
    m = re.search(r'Procurement\s+Ref\s*\n?\s*No\.?\s*\n?\s*(\d{8,})', text, re.I)
    p['ref_no'] = m.group(1) if m else None
    # ISO dates; keep original strings for traceability
    p['dates_original'] = {k: p.get(k) for k in DATE_FIELDS}
    for k in DATE_FIELDS:
        if p.get(k):
            iso = to_iso(p[k])
            if iso is None:
                warnings.append(f'Could not parse date {k}: {p[k]!r}')
            p[k] = iso or p[k]
    return p


def parse_data_sheet(text: str, full_text: str) -> dict:
    ds = {'clauses': {}, 'purchaser': None, 'validity_days': None, 'validity_until': None,
          'submission_deadline': None, 'must_quote_full_quantity_per_item': None}
    m = re.search(r'The\s+Purchaser\s+is:\s*(.+?)(?=\s*ITV\s+Clause|\s*\n\s*\d{1,2}\s*\n|\Z)',
                  text, re.S | re.I)
    if m:
        ds['purchaser'] = compact(m.group(1))
    # The 'Annexure-1' conditions table (title / mandatory) is not a clause: parse it separately.
    ds['annexure_1_requirements'] = []
    am = re.search(r'(?im)^[ \t]*Annexure-1[ \t]*\n[ \t]*#', text)
    if am:
        table = re.split(r'(?i)Mandatory[ \t]*\n', text[am.start():], maxsplit=1)[-1]
        for n, title, flag in re.findall(
                r'(?ms)^[ \t]*(\d{1,2})(?:[ \t]+|[ \t]*\n)(.+?)\n[ \t]*(Yes|No)[ \t]*'
                r'(?=\n[ \t]*\d{1,2}(?:[ \t]|$)|\s*\Z)', table):
            ds['annexure_1_requirements'].append(
                {'no': int(n), 'requirement': compact(title), 'mandatory': flag.lower() == 'yes'})
        text = text[:am.start()]
    # Clauses: a line that starts with e.g. 3.1 / 7.1 / 10.1c
    body = re.split(r'(?i)ITV\s+Clause\s+Ref\.?', text, maxsplit=1)[-1]
    # clause numbers like 7.1 / 10.1c, or a bare number alone on its line (1, 2, 3 ...)
    raw_marks = list(re.finditer(r'(?m)^[ \t]*(\d{1,2}\.\d{1,2}[a-z]?(?=[ \t]|$)|\d{1,2}(?=[ \t]*$))', body))
    marks, seen, last_bare = [], set(), 0
    for mk in raw_marks:
        key = mk.group(1)
        if key in seen:
            continue                      # same number again = part of a table, not a new clause
        if '.' not in key:
            if int(key) <= last_bare:
                continue                  # bare clause numbers only ever increase
            last_bare = int(key)
        seen.add(key)
        marks.append(mk)
    for i, mk in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        value = re.sub(r'\be-\s+Quotation', 'e-Quotation', compact(body[mk.end():end]))
        if value:                         # a bare '2' directly followed by '2.1' has no text of its own
            ds['clauses'][mk.group(1)] = value
    flat = compact(text)
    m = re.search(r'Validity\s+Period\s+is\s+(\d+)\s+days', flat, re.I)
    if m:
        ds['validity_days'] = int(m.group(1))
    m = re.search(r'Validity\s+Period.*?till\s+(\d{4}-\d{2}-\d{2})', flat, re.I)
    if m:
        ds['validity_until'] = m.group(1)
    m = re.search(r'Deadline\s+for\s+Submission.*?(\d{4}-\d{2}-\d{2})\s+at\s+(\d{1,2}:\d{2})', flat, re.I)
    if m:
        ds['submission_deadline'] = to_iso(f'{m.group(1)} {m.group(2).zfill(5)}')
    if re.search(r'100\s*%\s+of\s+the\s+quantity|quote\s+for\s+full\s+quantity', flat, re.I):
        ds['must_quote_full_quantity_per_item'] = True
    return ds


def parse_price_meta(full_text: str) -> dict:
    flat = compact(full_text)
    meta = {'currency': None, 'vat_rate_percent': None}
    m = re.search(r'All\s+prices\s+are\s+in\s+([A-Z]{3})', flat)
    if m:
        meta['currency'] = m.group(1)
    m = re.search(r'vat\s+amount\s*=\s*(\d+(?:\.\d+)?)\s*%', flat, re.I)
    if m:
        meta['vat_rate_percent'] = float(m.group(1))
    return meta


ITEM_MARK = re.compile(r'(?im)^[ \t]*Item[ \t]*\n?[ \t]*No[ \t]*\n?[ \t]*(\d{1,4})[ \t]*$')


def _to_number(s):
    s = compact(s).replace(',', '')
    return float(s) if re.fullmatch(r'\d+(?:\.\d+)?', s) else None


def item_segments(text: str):
    marks = list(ITEM_MARK.finditer(text))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        yield int(m.group(1)), text[m.end():end]


def parse_schedule_items(text: str) -> list:
    items = []
    for no, seg in item_segments(text):
        f = split_labels_ordered(seg, ITEM_LABELS)
        d = f.get('delivery_days_from_acceptance')
        dm = re.search(r'\b\d+\b', d) if d else None
        cpv = re.search(r'\b\d{8}-\d\b', f.get('cpv_code') or '')
        name = compact(f.get('item_name'))
        unit_hint = re.search(r'\((FEET|FT|METERS?|MTRS?|KG|LITERS?|LITRES?)\)', name, re.I)
        items.append({
            'item_no': no,
            'item_name': name or None,
            'cpv_code': cpv.group() if cpv else None,
            'quantity': _to_number(f.get('quantity')),
            'unit': f.get('unit'),
            'unit_hint': unit_hint.group(1).lower() if unit_hint else None,
            'allow_partial_quantities': f.get('allow_partial_quantities'),
            'manufacturer_authorization': f.get('manufacturer_authorization'),
            'delivery_days_from_acceptance': int(dm.group()) if dm else None,
            # In the PDF "Final Destination" is often blank and the place name sits
            # on the "Transportation and any other services" row; keep both raw.
            'final_destination': f.get('final_destination'),
            'transportation_services': f.get('transportation_services'),
            'delivery_location': f.get('final_destination') or f.get('transportation_services'),
            'delivery_location_source': ('final_destination' if f.get('final_destination')
                                         else 'transportation_services' if f.get('transportation_services')
                                         else None),
        })
    return items


SPEC_HEADER_RE = re.compile(
    r'Component\s+Description\s+Required\s*Specification\s+Mandatory\s*/\s*Non[\s-]*Mandatory', re.I)
FLAG_RE = re.compile(r'^(Non[\s-]*Mandatory|Mandatory)$', re.I)


def _split_component(lines: list, item_key: str):
    """Split a row's lines into (component, required). In many tenders the component
    column repeats the item description over several lines; if the leading lines spell
    (a prefix of) the item name, they are the component. Otherwise the first line is."""
    best = 1
    for k in range(2, len(lines) + 1):
        joined = norm_key(' '.join(lines[:k]))
        if len(joined) >= 8 and item_key.startswith(joined):
            best = k
    return compact(' '.join(lines[:best])), compact(' '.join(lines[best:])) or None


def _geometry_split(lines: list, geom):
    """Split a row into (component, required) using the x-position of each line:
    lines left of the column border belong to the Component column. Returns None
    when the lines cannot be located reliably."""
    if not geom or geom.get('pos') is None:
        return None
    L, pos, cols = geom['lines'], geom['pos'], []
    for ln in lines:
        key = compact(ln)
        # only lines inside a 3-column table row count; the 'Item Name' / 'Quantity' labels of
        # the item header table just above (no such border) must not be mistaken for a row
        j = next((i for i in range(pos, len(L)) if L[i][0] == key and L[i][2] is not None), None)
        if j is None:
            return None
        cols.append(0 if L[j][1] < L[j][2] else 1)
        pos = j + 1
    k = 0
    while k < len(cols) and cols[k] == 0:
        k += 1
    if any(c == 0 for c in cols[k:]):
        return None
    geom['pos'] = pos
    return compact(' '.join(lines[:k])) or None, compact(' '.join(lines[k:])) or None


def parse_spec_rows(table_text: str, item_name: str = '', geom=None):
    """Parse 'Component / Required specification / Mandatory flag' rows."""
    table_text = SPEC_HEADER_RE.sub('', table_text, count=1)
    # a flag split over two lines: "Non" + "Mandatory"
    table_text = re.sub(r'(?im)^[ \t]*Non[ \t-]*\n[ \t]*Mandatory[ \t]*$', 'Non Mandatory', table_text)
    rows, buf, blanks, fallback = [], [], 0, 0
    for line in table_text.splitlines():
        line = line.strip()
        if not line:
            continue
        if FLAG_RE.match(line):
            mandatory = not line.lower().startswith('non')
            if buf:
                split = _geometry_split(buf, geom)
                if split is None:
                    fallback += 1
                    split = _split_component(buf, norm_key(item_name))
                rows.append({'component': split[0], 'required_specification': split[1],
                             'mandatory': mandatory})
                buf = []
            else:
                # a flag with no text: an empty row in the tender (e.g. split by a page break)
                rows.append({'component': None, 'required_specification': None,
                             'mandatory': mandatory})
                blanks += 1
        else:
            buf.append(line)
    return rows, buf, blanks, fallback   # buf = leftover lines that never got a flag (should be empty)


def parse_spec_items(text: str, warnings: list, info: list, geom=None) -> dict:
    out, fallback_items = {}, {}
    for no, seg in item_segments(text):
        hm = SPEC_HEADER_RE.search(seg)
        head = seg[:hm.start()] if hm else seg
        table = seg[hm.start():] if hm else ''
        h = split_labels_ordered(head, SPEC_HEAD_LABELS)
        rows, leftover, blanks, fb = parse_spec_rows(table, h.get('item_name') or '', geom)
        if fb:
            fallback_items[no] = fb
        if blanks:
            info.append(f'Item {no}: {blanks} empty specification row(s) in the PDF (flag only, no text)')
        if leftover:
            after = (rows[-1]['component'] or rows[-1]['required_specification']) if rows else 'start of table'
            warnings.append(f'Item {no}: unparsed specification lines after {after!r}: '
                            f'{compact(" ".join(leftover))[:80]}')
        if not hm:
            warnings.append(f'Item {no}: specification table header not found')
        out[no] = {
            'name': compact(h.get('item_name')),
            'quantity': _to_number(h.get('quantity')),
            'rows': rows,
            'raw': SPEC_HEADER_RE.sub('', table, count=1).strip(),
        }
    if fallback_items:
        listed = ', '.join(str(n) for n in list(fallback_items)[:12]) + (' ...' if len(fallback_items) > 12 else '')
        info.append(f'{sum(fallback_items.values())} specification row(s) (items {listed}) were split into '
                    f'component / required text by wording, not table geometry; check them if the columns matter')
    return out


def parse_annexure(text: str) -> list:
    """Annexure-ps1: '<no> <description> <qty> <unit>' rows (rows wrap across lines)."""
    flat = compact(text)
    hm = re.search(r'Quantity\s+Unit\b', flat)
    pos = hm.end() if hm else 0
    rows, n = [], 1
    while True:
        m = re.compile(rf'(?<!\S){n} (.+?) (\d[\d,]*\.\d{{2}}) ([A-Za-z]+)(?=\s|$)').search(flat, pos)
        if not m:
            break
        rows.append({'item_no': n, 'item_name': m.group(1), 'quantity': float(m.group(2).replace(',', '')),
                     'unit': m.group(3)})
        pos = m.end()
        n += 1
    return rows


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def compare_with_scraped(folder: Path, ref: str, primary: dict, items: list, warnings: list, info: list):
    comparison, attachments = {}, []
    path = folder / f'{ref}_data.json'
    if not path.exists():
        info.append('No scraped *_data.json found; source comparison skipped')
        return comparison, attachments
    try:
        source = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError) as e:
        warnings.append(f'Could not read scraped JSON: {e}')
        return comparison, attachments
    notice = source.get('notice_fields', {})

    if source.get('ref_no') and source['ref_no'] != primary.get('ref_no'):
        warnings.append(f'ref_no differs from scraped JSON: {primary.get("ref_no")} vs {source["ref_no"]}')

    for key, skey in SCRAPED_TEXT_MAP:
        expected = notice.get(skey)
        if not expected:
            continue
        ok = norm_key(expected) == norm_key(primary.get(key))
        comparison[key] = {'matches_scraped': ok, 'scraped_value': expected}
        if not ok:
            warnings.append(f'{key} differs from scraped JSON')
    for key, skey in SCRAPED_DATE_MAP:
        expected = notice.get(skey)
        if not expected:
            continue
        ok = to_iso(expected) == primary.get(key)
        comparison[key] = {'matches_scraped': ok, 'scraped_value': expected}
        if not ok:
            warnings.append(f'{key} differs from scraped JSON')

    # The scraper stores the CPV code as a key, e.g. "34000000-7": "Transport equipment..."
    scraped_cpv = {k for k in notice if re.fullmatch(r'\d{8}-\d', k)}
    pdf_cpv = {i['cpv_code'] for i in items if i.get('cpv_code')}
    if scraped_cpv:
        ok = scraped_cpv == pdf_cpv
        comparison['cpv_codes'] = {'matches_scraped': ok, 'scraped_value': sorted(scraped_cpv)}
        if not ok:
            warnings.append('CPV codes differ from scraped JSON')

    attachments = [k for k, v in notice.items() if str(v).strip().lower() == 'download']
    return comparison, attachments


def validate_items(items, specs, annex, warnings, info, spec_heading_found=True):
    numbers = [i['item_no'] for i in items]
    if not numbers:
        warnings.append('No structured schedule items found')
        return
    if numbers != list(range(1, len(numbers) + 1)):
        warnings.append('Schedule item numbers have gaps, duplicates or are out of order')
    for it in items:
        missing = [k for k in ('item_name', 'cpv_code', 'quantity', 'unit', 'delivery_days_from_acceptance')
                   if it.get(k) in (None, '')]
        if missing:
            warnings.append(f'Item {it["item_no"]}: missing {", ".join(missing)}')

    # schedule vs technical specification headers
    if not specs:
        warnings.append('No technical specification items found '
                        f'(Specifications heading {"found" if spec_heading_found else "NOT found"})')
    else:
        if set(numbers) != set(specs):
            warnings.append(f'Technical specification item numbers differ from schedule: '
                            f'missing {sorted(set(numbers) - set(specs))}, extra {sorted(set(specs) - set(numbers))}')
        for it in items:
            s = specs.get(it['item_no'])
            if not s:
                continue
            if norm_key(s['name']) != norm_key(it['item_name']):
                warnings.append(f'Item {it["item_no"]}: name differs between schedule and specifications '
                                f'(schedule {compact(it["item_name"])[:50]!r} vs spec {s["name"][:50]!r})')
            if s['quantity'] != it['quantity']:
                warnings.append(f'Item {it["item_no"]}: quantity differs between schedule and specifications')
            if not s['rows']:
                warnings.append(f'Item {it["item_no"]}: no specification rows parsed')

    # schedule vs Annexure-ps1 (independent source inside the same PDF)
    if not annex:
        info.append('Annexure-ps1 not found; price-schedule cross-check skipped')
    else:
        if len(annex) != len(items):
            warnings.append(f'Annexure has {len(annex)} items but schedule has {len(items)}')
        by_no = {a['item_no']: a for a in annex}
        for it in items:
            a = by_no.get(it['item_no'])
            if not a:
                warnings.append(f'Item {it["item_no"]}: not found in Annexure')
                continue
            if norm_key(a['item_name']) != norm_key(it['item_name']):
                warnings.append(f'Item {it["item_no"]}: name differs from Annexure '
                                f'(schedule {compact(it["item_name"])[:50]!r} vs annexure {a["item_name"][:50]!r})')
            if a['quantity'] != it['quantity']:
                warnings.append(f'Item {it["item_no"]}: quantity differs from Annexure '
                                f'({it["quantity"]} vs {a["quantity"]})')
            if a['unit'] != it['unit']:
                warnings.append(f'Item {it["item_no"]}: unit differs from Annexure '
                                f'({it["unit"]!r} vs {a["unit"]!r})')


# --------------------------------------------------------------------------- #
# Per-folder extraction
# --------------------------------------------------------------------------- #
def extract_one(folder: Path) -> dict:
    ref = folder.name
    main = folder / f'{ref}.pdf'
    if not main.exists():
        raise FileNotFoundError(f'Main PDF not found: {main.name}')
    pdfs = [main] + sorted(p for p in folder.glob('*.pdf') if p != main)
    docs = [{'filename': p.name, 'role': 'main' if p == main else 'attachment', 'pages': read_pdf(p)}
            for p in pdfs]
    pages = docs[0]['pages']
    warnings, info = [], []

    raw_all = '\n'.join(p['text'] for p in pages)
    fm = FOOTER_DATE_RE.search(raw_all)
    pdf_generated_at = to_iso(fm.group(1)) if fm else None

    all_text = '\n'.join(remove_footer(p['text']) for p in pages)

    # ---- locate sections by their headings ------------------------------- #
    h_ds = heading(all_text, r'Data\s+Sheet')
    h_sor = heading(all_text, r'Schedule\s+Of\s+Requirements')
    h_spec = heading(all_text, r'Specifications', h_sor.end() if h_sor else 0)
    h_form = heading(all_text, r'e-Quotation\s+Submission\s+Form', h_spec.end() if h_spec else 0)
    h_annex = heading(all_text, r'Annexure-ps1')
    h_eval = heading(all_text, r'Evaluation\s+Criteria', h_annex.end() if h_annex else 0)

    primary_text = all_text[:h_ds.start()] if h_ds else remove_footer(pages[0]['text'])
    if not h_ds:
        warnings.append('Data Sheet heading not found')
    primary = parse_primary(primary_text, warnings)
    if primary['ref_no'] != ref:
        warnings.append(f'Reference missing or mismatch: {primary["ref_no"]} vs {ref}')

    data_sheet = {}
    if h_ds and h_sor:
        data_sheet = parse_data_sheet(all_text[h_ds.end():h_sor.start()], all_text)
    else:
        warnings.append('Could not isolate Data Sheet section')

    schedule_items, spec_items = [], {}
    if not h_sor:
        warnings.append('Schedule Of Requirements heading not found')
    else:
        sched_end = h_spec.start() if h_spec else (h_form.start() if h_form else len(all_text))
        sched_text = all_text[h_sor.end():sched_end]
        spec_text = ''
        if h_spec:
            spec_end = h_form.start() if h_form else len(all_text)
            spec_text = all_text[h_spec.end():spec_end]
        else:
            # Fallback: no 'Specifications' heading - split where item numbering restarts
            info.append('No Specifications heading; split by restarted item numbering')
            marks = list(ITEM_MARK.finditer(sched_text))
            restarts = [m for m in marks[1:] if int(m.group(1)) == int(marks[0].group(1))] if marks else []
            if restarts:
                spec_text = sched_text[restarts[0].start():]
                sched_text = sched_text[:restarts[0].start()]
        schedule_items = parse_schedule_items(sched_text)
        geom = None
        gl = [t for p in pages for t in p['geom']]
        i_sor = next((i for i, t in enumerate(gl) if t[0].lower() == 'schedule of requirements'), None)
        i_spec = next((i for i, t in enumerate(gl) if i_sor is not None and i > i_sor
                       and t[0].lower() == 'specifications'), None)
        if i_spec is not None:
            geom = {'lines': gl, 'pos': i_spec + 1}
        spec_items = parse_spec_items(spec_text, warnings, info, geom) if spec_text else {}

    # ---- merge specs into items ------------------------------------------ #
    for it in schedule_items:
        s = spec_items.get(it['item_no'])
        rows = s['rows'] if s else []
        by_comp = {compact(r['component']).lower(): r for r in rows}
        brand = by_comp.get('brand')
        warranty = by_comp.get('warranty')
        wtxt = warranty['required_specification'] if warranty else None
        wm = re.search(r'(\d+(?:\.\d+)?)\s*(month|year)s?', wtxt or '', re.I)
        months = None
        if wm:
            months = float(wm.group(1)) * (12 if wm.group(2).lower() == 'year' else 1)
            months = int(months) if months == int(months) else months
        it['brand'] = brand['required_specification'] if brand else None
        it['warranty_text'] = wtxt
        it['warranty_months'] = months
        it['specifications'] = rows
        it['technical_specifications_raw'] = s['raw'] if s else None

    annex = []
    if h_annex:
        annex_end = h_eval.start() if h_eval else len(all_text)
        annex = parse_annexure(all_text[h_annex.end():annex_end])

    price_meta = parse_price_meta(all_text)

    # ---- validation ------------------------------------------------------- #
    validate_items(schedule_items, spec_items, annex, warnings, info, bool(h_spec))
    for key in ('procurement_method', 'procurement_type', 'buyer', 'title', 'closing_date'):
        if not primary.get(key):
            warnings.append(f'Missing primary field: {key}')
    # closing date should equal the Data Sheet submission deadline
    dl = data_sheet.get('submission_deadline')
    if dl and primary.get('closing_date') and dl[:16] != primary['closing_date'][:16]:
        warnings.append(f'Data Sheet deadline {dl} differs from e-Quotation Closing {primary["closing_date"]}')
    if data_sheet.get('purchaser') and primary.get('buyer') and \
            norm_key(data_sheet['purchaser']) != norm_key(primary['buyer']):
        warnings.append('Data Sheet purchaser differs from Procurement Entity')
    if any(p['needs_ocr_review'] for d in docs for p in d['pages']):
        warnings.append('At least one PDF page has little extractable text; check for scans')
    if price_meta['vat_rate_percent'] is None:
        info.append('VAT rate not found in price schedule')

    comparison, portal_attachments = compare_with_scraped(folder, ref, primary, schedule_items, warnings, info)
    present = {d['filename'] for d in docs}
    if portal_attachments:
        info.append(f'Portal lists downloadable documents that are not in the folder: '
                    f'{", ".join(portal_attachments)} (folder has {len(present)} PDF(s))')

    result = {
        'ref_no': ref,
        'extraction_method': EXTRACTION_METHOD,
        'primary_details': primary,
        'data_sheet': data_sheet,
        'price_schedule': price_meta,
        'pdf_generated_at': pdf_generated_at,
        'item_count': len(schedule_items),
        'technical_item_count': len(spec_items),
        'annexure_item_count': len(annex),
        'items': schedule_items,
        'source_comparison': comparison,
        'portal_attachments_listed': portal_attachments,
        'documents': [{
            'filename': d['filename'], 'role': d['role'], 'page_count': len(d['pages']),
            'pages_needing_ocr_review': [p['page_number'] for p in d['pages'] if p['needs_ocr_review']],
        } for d in docs],
        'warnings': warnings,
        'info': info,
        'needs_review': bool(warnings),
    }
    (folder / f'{ref}_pdf_data_v4.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    if WRITE_RAW_PAGES:
        raw = [{'filename': d['filename'], 'pages': [
            {'page_number': p['page_number'], 'text': p['text']} for p in d['pages']]} for d in docs]
        (folder / f'{ref}_raw_pages.json').write_text(
            json.dumps(raw, ensure_ascii=False, indent=1), encoding='utf-8')

    return {'ref_no': ref, 'status': 'REVIEW' if warnings else 'EXTRACTED',
            'pages': len(pages), 'pdfs': len(pdfs), 'items': len(schedule_items),
            'technical_items': len(spec_items), 'annexure_items': len(annex),
            'warnings': ' | '.join(warnings), 'info': ' | '.join(info)}


# --------------------------------------------------------------------------- #
# Batch runner
# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description='Extract procurement PDFs to JSON')
    ap.add_argument('--limit', type=int, default=None, help='process only the first N folders')
    ap.add_argument('--only', nargs='*', help='process only these reference numbers')
    ap.add_argument('--contracts', type=Path, default=CONTRACTS, help='contracts folder')
    args = ap.parse_args()

    folders = sorted(p for p in args.contracts.iterdir()
                     if p.is_dir() and re.fullmatch(r'\d{8,}', p.name))
    if args.only:
        folders = [f for f in folders if f.name in set(args.only)]
    if args.limit:
        folders = folders[:args.limit]
    print(f'Processing {len(folders)} procurement folders...')

    report = []
    for folder in folders:
        try:
            r = extract_one(folder)
        except Exception as e:  # keep going; record the failure
            r = {'ref_no': folder.name, 'status': 'ERROR', 'pages': 0, 'pdfs': 0, 'items': 0,
                 'technical_items': 0, 'annexure_items': 0,
                 'warnings': f'{type(e).__name__}: {e}', 'info': ''}
            traceback.print_exc()
        report.append(r)
        n_warn = len(r['warnings'].split(' | ')) if r['warnings'] else 0
        print(f'{r["ref_no"]}: {r["status"]} | {r["items"]} schedule | {r["technical_items"]} tech | '
              f'{r["annexure_items"]} annexure | {n_warn} warning(s) {r["warnings"][:70]}')

    order = {'ERROR': 0, 'REVIEW': 1, 'EXTRACTED': 2}
    report.sort(key=lambda r: (order.get(r['status'], 3), r['ref_no']))
    path = ROOT / 'pdf_to_json_report_v4.csv'
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=['ref_no', 'status', 'pages', 'pdfs', 'items',
                                          'technical_items', 'annexure_items', 'warnings', 'info'])
        w.writeheader()
        w.writerows(report)
    counts = {s: sum(r['status'] == s for r in report) for s in order}
    print(f'Summary: {counts}')
    # which kinds of warnings are most common (item numbers and values stripped)
    kinds = {}
    for r in report:
        for w in filter(None, r['warnings'].split(' | ')):
            kind = re.sub(r'Item \d+', 'Item N', w.split(' (')[0].split(':  ')[0])
            kind = re.sub(r'\d+', 'N', kind)[:70]
            kinds.setdefault(kind, set()).add(r['ref_no'])
    print('Warning types (number of folders affected):')
    for kind, refs in sorted(kinds.items(), key=lambda kv: -len(kv[1])):
        print(f'  {len(refs):3d}  {kind}')
    print('Report:', path)


if __name__ == '__main__':
    main()
