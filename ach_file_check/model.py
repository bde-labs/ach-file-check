from typing import List, NamedTuple, Optional

MAX_FILE_BYTES = 1000000
MAX_LINES = 20000
RECORD_LENGTH = 94
BLOCK = 10
HASH_MOD = 10 ** 10
CREDITS = ("22", "32", "23", "33")
DEBITS = ("27", "37", "28", "38")
PRENOTES = ("23", "28", "33", "38")
SERVICE_CLASSES = ("200", "220", "225")
SINGLE_ADDENDA = ("PPD", "CCD", "WEB")
CHECKS = ("framing", "routing", "totals", "trace-addenda")


class InputError(Exception):
    """The input cannot be used: the run exits 2 with one stderr line."""


class Finding(NamedTuple):
    line: int
    check: str
    severity: str
    message: str


class Rec(NamedTuple):
    number: int
    text: str


class Entry:
    def __init__(self, record: Rec) -> None:
        self.record = record
        self.addenda: List[Rec] = []


class Batch:
    def __init__(self, header: Rec) -> None:
        self.header = header
        self.entries: List[Entry] = []
        self.control: Optional[Rec] = None


class Parsed:
    def __init__(self, total_lines: int) -> None:
        self.total_lines = total_lines
        self.header: Optional[Rec] = None
        self.batches: List[Batch] = []
        self.control: Optional[Rec] = None
        self.records_before_padding = total_lines


class Report(NamedTuple):
    findings: List[Finding]
    lines: int
    batches: int
