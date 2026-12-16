"""The submit-to-confirmation time of every mint, every revoke and every verification of a final run, read from its
evidence (Chapter 5, point 11: the submit-to-confirmation time over all the mints of the final run, as median,
minimum and maximum; decision D27). Read only: no chain, no key, no store of the application. The off-chain rows of
Table 5.8 are measured apart, by tools/measure_local_timing.py.

    python3 tools/submit_confirmation.py <evidence folder>                writes <evidence folder>/submit_confirmation.json
    python3 tools/submit_confirmation.py <evidence folder> --out <file>   writes the result to <file>

It reads the two files of the evidence folder that tools/linkage_rate.py reads, as tools/final_run.py writes them at
the closing: chain/events.json (the decoded events of every transaction of the run) and ledger/audit_ledger.json
(every row of the audit ledger of the run). Nothing else is read.

The transactions are those of chain/events.json, one for each transaction hash, in the order of the chain: a
ConsentIssued event is a mint, a ConsentRevoked event a revoke and a ConsentVerified event a verification. Each is
paired with two rows of the ledger, by the rule with which tools/final_run.py (export_chain) writes submitted_at,
confirmed_at and latency_s into chain/receipts.csv, so that the two agree:
  - confirmation: the row written when the receipt of the transaction was read: the ONCHAIN_MINT or ONCHAIN_REVOKE row
    whose tx_hash is the transaction, or the DATA_ACCESS row whose proof_reference.tx_hash is the transaction;
  - submission: the last row of the same consent before it that started the step: for a mint, the MINT_SBT row (the
    local record of issuance, written when the threshold was met and the mint submitted), or, for the mint of a
    consent re-issued at majority, the STATE_CHECK row of the transition (lifecycle operation TRANSITION) of the
    consent it replaces (predecessor_id in the metadata of the ONCHAIN_MINT row, or the consent of the row itself when
    it names none, as export_chain does); for a revoke, the STATE_CHECK row of the transition; for a verification, the
    STATE_CHECK row of the access request (lifecycle operation ACCESS);
  - the time is the confirmation timestamp minus the submission timestamp, in seconds.
The mint and the revoke of a transition at majority start from the same STATE_CHECK row: the revoke is sent after the
mint is confirmed, so its time also holds the time of that mint. Such transactions are named in start_shared_with.
An ONCHAIN_MINT row recorded when the application found the token on chain later (reconciled_from_chain) carries the
time it was found and not a confirmation time: it is listed and left out of the figures, as is a transaction whose
rows are not both in the ledger. For each kind the median, the minimum and the maximum are given over the
transactions with both rows. A transaction the ledger confirms that has no event in chain/events.json is named in
ledger_transactions_without_event and counted in the printed summary: it is in none of the figures.
"""
import argparse
import json
import os
import statistics
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tools.linkage_rate import EVENTS, LEDGER, ISSUED, REVOKED, VERIFIED, Stop, chain_order, metadata, read_json  # noqa: E402

OUT_NAME = "submit_confirmation.json"
KINDS = {ISSUED: "mint", REVOKED: "revoke", VERIFIED: "verification"}


# ---------------------------------------------------------------------------------------------------------
# The two rows of a transaction
# ---------------------------------------------------------------------------------------------------------
def confirmations(ledger):
    """transaction hash -> (position in the ledger, row) of the row written when its receipt was read."""
    found = {}
    for n, row in enumerate(ledger):
        if row.get("action") in ("ONCHAIN_MINT", "ONCHAIN_REVOKE") and row.get("tx_hash"):
            found.setdefault(row["tx_hash"], (n, row))
        elif row.get("action") == "DATA_ACCESS":
            tx_hash = (metadata(row).get("proof_reference") or {}).get("tx_hash")
            if tx_hash:
                found.setdefault(tx_hash, (n, row))
    return found


def earlier(ledger, position, consent_id, action, operation=None):
    """(position, row) of the last row of `consent_id` before `position` with this action (and lifecycle operation),
    or None. The rule of export_chain in tools/final_run.py."""
    for n in range(position - 1, -1, -1):
        row = ledger[n]
        if row.get("consent_id") == consent_id and row.get("action") == action and (
                operation is None or (metadata(row).get("lifecycle") or {}).get("operation") == operation):
            return n, row
    return None


def submission(ledger, position, row):
    """(position, row) of the row that started the step a confirmation row confirms, or None."""
    consent_id = row.get("consent_id")
    if row.get("action") == "ONCHAIN_MINT":
        # The consent it replaces at majority, or its own consent when the row names none (export_chain in
        # tools/final_run.py), so that the two agree.
        return (earlier(ledger, position, consent_id, "MINT_SBT")
                or earlier(ledger, position, metadata(row).get("predecessor_id") or consent_id, "STATE_CHECK", "TRANSITION"))
    if row.get("action") == "ONCHAIN_REVOKE":
        return earlier(ledger, position, consent_id, "STATE_CHECK", "TRANSITION")
    return earlier(ledger, position, consent_id, "STATE_CHECK", "ACCESS")


def moment(text):
    """A timestamp of the ledger as a datetime (audit_db writes the local time without a zone). Two timestamps of which
    one names a zone and the other does not cannot be subtracted, and the transaction is left out."""
    return datetime.fromisoformat(str(text))


# ---------------------------------------------------------------------------------------------------------
# The measurement
# ---------------------------------------------------------------------------------------------------------
def transactions(events, ledger):
    """One entry for each transaction of events.json, in the order of the chain, with its two rows and its time."""
    confirmed = confirmations(ledger)
    entries, seen = [], set()
    for event in chain_order(events):
        kind = KINDS.get(event.get("event"))
        if kind is None or event.get("tx_hash") in seen:
            continue
        seen.add(event["tx_hash"])
        arguments = event.get("arguments") or {}
        entry = {"kind": kind, "tx_hash": event["tx_hash"], "block_number": int(event["block_number"]),
                 "event": event["event"], "token_id": arguments.get("tokenId"), "consent_id": None,
                 "submitted_row": None, "submitted_at": None, "confirmed_row": None, "confirmed_at": None,
                 "seconds": None, "left_out": None}
        if kind == "verification":
            entry["result"] = arguments.get("result")
        found = confirmed.get(event["tx_hash"])
        if found is None:
            entry["left_out"] = "no ledger row confirms this transaction"
            entries.append(entry)
            continue
        position, row = found
        entry.update(consent_id=row.get("consent_id"), confirmed_row=row.get("action"), confirmed_at=row.get("timestamp"))
        start = submission(ledger, position, row)
        if start is not None:
            start_position, start_row = start
            entry.update(submitted_row=start_row.get("action"), submitted_at=start_row.get("timestamp"),
                         _start=start_position)
        if metadata(row).get("reconciled_from_chain"):
            entry["left_out"] = "the ONCHAIN_MINT row was recorded when the token was found on chain later, not at the confirmation"
        elif start is None:
            entry["left_out"] = "no ledger row of the same consent started this step"
        else:
            try:
                entry["seconds"] = round((moment(row["timestamp"]) - moment(start_row["timestamp"])).total_seconds(), 3)
            except (KeyError, TypeError, ValueError):
                entry["left_out"] = "a timestamp of the two rows cannot be read"
        entries.append(entry)
    shared = {}
    for entry in entries:
        if "_start" in entry:
            shared.setdefault(entry["_start"], []).append(entry["tx_hash"])
    for entry in entries:
        start = entry.pop("_start", None)
        entry["start_shared_with"] = [tx for tx in shared.get(start, []) if tx != entry["tx_hash"]]
    return entries


def figures(values):
    """Median, minimum and maximum in seconds over the transactions measured, with their number."""
    if not values:
        return {"n": 0, "median_s": None, "min_s": None, "max_s": None}
    return {"n": len(values), "median_s": round(statistics.median(values), 3), "min_s": min(values), "max_s": max(values)}


def measure(folder):
    """The submit-to-confirmation time of every transaction of the run in the evidence folder."""
    events, ledger = read_json(folder, EVENTS), read_json(folder, LEDGER)
    entries = transactions(events, ledger)
    in_ledger = set(confirmations(ledger))
    return {
        "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": {"events": EVENTS.replace(os.sep, "/"), "events_read": len(events),
                   "ledger": LEDGER.replace(os.sep, "/"), "ledger_rows_read": len(ledger)},
        "rule": "from the ledger row that started the step (MINT_SBT, or STATE_CHECK with the operation TRANSITION or "
                "ACCESS) to the ledger row written when the receipt was read (ONCHAIN_MINT, ONCHAIN_REVOKE, or "
                "DATA_ACCESS with the proof reference), as tools/final_run.py writes latency_s in chain/receipts.csv",
        "unit": "seconds",
        "summary": {kind: figures([e["seconds"] for e in entries if e["kind"] == kind and e["seconds"] is not None])
                    for kind in ("mint", "revoke", "verification")},
        "left_out": [{"tx_hash": e["tx_hash"], "kind": e["kind"], "why": e["left_out"]} for e in entries if e["left_out"]],
        "ledger_transactions_without_event": sorted(tx for tx in in_ledger if tx not in {e["tx_hash"] for e in entries}),
        "transactions": entries,
    }


def summary_lines(result):
    lines = []
    for kind, plural in (("mint", "mints"), ("revoke", "revokes"), ("verification", "verifications")):
        f = result["summary"][kind]
        lines.append(f"Submit to confirmation, {f['n']} {plural}"
                     + (f": median {f['median_s']:.3f} s, minimum {f['min_s']:.3f} s, maximum {f['max_s']:.3f} s."
                        if f["n"] else "."))
    if result["left_out"]:
        lines.append(f"  {len(result['left_out'])} transaction(s) left out (see left_out).")
    shared = [e for e in result["transactions"] if e["start_shared_with"]]
    if shared:
        lines.append(f"  {len(shared)} transaction(s) start from the same row as another one (a transition at majority).")
    without_event = result["ledger_transactions_without_event"]
    if without_event:
        lines.append(f"  {len(without_event)} transaction(s) confirmed in the ledger have no event in {result['inputs']['events']} "
                     "and are not in the median, minimum and maximum (see ledger_transactions_without_event).")
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 tools/submit_confirmation.py",
                                     description="The submit-to-confirmation times of a final run, read from its evidence folder.")
    parser.add_argument("evidence", help="the evidence folder of the run (it holds chain/events.json and ledger/audit_ledger.json)")
    parser.add_argument("--out", help=f"the file to write (default: <evidence>/{OUT_NAME})")
    args = parser.parse_args(argv)
    try:
        result = measure(args.evidence)
    except Stop as stop:
        print(stop, file=sys.stderr)
        return 1
    out = args.out or os.path.join(args.evidence, OUT_NAME)
    if os.path.dirname(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
        f.write("\n")
    for line in summary_lines(result) + [f"Written to {out}"]:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
