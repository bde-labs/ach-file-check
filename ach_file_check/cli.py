import json
import sys
from typing import Callable, List, NamedTuple, Optional, TextIO

from .checks import check_file
from .framing import build, split_lines
from .model import CHECKS, MAX_FILE_BYTES, InputError, Report

USAGE = "expected [--padding required|optional] [--origin-is-routing] [--json] FILE..."
Reader = Callable[[str], str]


class Options(NamedTuple):
    padding: str
    origin_is_routing: bool
    as_json: bool
    files: List[str]


def read_file(path: str) -> str:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise InputError("cannot read the file")
    if len(raw) > MAX_FILE_BYTES:
        raise InputError("the file is over %d bytes" % MAX_FILE_BYTES)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("the file is not UTF-8 text")


def parse_args(argv: List[str]) -> Options:
    padding: Optional[str] = None
    origin, as_json = False, False
    files: List[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--padding" and padding is None and index + 1 < len(argv) and argv[index + 1] in ("required", "optional"):
            padding = argv[index + 1]
            index += 1
        elif arg == "--origin-is-routing" and not origin:
            origin = True
        elif arg == "--json" and not as_json:
            as_json = True
        elif arg.startswith("--"):
            raise InputError(USAGE)
        else:
            files.append(arg)
        index += 1
    if not files:
        raise InputError(USAGE)
    return Options(padding or "required", origin, as_json, files)


def analyze(text: str, options: Options) -> Report:
    lines = split_lines(text)
    parsed, found = build(lines, options.padding)
    found.extend(check_file(parsed, options.origin_is_routing))
    found.sort(key=lambda f: (f.line, CHECKS.index(f.check)))
    return Report(found, len(lines), len(parsed.batches))


def summary(path: str, report: Report) -> str:
    errors = sum(1 for f in report.findings if f.severity == "error")
    warnings = len(report.findings) - errors
    return "%s: %d lines, %d batches, %d errors, %d warnings" % (path, report.lines, report.batches, errors, warnings)


def render_text(reports: List[Report], files: List[str]) -> str:
    lines = []
    for path, report in zip(files, reports):
        lines.extend("%s:%d %s %s: %s" % (path, f.line, f.check, f.severity, f.message) for f in report.findings)
        lines.append(summary(path, report))
    return "".join(line + chr(10) for line in lines)


def render_json(reports: List[Report], files: List[str]) -> str:
    items = []
    for path, report in zip(files, reports):
        rows = [{"line": f.line, "check": f.check, "severity": f.severity, "message": f.message} for f in report.findings]
        items.append({"file": path, "summary": summary(path, report), "findings": rows})
    return json.dumps(items, indent=2) + chr(10)


def main(argv: List[str], out: Optional[TextIO] = None, err: Optional[TextIO] = None, reader: Reader = read_file) -> int:
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    current = ""
    try:
        options = parse_args(argv)
        reports: List[Report] = []
        for path in options.files:
            current = path
            reports.append(analyze(reader(path), options))
    except InputError as problem:
        prefix = "" if current == "" else current + ": "
        err.write("error: %s%s%s" % (prefix, problem, chr(10)))
        return 2
    out.write(render_json(reports, options.files) if options.as_json else render_text(reports, options.files))
    return 1 if any(f.severity == "error" for r in reports for f in r.findings) else 0


def main_cli() -> int:
    return main(sys.argv[1:])
