# ach-file-check

Offline checker for synthetic US ACH payment files in the NACHA fixed-width layout.

[![Checks](https://github.com/bde-labs/ach-file-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/ach-file-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing on your own file
uvx --from git+https://github.com/bde-labs/ach-file-check ach-file-check path/to/file.ach

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/ach-file-check
ach-file-check path/to/file.ach

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/ach-file-check.git && cd ach-file-check
python3 -B -m ach_file_check samples/valid-10.ach
```

The bundled sample exits 0:

```
samples/valid-10.ach: 10 lines, 2 batches, 0 errors, 0 warnings
```

Flags are `[--padding required|optional] [--origin-is-routing] [--json] FILE...`. `--padding required` is the default.

An offline checker for made-up US ACH payment files (the fixed-width "NACHA" format that payroll and vendor-payment systems upload to a bank). It lists every problem a bank might bounce a file for, with its line number, instead of stopping at the first one. It only reads the files you name: no network, no upload, nothing is written or fixed.

**This is an engineering demo on made-up files. It is not financial advice and not a substitute for your bank's own validation or the Nacha Operating Rules. A pass does not mean a bank will accept the file; banks differ (padding, the origin field, transaction codes).** Every routing number in the samples comes from the 13-20 series that the ABA lists as reserved, so none belongs to a real bank. The layout is written from Nacha's free developer guide and public bank specifications, with no text from the Rules. In the sample files the File Control reserved field (positions 56-94) is filled with periods so the files survive copying; the checker ignores that field.

## Run

```
python3 -B -m ach_file_check [--padding required|optional] [--origin-is-routing] [--json] FILE...
bash check
```

Output: one line per finding, `<file>:<line> <check-id> <severity>: <message>`, then one summary line per file. Exit 1 if any finding is an `error`, 0 otherwise, 2 (nothing on stdout, one `error:` line on stderr) for an unreadable or empty file, a file over 1,000,000 bytes or more than 20,000 lines, or a usage error. `--padding required` (the default) wants a line count that is a multiple of 10; `optional` does not. Lines may end in LF or CRLF. `--json` prints one object per file with `file`, `summary` and `findings`.

## Layout used (positions are 1-based)

- Record types 1 (File Header), 5 (Batch Header), 6 (Entry Detail), 7 (Addenda), 8 (Batch Control), 9 (File Control), every line 94 ASCII bytes. A multibyte character fails framing before its fields are read. Order: 1, then one or more batches of 5, (6 then any 7), 8, then 9, then only lines of nines.
- File Header: 2-3 `01`, 4-13 destination (a blank and 9 digits), 14-23 origin, 35-37 `094`, 38-39 `10`, 40 `1`.
- Batch Header: 2-4 service class (200, 220 credits, 225 debits), 41-50 company id, 51-53 SEC code, 80-87 ODFI, 88-94 batch number.
- Entry Detail: 2-3 transaction code, 4-11 RDFI, 12 check digit, 30-39 amount in cents, 79 addenda indicator, 80-94 trace number. Credits 22, 23, 32, 33; debits 27, 28, 37, 38; prenotes 23, 28, 33, 38. Any other code is a warning and is left out of the debit and credit totals.
- Addenda: 2-3 `05`, 84-87 addenda sequence, 88-94 entry detail sequence (the last 7 digits of the entry's trace, or all zeros).
- Batch Control: 2-4 service class, 5-10 entry and addenda count, 11-20 hash, 21-32 debits, 33-44 credits, 45-54 company id, 80-87 ODFI, 88-94 batch number. File Control: 2-7 batches, 8-13 blocks, 14-21 count, 22-31 hash, 32-43 debits, 44-55 credits.
- The hash is the sum of the 8-digit RDFIs of the entries (addenda are not hashed, prenotes are), keeping the rightmost 10 digits; the file hash is the sum of the batch hashes, again the rightmost 10. The block count is the number of records before the padding, divided by 10 and rounded up.
- The routing check is the 3-7-1 test: 3 times digits 1, 4 and 7, plus 7 times digits 2, 5 and 8, plus digits 3, 6 and 9, must be a multiple of 10.

## Checks

`framing` (line length, record order, header constants, padding, numeric fields), `routing` (check digits; the origin only with `--origin-is-routing`), `totals` (counts, hash, debits, credits, header and control agreement, ascending batch numbers, service class against entry type, prenote amounts) and `trace-addenda` (15-digit traces that start with the ODFI, ascend within a batch and never repeat; addenda indicator, type code, sequence numbers and entry detail sequence). A line with the wrong character length is reported and still read. A line that is not 94 ASCII bytes is a framing error and its fields are not read. Immediate Destination (positions 4-13) must be one leading blank and nine digits; a trailing blank is not stripped.

## Not covered

IAT, ADV and CTX files, return and notice-of-change addenda, effective-date and holiday rules, Same Day ACH limits, offset logic, writing or fixing files and any bank upload.

## Contributing

Bug reports and sanitized ACH fixtures are welcome. Open an [issue](https://github.com/bde-labs/ach-file-check/issues) or start a [discussion](https://github.com/bde-labs/ach-file-check/discussions). Run `bash check` from the repository root to verify all tests offline.
