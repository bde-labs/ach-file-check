from typing import Dict, List, Optional, Tuple

from .framing import digits
from .model import (BLOCK, CREDITS, DEBITS, HASH_MOD, PRENOTES, SERVICE_CLASSES, SINGLE_ADDENDA, Batch, Entry, Finding, Parsed, Rec)


def field(rec: Rec, first: int, last: int) -> str:
    return rec.text[first - 1:last]


def routing_ok(nine: str) -> Optional[bool]:
    """The 3-7-1 test: None if the text is not 9 digits, else whether the weighted sum is a multiple of 10."""
    if len(nine) != 9 or digits(nine) is None:
        return None
    d = [int(c) for c in nine]
    return (3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + (d[2] + d[5] + d[8])) % 10 == 0


def check_destination(rec: Rec) -> List[Finding]:
    """Positions 4-13 are one leading blank and nine digits. Do not strip either end."""
    text = field(rec, 4, 13)
    if len(text) == 10 and text[:1] == " " and digits(text[1:]) is not None:
        return check_routing_field(rec, text[1:], "Immediate Destination")
    return [Finding(rec.number, "routing", "error", "Immediate Destination %s is not a blank followed by 9 digits" % repr(text))]


def check_routing_field(rec: Rec, text: str, name: str) -> List[Finding]:
    result = routing_ok(text)
    if result is None:
        return [Finding(rec.number, "routing", "error", "%s %s is not 9 digits" % (name, repr(text)))]
    if not result:
        return [Finding(rec.number, "routing", "error", "%s %s fails the 3-7-1 check digit test" % (name, text))]
    return []


def number_field(rec: Rec, first: int, last: int, name: str, found: List[Finding]) -> int:
    value = digits(field(rec, first, last))
    if value is None:
        found.append(Finding(rec.number, "framing", "error", "%s (positions %d-%d) is not numeric" % (name, first, last)))
        return 0
    return value


def compare(rec: Rec, label: str, first: int, last: int, calculated: int, found: List[Finding]) -> None:
    shown = field(rec, first, last)
    if digits(shown) is None:
        found.append(Finding(rec.number, "framing", "error", "%s (positions %d-%d) is not numeric" % (label, first, last)))
    elif int(shown) != calculated:
        found.append(Finding(rec.number, "totals", "error", "%s is %s, calculated %s" % (label, shown, str(calculated).zfill(last - first + 1))))


class Totals:
    def __init__(self) -> None:
        self.count = 0
        self.hash = 0
        self.debits = 0
        self.credits = 0


def check_entry(batch: Batch, entry: Entry, sec: str, odfi: str, totals: Totals, previous: List[str], seen: Dict[str, int]) -> List[Finding]:
    rec, found = entry.record, []
    code, rdfi = field(rec, 2, 3), field(rec, 4, 11)
    found.extend(check_routing_field(rec, rdfi + field(rec, 12, 12), "RDFI and check digit"))
    amount = number_field(rec, 30, 39, "amount", found)
    totals.count += 1 + len(entry.addenda)
    hash_part = digits(rdfi)
    if hash_part is None:
        found.append(Finding(rec.number, "framing", "error", "RDFI (positions 4-11) is not numeric"))
    else:
        totals.hash += hash_part
    if code in CREDITS:
        totals.credits += amount
    elif code in DEBITS:
        totals.debits += amount
    else:
        found.append(Finding(rec.number, "totals", "warning", "transaction code %s is not checked and is left out of the debit and credit totals" % code))
    service = field(batch.header, 2, 4)
    if service == "220" and code in DEBITS:
        found.append(Finding(rec.number, "totals", "error", "a debit (%s) in a credits-only batch (220)" % code))
    if service == "225" and code in CREDITS:
        found.append(Finding(rec.number, "totals", "error", "a credit (%s) in a debits-only batch (225)" % code))
    if code in PRENOTES and amount != 0:
        found.append(Finding(rec.number, "totals", "warning", "prenote %s has a nonzero amount" % code))
    found.extend(check_trace(entry, odfi, previous, seen))
    found.extend(check_addenda(entry, sec))
    return found


def check_trace(entry: Entry, odfi: str, previous: List[str], seen: Dict[str, int]) -> List[Finding]:
    rec = entry.record
    trace = field(rec, 80, 94)
    found = []
    if len(trace) != 15 or digits(trace) is None:
        found.append(Finding(rec.number, "trace-addenda", "error", "trace number %s is not 15 digits" % repr(trace)))
        return found
    if trace[:8] != odfi:
        found.append(Finding(rec.number, "trace-addenda", "error", "trace number %s does not start with the batch ODFI %s" % (trace, odfi)))
    if trace in seen:
        found.append(Finding(rec.number, "trace-addenda", "error", "trace number %s repeats line %d" % (trace, seen[trace])))
    elif previous and trace < previous[-1]:
        found.append(Finding(rec.number, "trace-addenda", "error", "trace number %s is not greater than the previous %s" % (trace, previous[-1])))
    seen.setdefault(trace, rec.number)
    previous.append(trace)
    return found


def check_addenda(entry: Entry, sec: str) -> List[Finding]:
    rec = entry.record
    indicator = field(rec, 79, 79)
    found = []
    if indicator not in ("0", "1"):
        found.append(Finding(rec.number, "trace-addenda", "error", "addenda indicator %s is not 0 or 1" % repr(indicator)))
    elif indicator == "1" and not entry.addenda:
        found.append(Finding(rec.number, "trace-addenda", "error", "addenda indicator is 1 but no addenda record follows"))
    elif indicator == "0" and entry.addenda:
        found.append(Finding(rec.number, "trace-addenda", "error", "addenda indicator is 0 but an addenda record follows"))
    for position, addenda in enumerate(entry.addenda, 1):
        if field(addenda, 2, 3) != "05":
            found.append(Finding(addenda.number, "trace-addenda", "error", "addenda type code is %s, expected 05" % repr(field(addenda, 2, 3))))
        if sec in SINGLE_ADDENDA:
            if position > 1:
                found.append(Finding(addenda.number, "trace-addenda", "error", "more than one addenda record for SEC code %s" % sec))
            if field(addenda, 84, 87) != "0001":
                found.append(Finding(addenda.number, "trace-addenda", "error", "addenda sequence number is %s, expected 0001 for %s" % (field(addenda, 84, 87), sec)))
        if field(addenda, 88, 94) not in ("0000000", field(rec, 88, 94)):
            found.append(Finding(addenda.number, "trace-addenda", "error", "entry detail sequence number %s is not the last 7 digits of the trace number %s" % (field(addenda, 88, 94), field(rec, 88, 94))))
    return found


def check_batch(batch: Batch, number: int, previous_batch: List[int], seen: Dict[str, int]) -> Tuple[List[Finding], Totals]:
    header = batch.header
    service, odfi, sec = field(header, 2, 4), field(header, 80, 87), field(header, 51, 53)
    found: List[Finding] = []
    if service not in SERVICE_CLASSES:
        found.append(Finding(header.number, "totals", "error", "batch %d Batch Header service class code %s is not 200, 220, or 225" % (number, repr(service))))
    totals = Totals()
    previous: List[str] = []
    for entry in batch.entries:
        found.extend(check_entry(batch, entry, sec, odfi, totals, previous, seen))
    batch_number = field(header, 88, 94)
    value = digits(batch_number) if len(batch_number) == 7 else None
    if value is None:
        found.append(Finding(header.number, "framing", "error", "batch %d Batch Header batch number (positions 88-94) is not numeric" % number))
    else:
        if previous_batch and value <= previous_batch[-1]:
            found.append(Finding(header.number, "totals", "error", "batch number %d does not ascend from %d" % (value, previous_batch[-1])))
        previous_batch.append(value)
    control = batch.control
    if control is not None:
        label = "batch %d Batch Control" % number
        compare(control, label + " entry/addenda count", 5, 10, totals.count, found)
        compare(control, label + " entry hash", 11, 20, totals.hash % HASH_MOD, found)
        compare(control, label + " total debits", 21, 32, totals.debits, found)
        compare(control, label + " total credits", 33, 44, totals.credits, found)
        for name, first, last, other in (("service class code", 2, 4, field(header, 2, 4)), ("company identification", 45, 54, field(header, 41, 50)),
                                         ("ODFI", 80, 87, odfi), ("batch number", 88, 94, field(header, 88, 94))):
            if field(control, first, last) != other:
                found.append(Finding(control.number, "totals", "error", "%s %s does not match the Batch Header %s" % (label + " " + name, repr(field(control, first, last)), repr(other))))
    return found, totals


def check_file(parsed: Parsed, origin_is_routing: bool) -> List[Finding]:
    found: List[Finding] = []
    if parsed.header is not None:
        found.extend(check_destination(parsed.header))
        if origin_is_routing:
            found.extend(check_routing_field(parsed.header, field(parsed.header, 14, 23).strip(), "Immediate Origin"))
    seen: Dict[str, int] = {}
    previous_batch: List[int] = []
    total = Totals()
    for number, batch in enumerate(parsed.batches, 1):
        batch_found, totals = check_batch(batch, number, previous_batch, seen)
        found.extend(batch_found)
        total.count += totals.count
        total.hash += totals.hash % HASH_MOD
        total.debits += totals.debits
        total.credits += totals.credits
    control = parsed.control
    if control is not None:
        blocks = -(-parsed.records_before_padding // BLOCK)
        compare(control, "File Control batch count", 2, 7, len(parsed.batches), found)
        compare(control, "File Control block count", 8, 13, blocks, found)
        compare(control, "File Control entry/addenda count", 14, 21, total.count, found)
        compare(control, "File Control entry hash", 22, 31, total.hash % HASH_MOD, found)
        compare(control, "File Control total debits", 32, 43, total.debits, found)
        compare(control, "File Control total credits", 44, 55, total.credits, found)
    return found
