"""Attack A13 on the chain (thesis Section 8.4.1): the audit ledger is rewritten, and the verification tool is run on it.

    python3 -m tools.ledger_attack --before audit_ledger.json --out <evidence folder>

One command, with two transactions of the anchor account (blockchain/ledger_anchor.py) and nothing to sign in a browser:
  1. a database of its own, data/ledger_attack.db, takes the rows of --before, an exported ledger, as the rows from
     before the chain. The ledger of the application is not opened
  2. root 0 is put on the chain and covers those rows
  3. three access requests that the requester did not sign go through the request path (request_service.submit_request),
     which refuses and records each of them
  4. root 1 is put on the chain and covers the rows up to here, and one more refused request follows it
  5. the ledger is written to ledger.json. Each attack is made on a copy of it, attack_<name>.json, and tools/verify_poc.py
     checks the ledger and every copy. What it prints goes to a .txt file beside the copy, and the outcomes to summary.json

The attacker can write the file of the ledger and knows the formulas. It has no key of the anchor account. A refused
request is written as granted (changed), deleted, copied as granted (inserted) or exchanged with a later one. Each is made
twice: with the numbers and digests left as they are, which names the row, and with all of them made again from there to
the end (_with_new_digests), which only the root refuses. In access_hidden an allowed access of --before is written as
denied, with the digest of its own that such a row has. `after_the_last_root` is the limit of the design: the tool is
expected to accept it.

After each root the run waits until the node shows every root of the ledger in several reads one after the other, because
a public endpoint is more than one node and one of them can be behind. The ledger and all copies are then checked against
one reading of the chain. A check that could not be completed is no outcome: the run stops with the error, writes no
summary.json, and can be made again.

A run that stopped goes on with the same database, at the step where it stopped, and sends no root twice. The exit code
is 0 when every outcome is the expected one."""
import argparse
import contextlib
import copy
import io
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta

DATABASE = os.path.join("data", "ledger_attack.db")
READS, PAUSE, LONGEST = 3, 4, 300       # reads that must agree, the seconds between two of them, and the longest wait


def _again(rows, first):
    """The rows, with every number and every digest from the chained row `first` on made again."""
    from services import ledger_chain
    rows = copy.deepcopy(rows)
    chained, old = [r for r in rows if "sequence" in r], [r for r in rows if "sequence" not in r]
    for i, row in enumerate(chained[first:], first):
        row.update(sequence=i, previous_digest=chained[i - 1]["event_digest"] if i else ledger_chain.start_digest(old))
        row["event_digest"] = ledger_chain.event_digest(row)
    return rows


def attacks(ledger):
    """{name: the ledger after the attack}. The attacker aims at the refused requests that root 1 covers, and at the first
    allowed access among the rows from before the chain."""
    from services import ledger_chain
    refused = [i for i, r in enumerate(ledger) if "sequence" in r and r["action"] == "DATA_ACCESS"]
    first, second, last = refused[0], refused[1], refused[-1]
    forged = dict(ledger[first], event_id="00000000-0000-4000-8000-000000000000", result="GRANTED")
    made = {"changed": ledger[:first] + [dict(ledger[first], result="GRANTED")] + ledger[first + 1:],
            "deleted": ledger[:first] + ledger[first + 1:],
            "inserted": ledger[:first + 1] + [forged] + ledger[first + 1:],
            "exchanged": ledger[:first] + [ledger[second]] + ledger[first + 1:second] + [ledger[first]] + ledger[second + 1:]}
    for name, rows in list(made.items()):
        made[name + "_with_new_digests"] = _again(rows, ledger[first]["sequence"])
    made["cut_at_the_end"] = ledger[:second]
    made["after_the_last_root"] = _again(ledger[:last] + [dict(ledger[last], result="GRANTED")] + ledger[last + 1:], ledger[last]["sequence"])
    access = next((i for i, r in enumerate(ledger) if "sequence" not in r and (r["action"], r["result"]) == ("DATA_ACCESS", "GRANTED")), None)
    if access is not None:
        hidden = dict(ledger[access], result="DENIED")
        hidden["event_digest"] = ledger_chain.event_digest(hidden)
        made["access_hidden"] = ledger[:access] + [hidden] + ledger[access + 1:]
        made["access_hidden_with_new_digests"] = _again(made["access_hidden"], 0)
    return made


def refused_request():
    """One access request that its requester did not sign, on a consent that is stored nowhere else."""
    from models.consent import Consent
    from services import request_service
    now = datetime.now()
    consent = Consent(consent_id="a13", patient_did="did:patient:a13", requester_did="did:hospital:001",
                      guardian_dids=["did:parent:A", "did:parent:B"], purpose="Treatment", scope=["Observation"], threshold=2,
                      signatures=[], start_date=(now - timedelta(days=1)).isoformat(), expiry_date=(now + timedelta(days=1)).isoformat())
    if request_service.submit_request(consent, "did:hospital:001", ["Observation"], "Treatment", save=lambda c: None)["allow"]:
        raise RuntimeError("the request that nobody signed was allowed")


def reading(w3, account):
    """One reading of the chain (ledger_anchor.read_chain) that shows every confirmed root of the ledger, and as many
    transactions of the account as roots. It is the last of READS such readings, one after the other. An error of the node,
    or a node that is behind, starts the count again. Raises RuntimeError when they do not come within LONGEST seconds."""
    from blockchain import ledger_anchor
    from database import db
    from services.safe_text import redact
    rows = db.all_rows("audit", "rowid")
    confirmed, end, agree = {r["tx_hash"] for r in rows if r["action"] == ledger_anchor.CONFIRMED}, time.monotonic() + LONGEST, 0
    while True:
        try:
            chain = ledger_anchor.read_chain(w3, account, rows)
            shown = {a["tx_hash"] for a in ledger_anchor.read_anchors(w3, account, rows, chain)["anchors"]}
            why = f"it shows {len(shown & confirmed)} of {len(confirmed)} roots, and {chain['count']} transactions of the account"
            agree = agree + 1 if confirmed <= shown and chain["count"] == len(shown) else 0
        except Exception as error:
            why, agree = f"{type(error).__name__}: {redact(error)}", 0
        if agree == READS:
            return chain
        if not agree and time.monotonic() >= end:
            raise RuntimeError(f"the node does not show the roots of the ledger ({why}). Nothing was checked, and no root is sent twice")
        time.sleep(PAUSE)


def run(w3, key, before, out):
    """The whole attack. Returns whether every outcome is the expected one, and raises when a check was not completed."""
    from blockchain import ledger_anchor
    from database import audit_db, db
    from tools import verify_poc
    os.makedirs(out, exist_ok=True)
    if not db.all_rows("audit"):
        with open(before, encoding="utf-8") as f, contextlib.closing(sqlite3.connect(db.db_path())) as c, c:
            c.executemany("INSERT INTO audit (event_id, ts, body) VALUES (?,?,?)", [(r["event_id"], r["timestamp"], json.dumps(r)) for r in json.load(f)])
    account = w3.eth.account.from_key(key).address

    def made(action):
        return sum(r["action"] == action and "sequence" in r for r in db.all_rows("audit"))
    # A run that stopped goes on at its step and sends no root twice. The step is read from the confirmed roots, because a
    # request writes its STATE_CHECK row before its DATA_ACCESS row. anchor() sends nothing when its rows have a root.
    if made(ledger_anchor.CONFIRMED) == 0:
        ledger_anchor.anchor(w3, key)
    reading(w3, account)
    for _ in range(made("DATA_ACCESS"), 3):
        refused_request()
    if made(ledger_anchor.CONFIRMED) < 2:
        ledger_anchor.anchor(w3, key)
    if made("DATA_ACCESS") < 4:
        refused_request()
    chain = reading(w3, account)
    os.environ["LEDGER_ANCHOR_ADDRESS"] = account
    ledger = db.all_rows("audit", "rowid")                  # in the order in which they were written: a clock can go back
    summary = {"chain_id": chain["chain_id"], "anchor_account": account, "rows": len(ledger), "roots": [
        {"tx_hash": r["tx_hash"], "block_number": r["block_number"], "root": chain["sent"][r["tx_hash"]]["root"], **r["metadata"]}
        for r in ledger if r["action"] == ledger_anchor.CONFIRMED]}
    outcomes = summary["outcomes"] = {}
    for name, rows in {"ledger": ledger, **{f"attack_{k}": v for k, v in attacks(ledger).items()}}.items():
        path, said, answer = os.path.join(out, name + ".json"), io.StringIO(), {}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1 if name == "ledger" else None)
        with contextlib.redirect_stdout(said):
            code = verify_poc.main_ledger([path], chain=chain, summary=answer)
        with open(os.path.join(out, name + ".txt"), "w", encoding="utf-8") as f:
            f.write(said.getvalue())
        if not answer.get("completed"):
            raise RuntimeError(f"the check of {name}.json could not be completed: {answer.get('error')}")
        expected = "accepted" if name in ("ledger", "attack_after_the_last_root") else "refused"
        outcomes[name] = {"expected": expected, "observed": "refused" if code else "accepted",
                          "found": [line.strip() for line in said.getvalue().splitlines() if line.strip().startswith("[XX]")]}
        print(f"{name}: {outcomes[name]['observed']} (expected: {expected})")
    with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    return all(o["expected"] == o["observed"] for o in outcomes.values())


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m tools.ledger_attack", description="Attack A13 on the chain.")
    parser.add_argument("--before", required=True, help="exported ledger whose rows come before the chain")
    parser.add_argument("--out", required=True, help="folder for the evidence")
    args = parser.parse_args(argv)
    os.environ["HALAH_DB_PATH"] = DATABASE                  # before any module of the ledger is loaded
    from getpass import getpass
    from web3 import Web3
    from blockchain.contract import DEFAULT_RPC, SEPOLIA_CHAIN_ID
    from services.safe_text import redact
    rpc = os.environ.get("RPC_URL", DEFAULT_RPC)
    key = os.environ.get("LEDGER_ANCHOR_KEY") or getpass("Key of the anchor account (it is not written anywhere): ")
    try:
        w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
        if w3.eth.chain_id != SEPOLIA_CHAIN_ID:
            raise RuntimeError("the node does not serve Sepolia")
        return 0 if run(w3, key, args.before, args.out) else 1
    except Exception as error:
        print(f"the run stopped: {redact(error, rpc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
