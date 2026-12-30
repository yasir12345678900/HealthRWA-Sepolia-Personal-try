'''
Chain of the Audit Ledger for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-12-29
'''
# The digests that make the audit ledger E tamper-evident (thesis Section 8.4.1, attack A13). This module only computes:
# database/audit_db.py writes the rows, blockchain/ledger_anchor.py puts a root on chain and tools/verify_poc.py checks.
#
#   row i       sequence = i, counted from 0, and previous_digest = d(i-1)
#   d(i)        = SHA-256( d(i-1) || SHA-256(e(i)) ), kept in the row as event_digest. e(i) is every field of the row
#               except event_digest and previous_digest, as canonical JSON (sorted keys, no spaces, ASCII)
#   d(-1)       = SHA-256 of the canonical JSON list of the rows that were in the ledger before the chain, ordered by
#               timestamp and event_id. A new ledger has none, and its list is []
#   root        = SHA-256( salt || n || d(n-1) ), the value put on chain for the first n rows of the chain. salt is 32
#               random bytes, new for every root, and n is 8 bytes, most significant first
#
# The rows hold personal data that can be guessed (a result, a purpose, a date, a known identifier), so a plain digest
# must not go on chain. The salt hides the digest and the number of rows, and it stays in the ledger, off chain
# (EDPB Guidelines 02/2025, version 2, paragraphs 52 and 54).
#
# A row that was written before the chain has no sequence. Its digest covers six fields only (old_digest). It stays
# readable, and the first row of the chain covers it as it stood on that day.
import hashlib
import json

OLD_FIELDS = ("actor_did", "action", "patient_did", "consent_id", "result", "timestamp")


def canonical(value):
    """The bytes that are digested. The value goes through JSON once, so the row in memory and the row that is read
    back from the database give the same bytes."""
    return json.dumps(json.loads(json.dumps(value, default=str)), sort_keys=True, separators=(",", ":")).encode()


def _hex(data):
    return "0x" + hashlib.sha256(data).hexdigest()


def _bytes32(text):
    """The 32 bytes that a 0x text names, or None. A row can hold anything after it was rewritten."""
    if isinstance(text, str) and len(text) == 66 and text.startswith("0x"):
        try:
            return bytes.fromhex(text[2:])
        except ValueError:
            return None
    return None


def old_digest(row):
    """The digest of a row from before the chain, over six of its fields."""
    return _hex(json.dumps({k: row.get(k) for k in OLD_FIELDS}, sort_keys=True, default=str).encode())


def link(previous, row):
    """d(i) from d(i-1) and the content of row i, or None when `previous` is not a digest."""
    before = _bytes32(previous)
    if before is None:
        return None
    content = {k: v for k, v in row.items() if k not in ("event_digest", "previous_digest")}
    return _hex(before + hashlib.sha256(canonical(content)).digest())


def event_digest(row):
    """The digest that a row must hold."""
    return link(row.get("previous_digest"), row) if "sequence" in row else old_digest(row)


def start_digest(old_rows):
    """d(-1), over the rows from before the chain."""
    return _hex(canonical(sorted(old_rows, key=lambda r: (str(r.get("timestamp")), str(r.get("event_id"))))))


def root(salt, covers, head):
    """The value put on chain for the first `covers` rows of the chain, whose last digest is `head`. None when the salt
    or the head is not 32 bytes, or the number is not one."""
    salt, head = _bytes32(salt), _bytes32(head)
    if salt is None or head is None or not _number(covers):
        return None
    return _hex(salt + covers.to_bytes(8, "big") + head)


def _number(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2 ** 63


def _name(row):
    return {k: row.get(k) for k in ("sequence", "event_id", "action", "timestamp")}


def _words(row):
    place = f"row {row['sequence']}" if "sequence" in row else "a row without a place in the chain"
    return f"{place} ({row.get('action')}, event {str(row.get('event_id'))[:8]})"


def _place(row):
    """Where a row belongs in an exported file: the rows from before the chain first, by their times. Two of them with one
    time may stand in either order."""
    return (1, row["sequence"]) if "sequence" in row else (0, str(row.get("timestamp")))


def _span(first, last):
    return f"row {first}" if first == last else f"rows {first} to {last}"


def check(rows, anchors=(), places=False):
    """Check the rows of a whole ledger, and name what does not hold.

    `anchors` are the roots that were read from the chain, in their order: {"covers", "salt"} from the ledger and
    {"root"} from the transaction. With `places` the order of `rows` counts too (an exported file, whose row numbers
    are cited): the place in the file is the only number that a row from before the chain has. Returns {"rows",
    "old_rows", "chained", "last", "head", "covered", "faults", "anchors"}: `head` is the digest of the last row as
    computed here, `covered` the number of rows of the chain under a root that holds, and each fault has its kind, the
    rows it names and a text. No fault means that nothing was found, which is not that nothing was changed: see
    `covered`."""
    old = [r for r in rows if "sequence" not in r]
    chained = [r for r in rows if "sequence" in r]
    faults = []

    def fault(kind, text, *found):
        faults.append({"kind": kind, "text": text, "rows": [_name(r) for r in found]})

    for r in old:
        if r.get("event_digest") != old_digest(r):
            fault("changed", f"{_words(r)} does not match its digest: one of its six digested fields was changed", r)

    # One row for each number. Of two rows with one number, the one that the next row names is kept.
    groups = {}
    for r in chained:
        if _number(r["sequence"]):
            groups.setdefault(r["sequence"], []).append(r)
        else:
            fault("changed", f"{_words(r)} has a sequence that is not a number", r)
    chain, sound = {}, set()
    for n, group in groups.items():
        named = [r.get("previous_digest") for r in groups.get(n + 1, ())]
        good = [r for r in group if r.get("event_digest") is not None and r["event_digest"] == event_digest(r)]
        chain[n] = next((r for r in good if r["event_digest"] in named), (good or group)[0])
        if any(chain[n] is r for r in good):
            sound.add(n)
        elif len(group) == 1:
            fault("changed", f"{_words(group[0])} does not match its digest: a field of it was changed", group[0])
        for r in group if len(group) > 1 else ():
            if r is not chain[n] or n not in sound:
                fault("inserted", f"{_words(r)} takes a number that another row holds", r)

    # The numbers run from 0 without a gap, and each row names the digest of the row before it.
    numbers = sorted(chain)
    for before, n in zip([-1] + numbers, numbers):
        if n - before > 1:
            fault("deleted", f"{_span(before + 1, n - 1)} missing before {_words(chain[n])}")
        elif before >= 0 and {before, n} <= sound and chain[n]["previous_digest"] != chain[before]["event_digest"]:
            fault("rewritten", f"{_words(chain[before])} does not have the digest that {_words(chain[n])} names: it, or an "
                               "earlier row with every row up to it, was written again with a new digest", chain[before], chain[n])

    # The first row of the chain covers the rows from before it. A row without a number that came later is not one of them.
    if 0 in sound and chain[0]["previous_digest"] != start_digest(old):
        first = str(chain[0].get("timestamp"))
        late = [r for r in old if str(r.get("timestamp")) >= first]
        earlier = [r for r in old if str(r.get("timestamp")) < first]
        if late and chain[0]["previous_digest"] == start_digest(earlier):
            old = earlier
            for r in late:
                fault("inserted", f"{_words(r)} was added past the function that writes the ledger, or lost its place", r)
        else:
            fault("rewritten", f"the {len(old)} rows from before the chain are not those that {_words(chain[0])} covers: "
                               "at least one was changed, deleted or added")

    if places:
        placed = {id(r) for r in old + [r for r in chained if _number(r["sequence"])]}         # the others are named above
        given = [r for r in rows if id(r) in placed]
        for r, expected in zip(given, sorted(given, key=_place)):
            if _place(r) != _place(expected):
                there = (f"row {expected['sequence']}" if "sequence" in expected else
                         f"event {str(expected.get('event_id'))[:8]} from before the chain")
                fault("order", f"{_words(r)} stands where {there} belongs", r)

    # The chain computed again from its start, over the content of the rows alone, against each root on the chain.
    heads = [start_digest(old)]
    while len(heads) - 1 in chain:
        heads.append(link(heads[-1], chain[len(heads) - 1]))
    last, covered, results = (numbers[-1] if numbers else None), 0, []
    have = len(chain) and last + 1
    for a in anchors:
        n = a.get("covers")
        holds = _number(n) and n < len(heads) and root(a.get("salt"), n, heads[n]) == a.get("root")
        if not holds and not any(not x["holds"] for x in results):       # the first root that does not hold is named
            if _number(n) and n > have:
                fault("cut", f"{_span(have, n - 1)} missing at the end: a root on the chain covers {n} rows and the ledger holds "
                             f"{have} rows of the chain")
            elif _number(n) and n > covered:
                fault("rewritten", f"the root on the chain for the first {n} rows is not the root of these rows: "
                                   f"a change lies in {_span(covered, n - 1)}")
            else:
                fault("rewritten", "a root on the chain is not the root of the rows it covers"
                                   + (" (the rows from before the chain)" if n == 0 else ""))
        covered = max(covered, n) if holds else covered
        results.append(dict(a, holds=holds))
    return {"rows": len(rows), "old_rows": len(old), "chained": len(chained), "last": last, "head": heads[-1],
            "covered": covered, "faults": faults, "anchors": results}
