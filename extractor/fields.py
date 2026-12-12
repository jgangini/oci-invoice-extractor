"""Declarative label matching. Templates supply literals, never executable patterns."""
import datetime
import re
import unicodedata
from decimal import Decimal, InvalidOperation

from .ocr_layout import INVOICE_TITLE, layout_candidates, nearby_values

AMOUNT = r"\d+(?:\.\d{3})*(?:,\d{1,2})?"
OCR_TOTAL = re.compile(rf"TOTAL\s*((?:COP|USD|\$)\s*{AMOUNT})", re.I)
OCR_TOTAL_DAMAGED = re.compile(r"TOTA[L1]\s*S\s*(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?)", re.I)
LABEL_DELIMITER = re.compile(r"\s*[:#=]\s*")
LABEL_LINE = re.compile(r"^[^\W\d_][^:#=]{0,79}[:#=]")


def fold(value):
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold())
                   if not unicodedata.combining(c))


def normalize(kind, value):
    if kind == "string":
        return value
    if kind in ("year", "date"):
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                date = datetime.datetime.strptime(value, fmt).date()
                return str(date.year) if kind == "year" else date.isoformat()
            except ValueError:
                continue
        raise ValueError("invalid_date")
    if kind == "currency":
        match = re.fullmatch(rf"\s*(COP|USD|\$)?\s*({AMOUNT})\s*", value, re.I)
        if not match:
            raise ValueError("invalid_amount")
        digits = match[2].split(",")[0].replace(".", "").lstrip("0")
        if len(digits) > 30:
            raise ValueError("invalid_amount")
        amount = Decimal(match[2].replace(".", "").replace(",", "."))
        return format(amount, "f")
    raise ValueError("invalid_type")


def provider_nits(header, normalized, cells):
    """Accept an issuer NIT only under a distinct issuer and receiver header."""
    if len(header) != 2 or not all(normalized):
        return
    roles = [value.split()[0] for value in normalized]
    for col, role in enumerate(roles):
        if role not in ("prestador", "emisor") or roles[1 - col] not in ("pagador", "receptor", "adquirente"):
            continue
        for row in cells:
            if len(row) != 2:
                break
            nit = re.fullmatch(r"NIT\s*[:#]?\s+([0-9][\d.-]*(?:-[\dA-Za-z])?)", row[col], re.I)
            if nit:
                yield "nit del prestador", nit[1], f"{header[col]} / {row[col]}"


def service_descriptions(rows):
    for row in rows:
        if len(row) != 5 or not row[0].isdigit() or not row[2].isdigit():
            break
        yield row[1]


def table_candidates(rows):
    """Use column roles only when the header and complete rows agree."""
    for pos, row in enumerate(rows):
        headers = [fold(value) for value in row]
        yield from provider_nits(row, headers, rows[pos + 1:pos + 4])
        if headers == ["codigo", "servicio", "cant.", "unitario", "total"]:
            services = list(service_descriptions(rows[pos + 1:]))
            if services:
                yield "descripcion de servicios", "; ".join(services), f"{row[1]} / {services[0]}"


def label_key(value, method):
    words = fold(value.rstrip().rstrip(":#=").strip()).split()
    return ("" if method == "ocr" else " ").join(words)


def next_cells(rows, row_index, column, is_boundary):
    row = rows[row_index]
    if column + 1 < len(row):
        yield row[column + 1]
    if row_index + 1 < len(rows):
        below = rows[row_index + 1]
        if len(below) == len(row) and all(is_boundary(s) for s in row):
            yield below[column]


def credible_neighbors(neighbors, value_type, is_boundary):
    invalid = None
    matched = False
    for value, evidence, box in neighbors:
        if not value or len(value) > 2000 or is_boundary(value):
            continue
        try:
            normalize(value_type, value)
        except (ValueError, InvalidOperation):
            if invalid is None:
                invalid = value, evidence, box
        else:
            matched = True
            yield value, evidence, box
    if not matched and invalid:
        yield invalid


def candidates(pages, field, known_labels):
    value_type = field.get("format", field["type"])
    for number, method, rows, structured, geometry in pages:
        key = lambda value: label_key(value, method)
        keys = {key(s) for s in field["labels"]}
        boundaries = {key(s) for s in known_labels}

        def is_boundary(value):
            return key(value) in boundaries or LABEL_LINE.match(value) is not None

        for label, value, evidence, box in structured:
            if key(label) in keys and len(value) <= 2000:
                yield value, number, method, evidence[:250], box
        if geometry is not None:
            for adjacent in nearby_values(
                geometry, lambda text: key(text) in keys and key(text) != key(INVOICE_TITLE), fold
            ):
                for value, evidence, box in credible_neighbors(
                    ((value, value, box) for value, box in adjacent), value_type, is_boundary
                ):
                    yield value, number, method, evidence[:250], box
        for index, row in enumerate(rows):
            for column, line in enumerate(row):
                line_key = key(line)
                if method == "ocr" and line_key == key(INVOICE_TITLE):
                    continue
                if method == "ocr" and field["type"] == "currency" and "total" in keys:
                    total = OCR_TOTAL.fullmatch(line) or OCR_TOTAL_DAMAGED.fullmatch(line)
                    if total:
                        yield total[1], number, method, line[:250], None
                        continue
                    if line_key == "total" and not line.endswith(":"):
                        continue
                parts = LABEL_DELIMITER.split(line, maxsplit=1)
                if len(parts) == 2 and parts[1] and key(parts[0]) in keys:
                    if len(parts[1]) <= 2000 and not is_boundary(parts[1]):
                        yield parts[1], number, method, line[:250], None
                    continue
                if line_key in keys and geometry is None:
                    adjacent = next_cells(rows, index, column, is_boundary)
                    for value, evidence, box in credible_neighbors(
                        ((value, line, None) for value in adjacent), value_type, is_boundary
                    ):
                        yield value, number, method, evidence[:250], box


def page_lines(number, method, text, ocr_page=None):
    rows = [[cell.strip() for cell in row.split("\t")] if row.strip() else []
            for row in text.splitlines()]
    structured = [(label, value, evidence, None)
                  for label, value, evidence in table_candidates([row for row in rows if row])]
    if ocr_page is not None:
        structured.extend(layout_candidates(ocr_page, fold))
    return number, method, rows, structured, ocr_page


def extract(pages, template, ocr_pages=None):
    lines = [page_lines(n, method, text, ocr_pages.get(n) if ocr_pages is not None else None)
             for n, method, text in pages]
    known_labels = {label for field in template["fields"] for label in field["labels"]}
    known_labels.update(field["label"] for field in template["fields"] if field.get("label"))
    results = []
    for field in template["fields"]:
        found = {}
        for value, number, method, evidence, box in candidates(lines, field, known_labels):
            found.setdefault(value, (number, method, evidence, box))
        result = {"key": field["key"], "status": "absent"}
        if len(found) > 1:
            result["status"] = "ambiguous"
        elif found:
            value, (number, method, evidence, box) = next(iter(found.items()))
            result.update(original=value, page=number, method=method, evidence=evidence)
            if box:
                result.update(anchor_text=evidence, box=box)
            try:
                result["normalized"] = normalize(field.get("format", field["type"]), value)
                result["status"] = "found"
                if field["type"] == "currency":
                    currency = re.match(r"(?i)^(COP|USD)", value)
                    result["currency"] = currency[1].upper() if currency else field.get("currency")
            except (ValueError, InvalidOperation):
                result["status"] = "invalid"
        results.append(result)
    return results
