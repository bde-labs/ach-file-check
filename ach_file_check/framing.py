from typing import List, Optional, Tuple

from .model import BLOCK, RECORD_LENGTH, Batch, Entry, Finding, InputError, MAX_LINES, Parsed, Rec

NEXT = {"start": "1", "1": "5", "5": "6", "6": "678", "7": "678", "8": "59"}
NAMES = {"start": "the start of the file", "1": "the File Header", "5": "a Batch Header", "6": "an Entry Detail", "7": "an Addenda", "8": "a Batch Control"}
HEADER_CONSTANTS = ((2, 3, "01", "priority code"), (35, 37, "094", "record size"), (38, 39, "10", "blocking factor"), (40, 40, "1", "format code"))


def split_lines(text: str) -> List[str]:
    if text == "":
        raise InputError("the file is empty")
    pieces = text.split(chr(10))
    if pieces[-1] == "":
        pieces.pop()
    lines = [p[:-1] if p.endswith(chr(13)) else p for p in pieces]
    if len(lines) > MAX_LINES:
        raise InputError("the file has more than %d lines" % MAX_LINES)
    return lines


def digits(text: str) -> Optional[int]:
    return int(text) if text != "" and all(c in "0123456789" for c in text) else None


def build(lines: List[str], padding: str) -> Tuple[Parsed, List[Finding]]:
    parsed = Parsed(len(lines))
    found: List[Finding] = []
    state = "start"
    batch: Optional[Batch] = None
    entry: Optional[Entry] = None
    for number, text in enumerate(lines, 1):
        rec = Rec(number, text)
        byte_len = len(text.encode("utf-8"))
        if byte_len != len(text):
            found.append(Finding(number, "framing", "error", "line is %d bytes, expected %d ASCII bytes" % (byte_len, RECORD_LENGTH)))
            continue
        if state == "9":
            if len(text) != RECORD_LENGTH:
                found.append(Finding(number, "framing", "error", "line is %d characters, expected %d" % (len(text), RECORD_LENGTH)))
            elif text != "9" * RECORD_LENGTH:
                found.append(Finding(number, "framing", "error", "a line after the File Control record is not a padding line of 94 nines"))
            continue
        kind = text[:1]
        if len(text) != RECORD_LENGTH:
            found.append(Finding(number, "framing", "error", "line is %d characters, expected %d" % (len(text), RECORD_LENGTH)))
        if kind == "" or kind not in "156789":
            found.append(Finding(number, "framing", "error", "unknown record type %s" % (repr(kind) if kind else "(blank line)")))
            continue
        ordered = kind in NEXT[state]
        if not ordered:
            found.append(Finding(number, "framing", "error", "record type %s after %s, expected %s" % (kind, NAMES.get(state, "the File Control"), " or ".join(NEXT[state]))))
        state = kind
        if not ordered:
            continue
        if kind == "1":
            parsed.header = rec
            for first, last, want, name in HEADER_CONSTANTS:
                if text[first - 1:last] != want:
                    found.append(Finding(number, "framing", "error", "File Header %s (positions %d-%d) is %s, expected %s" % (name, first, last, repr(text[first - 1:last]), want)))
        elif kind == "5":
            batch = Batch(rec)
            parsed.batches.append(batch)
        elif kind == "6" and batch is not None:
            entry = Entry(rec)
            batch.entries.append(entry)
        elif kind == "7" and entry is not None:
            entry.addenda.append(rec)
        elif kind == "8" and batch is not None:
            batch.control = rec
        elif kind == "9":
            parsed.control = rec
            parsed.records_before_padding = number
    if state in ("5", "6", "7"):
        found.append(Finding(len(lines), "framing", "error", "the file ends before the Batch Control record (8)"))
    elif state != "9":
        found.append(Finding(len(lines), "framing", "error", "the file ends without a File Control record (9)"))
    if padding == "required" and len(lines) % BLOCK != 0:
        found.append(Finding(len(lines), "framing", "error", "the file has %d lines, not a multiple of 10 (--padding required)" % len(lines)))
    return parsed, found
