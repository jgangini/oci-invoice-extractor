import io
import unittest
from unittest.mock import patch
import zipfile

from extractor import documents
from extractor.fields import extract


def field(key, kind, label):
    return {"key": key, "type": kind, "labels": [label]}


class FieldTests(unittest.TestCase):
    def test_conflicting_identifiers_are_not_committed(self):
        pages = [(1, "native", "Factura No.: A-01"), (2, "native", "Factura No.: B-02")]
        result, = extract(pages, {"fields": [field("number", "string", "Factura No.")]})
        self.assertEqual(result["status"], "ambiguous")
        self.assertNotIn("normalized", result)

    def test_context_dates_currency_and_explicit_nulls(self):
        template = {"fields": [field("issued", "date", "Fecha de emisión"),
                               field("total", "currency", "TOTAL:"),
                               field("patient", "string", "Paciente")]}
        results = {v["key"]: v for v in extract([(1, "native",
            "Fecha de emisión: 31/02/2025\nSubtotal: 7.000\nTOTAL:\nCOP 8.000,50")], template)}
        self.assertEqual(results["issued"]["status"], "invalid")
        self.assertEqual(results["total"]["normalized"], "8000.50")
        self.assertEqual(results["total"]["currency"], "COP")
        self.assertEqual(results["patient"]["status"], "absent")

    def test_only_aligned_issuer_column_can_supply_nit(self):
        template = {"fields": [field("nit", "string", "NIT del prestador")]}
        page = "PRESTADOR\tPAGADOR\nSin identificación\tNIT 987-6"
        result, = extract([(1, "native", page)], template)
        self.assertEqual(result["status"], "absent")

    def test_ocr_total_requires_an_inline_currency_amount_or_explicit_delimiter(self):
        template = {"fields": [field("total", "currency", "TOTAL:")]}
        template["fields"][0]["labels"].append("Total")
        text = "Total\n890200\n$44.000\nSUBTOTAL$630.000\nTOTAL$644.000"
        result, = extract([(1, "ocr", text)], template)
        self.assertEqual(result["normalized"], "644000")
        self.assertEqual(result["evidence"], "TOTAL$644.000")
        result, = extract([(1, "ocr", text.rsplit("\n", 1)[0])], template)
        self.assertEqual(result["status"], "absent")
        for text, expected in [("TOTALS 832.000", "832000"), ("TOTA1S204.000", "204000")]:
            with self.subTest(text=text):
                result, = extract([(1, "ocr", text)], template)
                self.assertEqual(result["normalized"], expected)
                self.assertEqual(result["evidence"], text)
        result, = extract([(1, "ocr", "TOTALS 890200\nSUBTOTALS 123.000")], template)
        self.assertEqual(result["status"], "absent")

    def test_labels_are_literal_and_next_field_is_not_a_value(self):
        template = {"fields": [field("pattern", "string", "Paciente.*"), field("p", "string", "Paciente")]}
        results = extract([(1, "native", "Paciente:\nFecha de emisión: 29/08/2024")], template)
        self.assertEqual([row["status"] for row in results], ["absent", "absent"])

    def test_native_values_to_the_right_or_below_respect_cells(self):
        template = {"fields": [field("issued", "date", "Fecha de emisión"),
                               field("patient", "string", "Paciente")]}
        cases = [
            ("Fecha de emisión:\t29/08/2024\nPaciente:\tNombre de prueba", ("2024-08-29", "Nombre de prueba")),
            ("Fecha de emisión\tPaciente\n29/08/2024\tNombre de prueba", ("2024-08-29", "Nombre de prueba")),
            ("Fecha de emisión\tPaciente\n\tNombre de prueba", (None, "Nombre de prueba")),
            ("Fecha de emisión\nPaciente\n\nNombre de prueba", (None, None)),
        ]
        for text, normalized in cases:
            with self.subTest(text=text):
                result = extract([(1, "native", text)], template)
                self.assertEqual(tuple(item.get("normalized") for item in result), normalized)

    def test_ocr_matches_the_value_position_regardless_of_fragment_order(self):
        template = {"fields": [field("total", "currency", "Importe"),
                               field("patient", "string", "Paciente")]}
        fragments = [
            ("COP 16.000", [.33, .12, .47, .15]),
            ("Nombre de prueba", [.11, .30, .30, .34]),
            ("Importe:", [.10, .12, .29, .15]),
            ("Paciente", [.10, .25, .26, .28]),
        ]
        result = extract([(1, "ocr", "\n".join(text for text, _ in fragments))],
                         template, {1: (len(fragments), fragments)})
        self.assertEqual([item["normalized"] for item in result], ["16000", "Nombre de prueba"])
        self.assertEqual([item["box"] for item in result], [fragments[0][1], fragments[1][1]])

    def test_ocr_does_not_use_the_value_from_the_nearest_other_label(self):
        template = {"fields": [field("issuer", "string", "Emisor"),
                               field("patient", "string", "Paciente")]}
        fragments = [
            ("Emisor", [.10, .12, .20, .16]),
            ("Paciente", [.24, .12, .36, .16]),
            ("Nombre de prueba", [.40, .12, .55, .16]),
            ("Texto de otra columna", [.51, .18, .70, .21]),
        ]
        result = extract([(1, "ocr", "\n".join(text for text, _ in fragments))],
                         template, {1: (len(fragments), fragments)})
        self.assertEqual(result[0]["status"], "absent")
        self.assertEqual(result[1]["normalized"], "Nombre de prueba")

    def test_ocr_does_not_fall_back_to_flat_order_when_geometry_is_wrong_or_truncated(self):
        template = {"fields": [field("patient", "string", "Paciente")]}
        fragments = [
            ("Paciente:", [.10, .12, .20, .15]),
            ("Texto de otra columna", [.51, .17, .70, .20]),
            ("Nombre de prueba", [.11, .18, .30, .22]),
        ]
        text = "Paciente:\nTexto de otra columna"
        for decoration in ((2, fragments[:2]), (4, fragments)):
            with self.subTest(geometry=decoration):
                result, = extract([(1, "ocr", text)], template, {1: decoration})
                self.assertEqual(result["status"], "absent")

    def test_ocr_prefers_a_valid_value_below_over_invalid_text_to_the_right(self):
        template = {"fields": [field("issued", "date", "Fecha de emisión")]}
        fragments = [
            ("Fecha de emisión", [.10, .12, .25, .15]),
            ("Texto", [.27, .12, .30, .15]),
            ("29/08/2024", [.10, .17, .20, .20]),
        ]
        result, = extract([(1, "ocr", "Fecha de emisión\nTexto\n29/08/2024")],
                          template, {1: (len(fragments), fragments)})
        self.assertEqual(result["normalized"], "2024-08-29")

    def test_ocr_returns_distinct_plausible_values_as_ambiguous(self):
        template = {"fields": [field("issued", "date", "Fecha de emisión")]}
        fragments = [
            ("Fecha de emisión", [.10, .12, .25, .15]),
            ("30/08/2024", [.27, .12, .37, .15]),
            ("29/08/2024", [.10, .17, .20, .20]),
        ]
        result, = extract([(1, "ocr", "Fecha de emisión\n30/08/2024\n29/08/2024")],
                          template, {1: (len(fragments), fragments)})
        self.assertEqual(result["status"], "ambiguous")
        self.assertNotIn("normalized", result)

    def test_ocr_table_total_is_not_an_invoice_total(self):
        template = {"fields": [field("total", "currency", "Total")]}
        fragments = [
            ("Unitario", [.55, .12, .64, .15]),
            ("Total", [.72, .12, .80, .15]),
            ("COP 1.020", [.72, .17, .80, .20]),
        ]
        result, = extract([(1, "ocr", "Unitario\nTotal\nCOP 1.020")],
                          template, {1: (len(fragments), fragments)})
        self.assertEqual(result["status"], "absent")


class InputLimits(unittest.TestCase):
    def test_oversize_archive_and_member(self):
        with patch.object(documents, "MAX_ZIP", 2), self.assertRaisesRegex(ValueError, "archive_limit"):
            documents.read_archive(b"123")
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as archive:
            archive.writestr("invoice.pdf", b"%PDF-larger")
        with documents.read_archive(blob.getvalue()) as archive, patch.object(documents, "MAX_PDF", 5):
            with self.assertRaisesRegex(ValueError, "invalid_pdf_member"):
                list(documents.pdf_members(archive))

    def test_archive_metadata_and_non_pdf_are_not_input(self):
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as archive:
            archive.writestr("index.csv", "not an invoice")
            archive.writestr("invoices/test.PDF", b"not a PDF")
        with documents.read_archive(blob.getvalue()) as archive:
            item, = documents.pdf_members(archive)
            with self.assertRaisesRegex(ValueError, "invalid_pdf"):
                list(documents.page_texts(archive.read(item)))

    def test_illegible_layer_is_not_counted_as_usable_text(self):
        self.assertFalse(documents.readable("(cid:45)" * 12))
        self.assertFalse(documents.readable("\ufffd" * 100))
        self.assertTrue(documents.readable("This native paragraph needs no OCR for absent fields."))
