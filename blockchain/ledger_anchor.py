'''
Anchor of the Audit Ledger for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-12-29

Puts the root of the audit ledger on the chain (thesis Section 8.4.1, attack A13), and reads the roots back for the
independent verification tool. services/ledger_chain.py gives the formulas.

A root goes on chain as the input of a transaction, the 32 bytes and nothing else, from the anchor account to itself
with the value 0. There is no contract for it, and the four contracts of the build stay as they are. The anchor account
is used for nothing else, so its nonce is the number of roots on the chain: the verification tool asks the node for that
number and fails when the ledger does not open every one of them. A cut at the end of the ledger is found in this way.
A ledger has one anchor account for its whole life: roots from a second one would not be found under the first.

    python3 -m blockchain.ledger_anchor                  one root now
    python3 -m blockchain.ledger_anchor --every 60       a root every 60 minutes, until it is stopped

Nothing is sent when no row was added since the last root, or when the ledger does not pass its own check first.

    RPC_URL             JSON-RPC endpoint (default: public Sepolia node)
    LEDGER_ANCHOR_KEY   key of the anchor account (test funds only). It is asked for when it is not set, it is never
                        written, and it is not kept in the .env file, so the application never holds it
    HALAH_DB_PATH       the database that holds the ledger (default data/halah.db)

Each root leaves two rows in the ledger. ANCHOR_LEDGER is written before the transaction is sent, with the salt, the
number of rows it covers and the hash of the signed transaction, so a root can be opened also when the command stops
before the receipt comes.
ONCHAIN_ANCHOR is written when the receipt is there, as ONCHAIN_MINT is for a mint.
'''
import argparse
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from getpass import getpass

from eth_utils import to_checksum_address
from web3 import Web3
from web3.exceptions import TransactionNotFound

from blockchain.contract import DEFAULT_RPC, SEPOLIA_CHAIN_ID, explorer_tx
from blockchain.contract_v4 import _send_lock
from services import ledger_chain
from services.safe_text import redact
from services.time_source import transaction_times

SUBMITTED, CONFIRMED = "ANCHOR_LEDGER", "ONCHAIN_ANCHOR"
GAS = 60_000                 # a fixed limit above the cost of 32 bytes of input: what is not used is not charged


class NotAnchored(RuntimeError):
    """No root was sent. The message is one plain sentence that says why."""


class NodeIncomplete(RuntimeError):
    """The node does not hold a transaction that the ledger names. This is no answer about the ledger."""


def _details(row):
    return row["metadata"] if isinstance(row.get("metadata"), dict) else {}


def read_chain(w3, account, rows):
    """One reading of the chain, for read_anchors: how many transactions `account` has sent, and each transaction that an
    ANCHOR_LEDGER row of `rows` names, None when the node shows it in no block. The number is read first, so a root that is
    mined during the reading is not one that the ledger does not open."""
    account, sent = to_checksum_address(account), {}
    chain = {"account": account, "chain_id": int(w3.eth.chain_id), "head_block": int(w3.eth.block_number),
             "count": int(w3.eth.get_transaction_count(account)), "sent": sent}
    for tx_hash in (_details(r).get("anchor_tx") for r in rows if r.get("action") == SUBMITTED):
        if not ledger_chain._bytes32(tx_hash) or tx_hash in sent:
            continue
        try:
            tx = w3.eth.get_transaction(tx_hash)
        except TransactionNotFound:
            tx = None
        if tx is None or tx.get("blockNumber") is None:
            sent[tx_hash] = None
            continue
        block = w3.eth.get_block(tx["blockNumber"])
        sent[tx_hash] = {
            "from": tx["from"], "nonce": int(tx["nonce"]), "block_number": int(tx["blockNumber"]),
            "block_time_utc": datetime.fromtimestamp(int(block["timestamp"]), timezone.utc).isoformat(), "root": Web3.to_hex(tx["input"])}
    return chain


def read_anchors(w3, account, rows, chain=None):
    """Every root that `account` has put on the chain, against the rows of the whole ledger. Returns {"anchors": the
    roots that a row opens, in the order of the chain, for ledger_chain.check, "missing": the nonces that no row names,
    "unsent": the ANCHOR_LEDGER rows whose transaction the chain does not hold for this account}. `chain` is a reading of
    read_chain for the same transactions, and no node is asked then. Raises NodeIncomplete when the account has sent the
    transaction with the nonce that a row names and the node does not hold that transaction."""
    account, found, unsent, unknown = to_checksum_address(account), {}, [], []
    chain = chain or read_chain(w3, account, rows)
    if chain["account"] != account:
        raise ValueError(f"the reading of the chain is one of {chain['account']} and not of {account}")
    for row in (r for r in rows if r.get("action") == SUBMITTED):
        m = _details(row)
        named = ledger_chain._bytes32(m.get("anchor_tx")) is not None
        sent = chain["sent"][m["anchor_tx"]] if named else None
        if sent is None or sent["from"] != account:
            unsent.append(row)
            if named and sent is None and m.get("account") == account:
                unknown.append(m)
            continue
        found[sent["nonce"]] = {"nonce": sent["nonce"], "tx_hash": m["anchor_tx"], "block_number": sent["block_number"],
                                "block_time_utc": sent["block_time_utc"], "covers": m.get("covers"), "salt": m.get("salt"),
                                "root": sent["root"]}
    missing = [n for n in range(chain["count"]) if n not in found]
    for m in unknown:
        if m.get("nonce") in missing:              # not so when a later row opens that nonce: the first one was never sent
            raise NodeIncomplete(f"the node does not hold transaction {m['anchor_tx']}, which the ledger names for root {m['nonce']} of "
                                 f"{account}: use a node with the full history. When no node holds it, no row of the ledger opens that root")
    return {"anchors": [found[n] for n in sorted(found)], "missing": missing, "unsent": unsent}


def anchor(w3, private_key):
    """Put the root of the ledger on the chain now. Returns its ONCHAIN_ANCHOR row, or None when no row was added since
    the last root. Raises NotAnchored when a root must not be sent."""
    from database import audit_db, db
    account = w3.eth.account.from_key(private_key)
    with _send_lock(account.address):
        if w3.eth.get_transaction_count(account.address, "pending") > w3.eth.get_transaction_count(account.address):
            raise NotAnchored("a transaction of the anchor account is still pending: start the command again when it is confirmed")
        rows = db.all_rows("audit", "ts")
        chain = read_anchors(w3, account.address, rows)
        if chain["missing"]:
            raise NotAnchored(f"the account {account.address} has sent {len(chain['missing'])} transactions that this ledger does "
                              "not open: a ledger needs an anchor account of its own, or rows of this ledger are missing")
        state = ledger_chain.check(rows, chain["anchors"])
        if state["faults"]:
            raise NotAnchored("the ledger does not pass its own check: " + state["faults"][0]["text"])
        confirmed = {r.get("tx_hash") for r in rows if r.get("action") == CONFIRMED}
        for a in chain["anchors"]:                              # a command that stopped before the receipt came
            if a["tx_hash"] not in confirmed:
                _confirm(audit_db, w3.eth.get_transaction_receipt(a["tx_hash"]), a["covers"])
        new = [r for r in rows if r.get("sequence", -1) >= state["covered"] and r["action"] not in (SUBMITTED, CONFIRMED)]
        if not new and (chain["anchors"] or not rows):
            return None

        covers, salt = state["chained"], "0x" + secrets.token_hex(32)
        root = ledger_chain.root(salt, covers, state["head"])
        tip = w3.eth.max_priority_fee
        tx = {"from": account.address, "to": account.address, "value": 0, "data": root, "chainId": w3.eth.chain_id,
              "nonce": w3.eth.get_transaction_count(account.address), "maxPriorityFeePerGas": tip,
              "maxFeePerGas": 2 * w3.eth.get_block("latest")["baseFeePerGas"] + tip, "gas": GAS}
        signed = account.sign_transaction(tx)
        tx_hash = Web3.to_hex(signed.hash)
        audit_db.log(actor_did="System", actor_role="AuditLedger", action=SUBMITTED, patient_did=None, consent_id=None,
                     metadata={"covers": covers, "salt": salt, "root": root, "account": account.address, "nonce": tx["nonce"],
                               "anchor_tx": tx_hash})
        submitted_at = time.time()
        w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=240)
    return _confirm(audit_db, receipt, covers, submitted_at=submitted_at, confirmed_at=time.time())


def _confirm(audit_db, receipt, covers, **times):
    tx_hash = Web3.to_hex(receipt["transactionHash"])
    return audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action=CONFIRMED, patient_did=None, consent_id=None,
                        tx_hash=tx_hash, block_number=int(receipt["blockNumber"]),
                        metadata={"covers": covers, "gas_used": int(receipt["gasUsed"]), "explorer_tx": explorer_tx(tx_hash),
                                  "times": transaction_times(times)})


def main(argv=None, w3=None):
    parser = argparse.ArgumentParser(prog="python3 -m blockchain.ledger_anchor",
                                     description="Put the root of the audit ledger on the chain.")
    parser.add_argument("--every", type=float, metavar="MINUTES", help="go on, with a root every MINUTES minutes")
    every = parser.parse_args(argv).every
    rpc = os.environ.get("RPC_URL", DEFAULT_RPC)
    key = os.environ.get("LEDGER_ANCHOR_KEY") or getpass("Key of the anchor account (it is not written anywhere): ")
    code = 0
    try:
        w3 = w3 or Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
        expected = int(os.environ.get("CHAIN_ID") or SEPOLIA_CHAIN_ID)
        if w3.eth.chain_id != expected:
            raise NotAnchored(f"the node serves chain {w3.eth.chain_id} and CHAIN_ID is {expected}")
        try:
            address = w3.eth.account.from_key(key).address
        except Exception:                                       # its text could name a part of what was typed
            raise NotAnchored("the key of the anchor account is not a usable key") from None
        print(f"Anchor account: LEDGER_ANCHOR_ADDRESS={address}")
        while True:
            try:
                row = anchor(w3, key)
                print(f"{datetime.now().isoformat(timespec='seconds')} " + (
                    "no new row since the last root: nothing was sent" if row is None else
                    f"root of the first {row['metadata']['covers']} rows of the chain in block {row['block_number']}: {row['metadata']['explorer_tx']}"))
                code = 0
            except Exception as error:
                if not every:
                    raise
                print(f"no root now: {redact(error, rpc)}", file=sys.stderr)
                code = 1
            if not every:
                return code
            time.sleep(every * 60)
    except KeyboardInterrupt:
        return code
    except Exception as error:
        print(f"no root was sent: {redact(error, rpc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
