"""Turn the raw SEC filings in data/raw into clean, labeled text sections.

Usage: python src/ingest/parse_filings.py

Reads data/raw/<ticker>/*.htm and writes data/processed/<ticker>/*.json, one file
per filing. Each file is a list of sections, and every section names its source.
Repeated page headers and page numbers are left in the text.
"""

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"

# "Item 7." or "Item 1A. Risk Factors", but not "Item 7 of this report says".
ITEM = re.compile(r"item\s*(\d{1,2}[A-C]?)\s*(?:[.:|\u2013\u2014-]|$)", re.I)
ITEM_8K = re.compile(r"item\s*(\d\.\d\d)\b", re.I)
PART = re.compile(r"part\s+(I{1,3}|IV)\b", re.I)
MAX_HEADING_CHARS = 250
MAX_PART_CHARS = 60

# JPM puts its real MD&A and financial statements in an annual report after the
# last Item. Each entry: how its contents line starts, Item number, section name.
ANNUAL_REPORT = [
    ("three-year summary", None, "Financial highlights (annual report section)"),
    (
        "introduction",
        "7",
        "Item 7. Management's Discussion and Analysis (annual report section)",
    ),
    (
        "management's report on internal control",
        "8",
        "Item 8. Financial Statements (annual report section)",
    ),
    ("distribution of assets", None, "Supplementary information (annual report section)"),
    ("glossary of terms", None, "Glossary (annual report section)"),
]

# JPM's 10-Q lists these under Item 1, but they are not financial statements.
QUARTERLY_EXTRAS = [
    ("consolidated average balance sheets", None, "Supplementary information"),
    ("glossary of terms", None, "Glossary"),
]

# Parts that follow the last Item and do not belong to it: heading, section name.
AFTER_LAST_ITEM = [
    (re.compile(r"table of contents$", re.I), "Contents (annual report section)"),
    (re.compile(r"signatures?$", re.I), "Signatures"),
    (re.compile(r"schedule I\s*[\u2013\u2014-]", re.I), "Financial Statement Schedules"),
]

# (part, item) pairs that must exist. The part is blank for a 10-K, because its
# Item numbers never repeat.
KEY_SECTIONS = {
    "10-K": [("", "1"), ("", "1A"), ("", "7"), ("", "8")],
    "10-Q": [("I", "1"), ("I", "2"), ("II", "1A")],
}
# Risk Factors in a 10-Q are often one sentence, so their length is not checked.
MAY_BE_SHORT = {("II", "1A")}
MIN_KEY_CHARS = 5_000
MAX_SHARE = 0.70
# A section that opens with "None." should end soon after.
SAYS_NONE = re.compile(r"(none|not applicable)\.?$", re.I)
MAX_NONE_CHARS = 500

# If more than this share of a filing comes before its first section, the split
# has missed something. The cover and contents are normally 1 to 3%.
MAX_UNSAVED_SHARE = 0.10
NOT_SPLIT = "Full filing (not split)"

BLOCK_TAGS = {
    "address", "blockquote", "body", "br", "center", "dd", "div", "dl", "dt",
    "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "ol", "p", "pre", "table", "ul",
}  # fmt: skip
VOID_TAGS = {"area", "base", "br", "col", "hr", "img", "input", "link", "meta", "wbr"}
HIDDEN_TAGS = {"head", "ix:header", "script", "style", "title"}
CELL_BREAK = "\x1f"


class TextExtractor(HTMLParser):
    """Collect visible text as lines, with one line per table row.

    links[i] holds the internal link targets on line i, and anchors maps an
    element id to the line it points at.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines = []
        self.links = []
        self.anchors = {}
        self._text = []
        self._line_links = []
        self._open = []  # (tag, is_hidden) for each open element
        self._hidden = 0
        self._cells = 0

    def _end_line(self):
        cells = "".join(self._text).replace("\u200b", "").split(CELL_BREAK)
        cells = [" ".join(cell.split()) for cell in cells]
        line = " | ".join(cell for cell in cells if cell)
        # Filings put "$", ")" and "%" in their own cells. Rejoin them.
        line = re.sub(r"\$ \| (?=[\d(\u2013\u2014-])", "$", line)
        line = re.sub(r" \| (?=[)%])", "", line)
        self._text = []
        if line:
            self.lines.append(line)
            self.links.append(self._line_links)
            self._line_links = []

    def _break(self, tag):
        if tag == "tr" or (tag in BLOCK_TAGS and not self._cells):
            self._end_line()
        elif tag in BLOCK_TAGS:
            self._text.append(" ")

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if not self._hidden:
            self._break(tag)
            if tag in ("td", "th"):
                self._text.append(CELL_BREAK)
            if attrs.get("id"):
                self.anchors[attrs["id"]] = len(self.lines)
            if tag == "a" and (attrs.get("href") or "").startswith("#"):
                self._line_links.append(attrs["href"][1:])
        if tag in VOID_TAGS:
            return
        style = (attrs.get("style") or "").replace(" ", "").lower()
        hidden = tag in HIDDEN_TAGS or "display:none" in style
        self._open.append((tag, hidden))
        self._hidden += hidden
        self._cells += tag in ("td", "th")

    def handle_endtag(self, tag):
        if tag in VOID_TAGS or not any(tag == name for name, _ in self._open):
            return
        while True:
            name, hidden = self._open.pop()
            self._hidden -= hidden
            self._cells -= name in ("td", "th")
            if name == tag:
                break
        if not self._hidden:
            self._break(tag)

    def handle_data(self, data):
        if not self._hidden:
            self._text.append(data)

    def close(self):
        super().close()
        self._end_line()


def read_document(path):
    document = TextExtractor()
    document.feed(path.read_text(encoding="utf-8", errors="replace"))
    document.close()
    return document


def text_length(lines):
    return len("\n".join(lines))


def item_title(line):
    """Return the words after "Item 7.", without a trailing page number."""
    title = ITEM.sub("", line, count=1)
    title = re.sub(r"\|\s*\d+\s*$", "", title)
    return title.replace(" | ", " ").strip(" .:|\u2013\u2014-")


def find_items(document, form):
    """Return sections that start at Item headings, in document order.

    Contents entries contain a link, or come just before one. They are not
    headings, but they show where an Item starts if it has no heading.
    """
    lines, links = document.lines, document.links
    headings = {}
    contents = {}
    current_entry = None
    part = "I" if form == "10-Q" else ""
    part_is_from_contents = False

    for index, line in enumerate(lines):
        part_match = PART.match(line) if len(line) <= MAX_PART_CHARS else None
        if part_match:
            current_entry = None
            if form == "10-Q":
                part = part_match[1].upper()
                part_is_from_contents = False

        item_match = ITEM.match(line) if len(line) <= MAX_HEADING_CHARS else None
        if item_match:
            next_links = links[index + 1] if index + 1 < len(links) else []
            in_contents = bool(links[index] or next_links)
            if form == "10-Q" and not in_contents and part_is_from_contents:
                # The contents end in Part II, but the body starts again at Part I,
                # sometimes without a "Part I" heading.
                part = "I"
            part_is_from_contents = in_contents
            key = (part, item_match[1].upper())
            if in_contents:
                title = item_title(line) or item_title(lines[index + 1])
                entry = {"title": title, "targets": []}
                current_entry = contents.setdefault(key, entry)
            else:
                current_entry = None
                # Later repeats, such as "Item 15. (b)", stay in the same section.
                headings.setdefault(key, index)

        if current_entry:
            targets = [document.anchors.get(link, -1) for link in links[index]]
            current_entry["targets"] += [t for t in targets if t > index]

    sections = []
    for key in headings.keys() | contents.keys():
        entry = contents.get(key, {"title": "", "targets": []})
        if key in headings:
            start = headings[key]
            title = item_title(lines[start]) or entry["title"]
        elif entry["targets"]:
            start = min(entry["targets"])
            title = entry["title"]
        else:
            continue
        name = f"Item {key[1]}. {title}".strip()
        if key[0]:
            name = f"Part {key[0]}, {name}"
        sections.append(
            {"key": key, "name": name, "start": start, "has_heading": key in headings}
        )
    return sorted(sections, key=lambda section: section["start"])


def find_linked_sections(document, wanted, after):
    """Return the wanted sections that a contents page after line `after` links to."""
    sections = []
    for prefix, item, name in wanted:
        for index in range(after + 1, len(document.lines)):
            line = document.lines[index].lower().replace("\u2019", "'")
            targets = [document.anchors.get(link, -1) for link in document.links[index]]
            targets = [target for target in targets if target > index]
            if line.startswith(prefix) and targets:
                key = ("", item) if item else None
                start = min(targets)
                sections.append(
                    {"key": key, "name": name, "start": start, "has_heading": False}
                )
                break
    return sections


def find_after_last_item(document, after):
    """Return parts such as the signature page that follow the last Item."""
    sections = []
    for pattern, name in AFTER_LAST_ITEM:
        for index in range(after + 1, len(document.lines)):
            if pattern.match(document.lines[index]):
                sections.append(
                    {"key": None, "name": name, "start": index, "has_heading": False}
                )
                break
    return sections


def split_filing(document, form):
    """Return the filing's sections, each with its lines."""
    if form == "8-K":
        matches = [ITEM_8K.match(line) for line in document.lines]
        items = list(dict.fromkeys(match[1] for match in matches if match))
        name = f"Full filing (Items {', '.join(items)})" if items else "Full filing"
        return [{"key": None, "name": name, "start": 0, "lines": document.lines}]

    sections = find_items(document, form)
    if sections:
        last_item = sections[-1]["start"]
        if form == "10-K":
            sections += find_linked_sections(document, ANNUAL_REPORT, last_item)
        else:
            sections += find_linked_sections(document, QUARTERLY_EXTRAS, -1)
        sections += find_after_last_item(document, last_item)
        sections.sort(key=lambda section: section["start"])
    ends = [section["start"] for section in sections[1:]] + [len(document.lines)]
    for section, end in zip(sections, ends):
        section["lines"] = document.lines[section["start"] : end]
    return sections


def why_not_split(document, sections, form):
    """Return why a split cannot be trusted, or "" if it can."""
    if form == "8-K":
        return ""
    if not any(section["key"] in KEY_SECTIONS[form] for section in sections):
        return "none of its key sections were found"
    unsaved = text_length(document.lines[: sections[0]["start"]])
    share = unsaved / text_length(document.lines)
    if share > MAX_UNSAVED_SHARE:
        return f"{share:.0%} of its text comes before the first section found"
    return ""


def item_order(key):
    part, item = key
    number = re.match(r"\d+", item)[0]
    return part, int(number), item


def check_sections(sections, form, total_chars):
    """Return a list of plain warnings about anything that looks wrong."""
    warnings = []
    if form == "8-K":
        if sections[0]["name"] == "Full filing":
            warnings.append("no Item headings found in this 8-K")
        if not sections[0]["lines"]:
            warnings.append("no text found")
        return warnings

    for key in KEY_SECTIONS[form]:
        label = f"Part {key[0]}, Item {key[1]}" if key[0] else f"Item {key[1]}"
        if key[1] == "1A":
            label += " (Risk Factors)"
        matches = [section for section in sections if section["key"] == key]
        size = sum(text_length(section["lines"]) for section in matches)
        if not matches:
            warnings.append(f"{label} was not found")
        elif size < MIN_KEY_CHARS and key not in MAY_BE_SHORT:
            warnings.append(f"{label} has only {size:,} characters; it may be incomplete")

    for section in sections:
        size = text_length(section["lines"])
        says_none = any(SAYS_NONE.match(line) for line in section["lines"][1:2])
        if not size:
            warnings.append(f"{section['name']} is empty")
        elif says_none and size > MAX_NONE_CHARS:
            warnings.append(
                f"{section['name']} says it has no content but has {size:,} characters; "
                "it may include text that belongs elsewhere"
            )
        elif size > MAX_SHARE * total_chars:
            share = size / total_chars
            warnings.append(
                f"{section['name']} holds {share:.0%} of the filing; "
                "other sections may be hidden inside it"
            )

    # Sections placed by a contents link may be out of order (JPM's 10-Q is).
    keys = [section["key"] for section in sections if section["has_heading"]]
    if keys != sorted(keys, key=item_order):
        warnings.append("Item headings are out of order")
    return warnings


def read_source_url(path):
    """Return the EDGAR URL that fetch_filings.py saved, or "" if there is none."""
    details = path.with_suffix(".meta.json")
    if not details.exists():
        return ""
    return json.loads(details.read_text(encoding="utf-8")).get("source_url", "")


def save_sections(path, ticker, form, filing_date, source_url, sections):
    records = [
        {
            "ticker": ticker,
            "form_type": form,
            "filing_date": filing_date,
            "section_name": section["name"],
            "source_file": path.name,
            "source_url": source_url,
            "text": "\n".join(section["lines"]),
        }
        for section in sections
    ]
    output = PROCESSED_DIR / ticker / f"{path.stem}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    # Write under a temporary name so a failed run never leaves half a file.
    partial = output.with_name(output.name + ".part")
    partial.write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    partial.replace(output)
    return output


def parse_filing(path):
    """Parse one filing, print its table, and return the number of warnings."""
    ticker = path.parent.name
    print(f"\n{ticker} {path.name}")
    form, _, rest = path.stem.partition("_")
    filing_date = rest.partition("_")[0]
    if form not in ("10-K", "10-Q", "8-K") or not filing_date:
        print("  WARNING: skipped, because the file name has no known form and date")
        return 1

    document = read_document(path)
    sections = split_filing(document, form)
    total_chars = text_length(document.lines)
    problem = why_not_split(document, sections, form)
    if problem:
        sections = [
            {"key": None, "name": NOT_SPLIT, "start": 0, "lines": document.lines}
        ]
        warnings = [f"could not split this filing: {problem}. Kept it as one section"]
        if not total_chars:
            warnings.append("no text found")
    else:
        warnings = check_sections(sections, form, total_chars)

    source_url = read_source_url(path)
    if not source_url:
        warnings.append("no EDGAR URL saved; run src/ingest/fetch_filings.py again")

    print(f"  {'Section':<90} {'Characters':>10}")
    for section in sections:
        name = section["name"]
        name = name if len(name) <= 90 else name[:87] + "..."
        print(f"  {name:<90} {text_length(section['lines']):>10,}")
    first = sections[0]["start"]
    if first:
        label = "(not saved: cover and contents)"
        print(f"  {label:<90} {text_length(document.lines[:first]):>10,}")

    for warning in warnings:
        print(f"  WARNING: {warning}")
    output = save_sections(path, ticker, form, filing_date, source_url, sections)
    print(f"  Saved: {output.relative_to(ROOT)}")
    return len(warnings)


def main():
    # Avoid a crash if the terminal cannot show a character such as a curly quote.
    sys.stdout.reconfigure(errors="replace")
    paths = sorted(RAW_DIR.glob("*/*.htm"))
    if not paths:
        sys.exit(f"No filings in {RAW_DIR}. Run src/ingest/fetch_filings.py first.")
    warning_count = sum(parse_filing(path) for path in paths)
    print(f"\n{len(paths)} filings parsed, {warning_count} warnings")


if __name__ == "__main__":
    main()
