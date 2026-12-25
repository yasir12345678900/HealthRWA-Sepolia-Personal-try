"""The submit-to-confirmation time of every mint, every revoke and every verification of a final run, read from its
evidence (Chapter 5, point 11: the submit-to-confirmation time over all the mints of the final run, as median,
minimum and maximum; decisions D22 and D27). Read only: no chain, no key, no store of the application. The off-chain
rows of Table 5.10 are measured apart, by tools/measure_local_timing.py.

    python3 tools/submit_confirmation.py <evidence folder>                writes <evidence folder>/submit_confirmation.json
    python3 tools/submit_confirmation.py <evidence folder> --out <file>   writes the result to <file>

It reads the two files of the evidence folder that tools/linkage_rate.py reads, as tools/final_run.py writes them at
the closing: chain/events.json (the decoded events of every transaction of the run) and ledger/audit_ledger.json
(every row of the audit ledger of the run). Nothing else is read.

The transactions are those of chain/events.json, one for each transaction hash, in the order of the chain: a
ConsentIssued event is a mint, a ConsentRevoked event a revoke and a ConsentVerified event a verification. Each is
paired with the row of the ledger written when its receipt was read: the ONCHAIN_MINT or ONCHAIN_REVOKE row whose
tx_hash is the transaction, or the DATA_ACCESS row whose proof_reference.tx_hash is the transaction.

One definition for every transaction (decisions D22 and D27): the submit-to-confirmation time runs from the send of the
signed transaction by the client of the application to its receipt. The client takes the two times where it sends the
transaction (blockchain/contract_v4.py, _sign_and_send), and the row keeps them in Unix seconds
(services/time_source.transaction_times): the field times of the ONCHAIN_MINT and ONCHAIN_REVOKE rows, and the field
times of the proof reference of the DATA_ACCESS row. The time is confirmed_at - submitted_at, in seconds; both are given
in ISO 8601 form, in UTC. tools/final_run.py writes submitted_at, confirmed_at and latency_s of chain/receipts.csv with
the same function (client_times), so that the two agree. A transaction has no time, and is left out of the figures
with the reason, when its row records no send of its own or holds no times of the client:
  - a verification that another account copied and sent first (verified_by_another_transaction): the transaction is
    that of the other account, and the times of the row are those of the server's own transaction, which reverted;
    they are kept beside its hash (own_transaction);
  - a revoke of a token that the chain already held as revoked (already_revoked): the row sent no transaction;
  - a mint recorded when the application found the token on chain later (reconciled_from_chain);
  - a row of a ledger written before the times of the client were recorded: no time is guessed for it;
  - a transaction whose row is not in the ledger.
For each kind the median, the minimum and the maximum are given over the transactions with a time. A transaction the
ledger confirms that has no event in chain/events.json is named in ledger_transactions_without_event and counted in
the printed summary: it is in none of the figures.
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
from services.time_source import measured  # noqa: E402
from tools.linkage_rate import EVENTS, LEDGER, ISSUED, REVOKED, VERIFIED, Stop, chain_order, metadata, read_json  # noqa: E402

OUT_NAME = "submit_confirmation.json"
KINDS = {ISSUED: "mint", REVOKED: "revoke", VERIFIED: "verification"}


# Why a transaction has no submit-to-confirmation time, in the words of the evidence.
NO_ROW = "no ledger row confirms this transaction"
COPIED = ("the verification was copied and sent first by another account (verified_by_another_transaction): the times "
          "of the row are those of the server's own transaction, which reverted, kept beside its hash (own_transaction)")
ALREADY_REVOKED = "the chain already held the token as revoked (already_revoked): the row sent no transaction"
FOUND_LATER = "the ONCHAIN_MINT row was recorded when the token was found on chain later, not when the client sent the mint"
NO_CLIENT_TIMES = "the row holds no times of the client (a ledger written before they were recorded): no time is guessed"


# ---------------------------------------------------------------------------------------------------------
# The row of a transaction and its times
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


def iso(unix):
    """Unix seconds as an ISO 8601 time in UTC, to the microsecond, or None for anything that is not a time."""
    value = measured(unix, 6)
    return None if value is None else datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="microseconds")


def client_times(row):
    """The submit-to-confirmation time of the transaction that a row of the ledger confirms (an ONCHAIN_MINT or
    ONCHAIN_REVOKE row, or a DATA_ACCESS row with its proof reference), by the one definition of the evidence: from the
    send of the signed transaction by the client of the application to its receipt, the two times the row keeps.
    Returns submitted_at and confirmed_at in ISO form (UTC), seconds (confirmed_at - submitted_at, to the millisecond),
    no_time (why the transaction has no time, or None) and own_transaction (for a verification copied by another
    account: the server's own transaction with its times, or None). tools/final_run.py (export_chain) writes
    chain/receipts.csv with this function."""
    found = {"submitted_at": None, "confirmed_at": None, "seconds": None, "no_time": None, "own_transaction": None}
    m = metadata(row)
    if row.get("action") == "DATA_ACCESS":
        reference = (m.get("proof_reference") or {}).get("reference")
        reference = reference if isinstance(reference, dict) else {}
        times = reference.get("times")
        times = times if isinstance(times, dict) else {}
        copied = reference.get("verified_by_another_transaction")
        if isinstance(copied, dict):
            # the times are those of the server's own transaction, which reverted: kept beside its hash, and the
            # transaction of the reference, sent by the other account, has no time of this client
            found.update(no_time=COPIED, own_transaction={"tx_hash": copied.get("own_tx_hash"),
                                                         "submitted_at": iso(times.get("submitted_at")),
                                                         "confirmed_at": iso(times.get("confirmed_at"))})
            return found
    else:
        if m.get("reconciled_from_chain"):
            return dict(found, no_time=FOUND_LATER)
        if m.get("already_revoked") is True:
            return dict(found, no_time=ALREADY_REVOKED)
        times = m.get("times")
        times = times if isinstance(times, dict) else {}
    sent, receipt = measured(times.get("submitted_at"), 6), measured(times.get("confirmed_at"), 6)
    if sent is None or receipt is None:
        return dict(found, no_time=NO_CLIENT_TIMES)
    return dict(found, submitted_at=iso(sent), confirmed_at=iso(receipt), seconds=round(receipt - sent, 3))


# ---------------------------------------------------------------------------------------------------------
# The measurement
# ---------------------------------------------------------------------------------------------------------
def transactions(events, ledger):
    """One entry for each transaction of events.json, in the order of the chain, with its row and its time."""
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
                 "confirmed_row": None, "submitted_at": None, "confirmed_at": None, "seconds": None, "left_out": None}
        if kind == "verification":
            entry["result"] = arguments.get("result")
        found = confirmed.get(event["tx_hash"])
        if found is None:
            entry["left_out"] = NO_ROW
            entries.append(entry)
            continue
        row = found[1]
        times = client_times(row)
        entry.update(consent_id=row.get("consent_id"), confirmed_row=row.get("action"), submitted_at=times["submitted_at"],
                     confirmed_at=times["confirmed_at"], seconds=times["seconds"], left_out=times["no_time"])
        if times["own_transaction"]:
            entry["own_transaction"] = times["own_transaction"]
        entries.append(entry)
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
        "rule": "from the send of the signed transaction by the client of the application to its receipt: the times the "
                "row of the transaction keeps (times of the ONCHAIN_MINT and ONCHAIN_REVOKE rows, times of the proof "
                "reference of the DATA_ACCESS row), as tools/final_run.py writes latency_s in chain/receipts.csv",
        "unit": "seconds; submitted_at and confirmed_at in ISO 8601, UTC",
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
