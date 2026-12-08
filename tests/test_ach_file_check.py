import io
import json
import os
import unittest
from typing import Dict, List, Optional, Tuple

from ach_file_check.checks import routing_ok
from ach_file_check.cli import main
from ach_file_check.model import InputError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
Row = Dict[str, object]


def num(value: int, width: int) -> str:
    return str(value).zfill(width)


def put(line: str, first: int, last: int, text: str) -> str:
    """Replace positions first to last (1-based, inclusive) of a record."""
    return line[:first - 1] + text + line[last:]


def file_header(destination: str = "140000009", origin: str = "150000015") -> str:
    return ("101 " + destination + " " + origin + "261127" + "1200" + "A" + "094" + "10" + "1" + "TEST BANK".ljust(23) + "TEST CO".ljust(23) + "REF00001")


def batch_header(service: str, sec: str, number: int, odfi: str = "15000001", company: str = "9000000001") -> str:
    return "5" + service + "TEST CO".ljust(16) + " " * 20 + company + sec + "PAYMENT".ljust(10) + "261127" + "261128" + "   " + "1" + odfi + num(number, 7)


def entry(code: str, nine: str, cents: int, trace: str, indicator: str = "0") -> str:
    return "6" + code + nine + "000123456".ljust(17) + num(cents, 10) + "ID0001".ljust(15) + "SAMPLE NAME".ljust(22) + "  " + indicator + trace


def addenda(sequence: str, detail: str, kind: str = "05") -> str:
    return "7" + kind + "INVOICE 0001".ljust(80) + sequence + detail


def batch_control(service: str, count: int, hashed: int, debits: int, credits: int, number: int, odfi: str = "15000001", company: str = "9000000001") -> str:
    return "8" + service + num(count, 6) + num(hashed, 10) + num(debits, 12) + num(credits, 12) + company + " " * 19 + " " * 6 + odfi + num(number, 7)


def file_control(batches: int, blocks: int, count: int, hashed: int, debits: int, credits: int) -> str:
    return "9" + num(batches, 6) + num(blocks, 6) + num(count, 8) + num(hashed, 10) + num(debits, 12) + num(credits, 12) + " " * 39


def valid10() -> List[str]:
    """Two batches: PPD 200 with a credit (and one addenda) and a debit, then CCD 220 with one credit; no padding."""
    return [file_header(),
            batch_header("200", "PPD", 1),
            entry("22", "160000021", 12500, "150000010000001", "1"),
            addenda("0001", "0000001"),
            entry("27", "140000009", 4000, "150000010000002"),
            batch_control("200", 3, 30000002, 4000, 12500, 1),
            batch_header("220", "CCD", 2),
            entry("32", "199999996", 100000, "150000010000003"),
            batch_control("220", 1, 19999999, 0, 100000, 2),
            file_control(2, 1, 4, 50000001, 4000, 112500)]


def valid9() -> List[str]:
    """The same without the addenda, with one line of nines as padding."""
    lines = valid10()
    del lines[3]
    lines[2] = put(lines[2], 79, 79, "0")
    lines[4] = batch_control("200", 2, 30000002, 4000, 12500, 1)
    lines[8] = file_control(2, 1, 3, 50000001, 4000, 112500)
    return lines + ["9" * 94]


def text_of(lines: List[str], ending: str = chr(10)) -> str:
    return ending.join(lines) + ending


def run(text: str, extra: Optional[List[str]] = None) -> Tuple[int, List[Row], str]:
    """Run main on one in-memory file with --json; returns the exit code, the findings and stderr."""
    out, err = io.StringIO(), io.StringIO()
    code = main(["--json"] + (extra or []) + ["f.ach"], out, err, lambda path: text)
    data = json.loads(out.getvalue()) if out.getvalue() else [{"findings": []}]
    return code, data[0]["findings"], err.getvalue()


def check(lines: List[str], extra: Optional[List[str]] = None) -> Tuple[int, List[Row]]:
    code, rows, _ = run(text_of(lines), extra)
    return code, rows


def has(rows: List[Row], kind: str, severity: str, text: str, line: Optional[int] = None) -> bool:
    return any(r["check"] == kind and r["severity"] == severity and text in str(r["message"]) and (line is None or r["line"] == line) for r in rows)


def errors(rows: List[Row]) -> int:
    return sum(1 for r in rows if r["severity"] == "error")


class AchFileCheckTests(unittest.TestCase):
    def test_valid_10_line_file_is_clean(self) -> None:
        code, rows = check(valid10())
        self.assertEqual((code, rows), (0, []))

    def test_valid_10_control_fields_match_the_documented_values(self) -> None:
        lines = valid10()
        self.assertEqual(lines[5][10:20], "0030000002")
        self.assertEqual(lines[8][10:20], "0019999999")
        self.assertEqual(lines[9], "9000002000001" + "00000004" + "0050000001" + "000000004000" + "000000112500" + " " * 39)

    def test_nine_records_plus_a_fill_line_are_clean(self) -> None:
        code, rows = check(valid9())
        self.assertEqual((code, rows), (0, []))

    def test_missing_fill_line_depends_on_padding(self) -> None:
        lines = valid9()[:-1]
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "framing", "error", "9 lines, not a multiple of 10 (--padding required)"))
        self.assertEqual(check(lines, ["--padding", "optional"]), (0, []))

    def test_600_credits_overflow_the_hash_from_the_right(self) -> None:
        body = [entry("32", "199999996", 1, "15000001" + num(i, 7)) for i in range(1, 601)]
        lines = [file_header(), batch_header("220", "CCD", 1)] + body + [batch_control("220", 600, 1999999400, 0, 600, 1), file_control(1, 61, 600, 1999999400, 0, 600)]
        self.assertEqual(len(lines), 604)
        code, rows = check(lines + ["9" * 94] * 6)
        self.assertEqual((code, rows), (0, []))

    def test_hash_cut_from_the_left_fails(self) -> None:
        body = [entry("32", "199999996", 1, "15000001" + num(i, 7)) for i in range(1, 601)]
        lines = [file_header(), batch_header("220", "CCD", 1)] + body + [batch_control("220", 600, 1199999940, 0, 600, 1), file_control(1, 61, 600, 1999999400, 0, 600)]
        code, rows = check(lines + ["9" * 94] * 6)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "totals", "error", "batch 1 Batch Control entry hash is 1199999940, calculated 1999999400"))
        self.assertEqual(errors(rows), 1)

    def test_routing_check_digit_examples(self) -> None:
        self.assertTrue(routing_ok("076401251"))
        self.assertFalse(routing_ok("076401252"))
        self.assertIsNone(routing_ok("07640125"))
        self.assertIsNone(routing_ok("07640125x"))
        for good in ("140000009", "150000015", "160000021", "199999996"):
            self.assertTrue(routing_ok(good), good)

    def test_bad_check_digit_is_reported_and_still_counted(self) -> None:
        lines = valid10()
        lines[2] = put(lines[2], 12, 12, "0")
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "routing", "error", "160000020 fails the 3-7-1 check digit test", 3))
        self.assertEqual(errors(rows), 1)

    def test_non_digit_routing_number_is_reported(self) -> None:
        lines = valid10()
        lines[2] = put(lines[2], 4, 11, "1600000x")
        code, rows = check(lines)
        self.assertTrue(has(rows, "routing", "error", "is not 9 digits", 3))
        self.assertTrue(has(rows, "framing", "error", "RDFI (positions 4-11) is not numeric", 3))

    def test_file_header_destination_is_checked(self) -> None:
        lines = valid10()
        lines[0] = file_header(destination="140000008")
        code, rows = check(lines)
        self.assertTrue(has(rows, "routing", "error", "Immediate Destination 140000008 fails", 1))

    def test_destination_trailing_blank_is_not_stripped(self) -> None:
        lines = valid10()
        lines[0] = put(lines[0], 4, 13, "140000009 ")
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "routing", "error", "not a blank followed by 9 digits", 1))

    def test_origin_is_checked_only_with_the_flag(self) -> None:
        lines = valid10()
        lines[0] = file_header(origin="1234567890"[:9])
        self.assertEqual(check(lines), (0, []))
        code, rows = check(lines, ["--origin-is-routing"])
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "routing", "error", "Immediate Origin 123456789 fails"))

    def test_95_character_line_is_a_framing_error(self) -> None:
        lines = valid10()
        lines[2] = lines[2] + " "
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "framing", "error", "line is 95 characters, expected 94", 3))

    def test_multibyte_name_is_rejected_before_fields(self) -> None:
        lines = valid10()
        lines[2] = put(lines[2], 56, 56, "é")
        self.assertEqual(len(lines[2]), 94)
        self.assertEqual(len(lines[2].encode("utf-8")), 95)
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "framing", "error", "line is 95 bytes, expected 94 ASCII bytes", 3))

    def test_unknown_record_type(self) -> None:
        lines = valid10()
        lines[2] = "4" + lines[2][1:]
        code, rows = check(lines)
        self.assertTrue(has(rows, "framing", "error", "unknown record type", 3))

    def test_records_out_of_order(self) -> None:
        lines = valid10()
        lines[1], lines[2] = lines[2], lines[1]
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "framing", "error", "record type 6 after the File Header, expected 5", 2))

    def test_missing_file_control_and_batch_control(self) -> None:
        code, rows = check(valid10()[:-1])
        self.assertTrue(has(rows, "framing", "error", "the file ends without a File Control record (9)"))
        code, rows = check(valid10()[:7])
        self.assertTrue(has(rows, "framing", "error", "the file ends before the Batch Control record (8)"))

    def test_file_header_constants(self) -> None:
        lines = valid10()
        lines[0] = put(put(lines[0], 2, 3, "02"), 35, 37, "095")
        code, rows = check(lines)
        self.assertTrue(has(rows, "framing", "error", "priority code (positions 2-3) is '02', expected 01", 1))
        self.assertTrue(has(rows, "framing", "error", "record size (positions 35-37) is '095', expected 094", 1))

    def test_lines_after_the_padding_fail(self) -> None:
        lines = valid9() + ["9" * 94] * 0
        lines[-1] = "9" * 93 + "8"
        code, rows = check(lines)
        self.assertTrue(has(rows, "framing", "error", "not a padding line of 94 nines", 10))
        code, rows = check(valid10() + [lines[1]])
        self.assertTrue(has(rows, "framing", "error", "after the File Control record", 11))

    def test_block_count_is_checked(self) -> None:
        lines = valid10()
        lines[9] = file_control(2, 2, 4, 50000001, 4000, 112500)
        code, rows = check(lines)
        self.assertTrue(has(rows, "totals", "error", "File Control block count is 000002, calculated 000001", 10))

    def test_batch_control_count_of_2_instead_of_3(self) -> None:
        lines = valid10()
        lines[5] = batch_control("200", 2, 30000002, 4000, 12500, 1)
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "totals", "error", "batch 1 Batch Control entry/addenda count is 000002, calculated 000003", 6))

    def test_file_hash_of_50000002_fails(self) -> None:
        lines = valid10()
        lines[9] = file_control(2, 1, 4, 50000002, 4000, 112500)
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "totals", "error", "File Control entry hash is 0050000002, calculated 0050000001", 10))

    def test_debit_and_credit_totals_are_checked(self) -> None:
        lines = valid10()
        lines[5] = batch_control("200", 3, 30000002, 4001, 12501, 1)
        lines[9] = file_control(2, 1, 4, 50000001, 4000, 112501)
        code, rows = check(lines)
        self.assertTrue(has(rows, "totals", "error", "batch 1 Batch Control total debits is 000000004001, calculated 000000004000", 6))
        self.assertTrue(has(rows, "totals", "error", "batch 1 Batch Control total credits is 000000012501, calculated 000000012500", 6))
        self.assertTrue(has(rows, "totals", "error", "File Control total credits is 000000112501, calculated 000000112500", 10))

    def test_header_and_control_must_agree(self) -> None:
        lines = valid10()
        lines[5] = put(put(put(lines[5], 2, 4, "225"), 45, 54, "9000000002"), 88, 94, "0000009")
        code, rows = check(lines)
        self.assertTrue(has(rows, "totals", "error", "service class code '225' does not match the Batch Header '200'", 6))
        self.assertTrue(has(rows, "totals", "error", "company identification '9000000002' does not match", 6))
        self.assertTrue(has(rows, "totals", "error", "batch number '0000009' does not match", 6))
        lines = valid10()
        lines[8] = put(lines[8], 80, 87, "15000002")
        self.assertTrue(has(check(lines)[1], "totals", "error", "ODFI '15000002' does not match the Batch Header '15000001'", 9))

    def test_batch_numbers_must_ascend(self) -> None:
        lines = valid10()
        lines[6] = put(lines[6], 88, 94, "0000001")
        lines[8] = put(lines[8], 88, 94, "0000001")
        code, rows = check(lines)
        self.assertTrue(has(rows, "totals", "error", "batch number 1 does not ascend from 1", 7))

    def test_nonnumeric_batch_number_is_rejected(self) -> None:
        lines = valid10()
        lines[1] = put(lines[1], 88, 94, "ABCDEFG")
        lines[5] = put(lines[5], 88, 94, "ABCDEFG")
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "framing", "error", "batch 1 Batch Header batch number (positions 88-94) is not numeric", 2))

    def test_invalid_service_class_code_is_rejected(self) -> None:
        lines = valid10()
        lines[1] = put(lines[1], 2, 4, "999")
        lines[5] = put(lines[5], 2, 4, "999")
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "totals", "error", "batch 1 Batch Header service class code '999' is not 200, 220, or 225", 2))

    def test_service_class_limits_the_entry_types(self) -> None:
        lines = valid10()
        lines[7] = entry("27", "199999996", 100000, "150000010000003")
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "totals", "error", "a debit (27) in a credits-only batch (220)", 8))
        lines = valid10()
        lines[1] = batch_header("225", "PPD", 1)
        self.assertTrue(has(check(lines)[1], "totals", "error", "a credit (22) in a debits-only batch (225)", 3))

    def test_prenote_with_an_amount_is_a_warning(self) -> None:
        lines = valid10()
        lines[4] = entry("28", "140000009", 4000, "150000010000002")
        code, rows = check(lines)
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "totals", "warning", "prenote 28 has a nonzero amount", 5))

    def test_unknown_transaction_code_is_left_out_of_the_totals(self) -> None:
        lines = valid10()
        lines[4] = entry("29", "140000009", 4000, "150000010000002")
        lines[5] = batch_control("200", 3, 30000002, 0, 12500, 1)
        lines[9] = file_control(2, 1, 4, 50000001, 0, 112500)
        code, rows = check(lines)
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "totals", "warning", "transaction code 29 is not checked", 5))

    def test_repeated_trace_number_fails(self) -> None:
        lines = valid10()
        lines[4] = entry("27", "140000009", 4000, "150000010000001")
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "trace-addenda", "error", "trace number 150000010000001 repeats line 3", 5))

    def test_repeated_trace_in_another_batch_fails(self) -> None:
        lines = valid10()
        lines[7] = entry("32", "199999996", 100000, "150000010000001")
        self.assertTrue(has(check(lines)[1], "trace-addenda", "error", "repeats line 3", 8))

    def test_descending_traces_fail(self) -> None:
        lines = valid10()
        lines[2] = put(lines[2], 80, 94, "150000010000009")
        lines[3] = addenda("0001", "0000009")
        code, rows = check(lines)
        self.assertTrue(has(rows, "trace-addenda", "error", "trace number 150000010000002 is not greater than the previous 150000010000009", 5))

    def test_trace_must_start_with_the_odfi_and_be_15_digits(self) -> None:
        lines = valid10()
        lines[4] = entry("27", "140000009", 4000, "250000010000002")
        self.assertTrue(has(check(lines)[1], "trace-addenda", "error", "does not start with the batch ODFI 15000001", 5))
        lines[4] = entry("27", "140000009", 4000, "15000001000000x")
        self.assertTrue(has(check(lines)[1], "trace-addenda", "error", "is not 15 digits", 5))

    def test_addenda_indicator_must_match_the_addenda_records(self) -> None:
        lines = valid10()
        lines[2] = put(lines[2], 79, 79, "0")
        self.assertTrue(has(check(lines)[1], "trace-addenda", "error", "indicator is 0 but an addenda record follows", 3))
        lines = valid10()
        del lines[3]
        lines[4] = batch_control("200", 2, 30000002, 4000, 12500, 1)
        lines[8] = file_control(2, 1, 3, 50000001, 4000, 112500)
        code, rows = check(lines)
        self.assertTrue(has(rows, "trace-addenda", "error", "indicator is 1 but no addenda record follows", 3))
        lines[2] = put(lines[2], 79, 79, "x")
        self.assertTrue(has(check(lines)[1], "trace-addenda", "error", "addenda indicator 'x' is not 0 or 1", 3))

    def test_addenda_entry_sequence_0000009_fails(self) -> None:
        lines = valid10()
        lines[3] = addenda("0001", "0000009")
        code, rows = check(lines)
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "trace-addenda", "error", "entry detail sequence number 0000009 is not the last 7 digits", 4))

    def test_addenda_entry_sequence_of_zeros_is_valid(self) -> None:
        lines = valid10()
        lines[3] = addenda("0001", "0000000")
        self.assertEqual(check(lines), (0, []))

    def test_addenda_type_and_sequence(self) -> None:
        lines = valid10()
        lines[3] = addenda("0002", "0000001", "98")
        code, rows = check(lines)
        self.assertTrue(has(rows, "trace-addenda", "error", "addenda type code is '98', expected 05", 4))
        self.assertTrue(has(rows, "trace-addenda", "error", "addenda sequence number is 0002, expected 0001 for PPD", 4))

    def test_two_addenda_are_an_error_for_ppd_only(self) -> None:
        lines = valid10()
        lines.insert(4, addenda("0002", "0000001"))
        lines[6] = batch_control("200", 4, 30000002, 4000, 12500, 1)
        lines[10] = file_control(2, 2, 5, 50000001, 4000, 112500)
        code, rows = check(lines, ["--padding", "optional"])
        self.assertTrue(has(rows, "trace-addenda", "error", "more than one addenda record for SEC code PPD", 5))
        lines[1] = batch_header("200", "IAT", 1)
        self.assertFalse(has(check(lines, ["--padding", "optional"])[1], "trace-addenda", "error", "more than one"))

    def test_crlf_lines_and_a_missing_final_newline_are_accepted(self) -> None:
        text = text_of(valid10(), chr(13) + chr(10))
        self.assertEqual(run(text)[:2], (0, []))
        self.assertEqual(run(text_of(valid10()).rstrip(chr(10)))[:2], (0, []))

    def test_empty_file_exits_2(self) -> None:
        self.assertEqual(run(""), (2, [], "error: f.ach: the file is empty" + chr(10)))

    def test_too_many_lines_exit_2(self) -> None:
        code, rows, err = run((" " * 94 + chr(10)) * 20001)
        self.assertEqual((code, err), (2, "error: f.ach: the file has more than 20000 lines" + chr(10)))

    def test_unreadable_file_exits_2(self) -> None:
        out, err = io.StringIO(), io.StringIO()

        def reader(path: str) -> str:
            raise InputError("cannot read the file")

        self.assertEqual(main(["missing.ach"], out, err, reader), 2)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", "error: missing.ach: cannot read the file" + chr(10)))

    def test_usage_errors_exit_2(self) -> None:
        usage = "error: expected [--padding required|optional] [--origin-is-routing] [--json] FILE..." + chr(10)
        for argv in ([], ["--json"], ["--bogus", "f.ach"], ["--padding", "sometimes", "f.ach"], ["--padding"], ["--json", "--json", "f.ach"]):
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main(argv, out, err, lambda path: ""), 2)
            self.assertEqual((out.getvalue(), err.getvalue()), ("", usage), argv)

    def test_text_output_has_finding_lines_and_a_summary(self) -> None:
        lines = valid10()
        lines[2] = put(lines[2], 12, 12, "0")
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(main(["f.ach"], out, err, lambda path: text_of(lines)), 1)
        self.assertEqual(out.getvalue().split(chr(10))[:-1], ["f.ach:3 routing error: RDFI and check digit 160000020 fails the 3-7-1 check digit test",
                                                              "f.ach: 10 lines, 2 batches, 1 errors, 0 warnings"])

    def test_json_output_keys(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(main(["--json", "f.ach"], out, err, lambda path: text_of(valid10())), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data, [{"file": "f.ach", "summary": "f.ach: 10 lines, 2 batches, 0 errors, 0 warnings", "findings": []}])

    def test_committed_samples(self) -> None:
        expected = {"valid-10": 0, "valid-9-plus-fill": 0, "no-fill-line": 1, "bad-check-digit": 1, "bad-totals": 1, "repeated-trace": 1, "long-line": 1}
        self.assertEqual(sorted(expected), sorted(n[:-4] for n in os.listdir(SAMPLES)))
        for name, code in expected.items():
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main([os.path.join(SAMPLES, name + ".ach")], out, err), code, name)
