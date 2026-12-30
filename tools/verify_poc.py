"""Independent verification of a run against E: for every token of the run the commitment c is recomputed from the
opening held in E and compared with the commitment on the token, the guardians' approvals are verified over it, and
every granted access is checked for the requester's signature kept in E and the ConsentVerified event of its
verification. Every recorded tx_hash is also verified against the chain (receipt, block, status).

What the tool checks, in the supervisor's words:

  - Chapter 5, point 13: "What the examiner needs is that each token commits to the consent the guardians signed", so
    the tool must "recompute c from the opening held in E, that is, the canonical specification and the blinding
    value, compare it with the commitment on the token, and report the result for every token of the final run".
    Check 2 below: c recomputed for every token of the contract (a revoked token by the check right after its mint,
    verify_token, since the revocation deletes the opening; a token that E names no consent for fails), and the
    approvals the guardians signed verified over the commitment on the token.
  - Chapter 7, point 5(a): the requester's signature over the public inputs is kept in E "so that an auditor who opens
    the tag can also check that the requester asked". Check 5: the stored requester signature of every GRANTED access.
  - Chapter 7, point 5(b): "every DATA_ACCESS record with the outcome GRANTED carries a ConsentVerified event, and the
    completeness of E rests on the server, which releases data only through Algorithm 6.5". Check 5: a GRANTED row that
    names no verification transaction fails.

Checks 1, 3, 4 and 6 are checked as well: the receipt of every transaction of the ledger, the revocation state of
every token, the token that every revoke names and the time source of every decision. Check 7 is that of Chapter 8,
Section 8.4.1 (attack A13): the chain of the ledger and its roots on the chain.

With CONTRACT_V4_ADDRESS set (ConsentSBTv4, the thesis design) it needs no key: it reads the database
file and the chain, as an auditor does.

    RPC_URL=... CONTRACT_V4_ADDRESS=... VERIFIER_ADDRESS=... HALAH_DB_PATH=... python3 -m tools.verify_poc [--json PATH]

E, the evidence the tool reads, is the database file: the audit ledger and the consent records. The opening of a
commitment, that is the canonical specification of the consent and its blinding value, is held in the consent record
and nowhere on chain, so the record is part of E (decision D25). The checks:

  1. every ledger row with a tx_hash: the receipt is found, its status is 1 and its block is the block of the row (a
     block number is an int or a string of the digits 0 to 9 that Python converts to an int, at most 4300 digits by
     default: any other value is a failed line, never a traceback)
  2. every mint: the ConsentIssued event gives the token and its commitment. The commitment c is recomputed from the
     opening held in E and compared with the commitment on the token (an on-chain read of the token contract), the
     record must still hold the committed values, and every approval recorded for the consent (the guardians'
     signatures over c, Algorithm 5.2) is verified over the commitment on the token with the count of Algorithm 5.2
     (access_service.threshold_check): the count must reach THRESHOLD-MET. The guardian set G and the threshold N of
     the count are read from the record and the opening binds them to c (its guardians digest), so the count is a
     check only while the opening is held. The result is reported for every token on the contract (1 to consentCount):
     a token that E names no consent for (no ONCHAIN_MINT row and no record, or, when E holds an ONCHAIN_MINT row whose
     transaction the chain does not confirm, no ONCHAIN_MINT row confirmed by the chain and no record) is a failed
     check, and so is a token that only a record names (its token_id kept, no ONCHAIN_MINT row confirmed by the chain)
     whose c that record does not recompute. The final run is made on fresh contracts (decision D18: all four deployed
     again, tokens from #1), so such a token was minted outside the system
  3. the revocation state of every token (consents(token).revoked and checkValid) against the local record
  4. every revoke: the ConsentRevoked event names the token of the same consent
  5. every DATA_ACCESS row with the outcome GRANTED: it names a verification transaction (a GRANTED row without one
     fails), the receipt of that transaction (in the block its proof reference names, compared as in check 1) and its
     ConsentVerified event, whose public inputs t, role, purpose, context and tag are those of the row, the request tag
     opened with the requester and the nonce of the row, the requester's signature kept in E (beside the nonce)
     recovers to the key bound to the requester identifier over the seven public inputs of the event and the request
     of the row (requester, consent, scope, nonce), so that the requester asked for this access (Chapter 7, Section
     7.2.2), and the proof read back from the transaction, verified again by a call to the Groth16 verifier
  6. every decision: the STATE_CHECK and DATA_ACCESS rows name the block timestamp as the source of their time.
     A row that names the server clock fails the check. The refused request of a chain that could not be read
     names no time ("unavailable") and passes
  7. the ledger itself (services/ledger_chain.py): every row has its number, its digest over all its fields and the
     digest of the row before it, and every root that the anchor account put on the chain (blockchain/ledger_anchor.py)
     is computed again from the rows. LEDGER_ANCHOR_ADDRESS names that account. The auditor takes it from outside E,
     from the thesis or its owner, because a ledger that was written again would name another one. The number of roots
     is the nonce of the account, so a root that no row opens fails the check, and so does an ONCHAIN_ANCHOR row whose
     root the node does not show for the account. A ledger has one anchor account for its whole life. A row that was
     changed, deleted, inserted or put in another place is named. When every digest after it was made again, the check
     names the rows between the last root that holds and the first that does not. NOT FOUND: a change or a cut after the
     last root that the node shows, and a whole ledger written again before the first root. The check prints how many
     rows no root covers yet, when the ledger passes. The rows from before the chain have no number: the first row of
     the chain covers them together, so a change among them is found and the row is not named, unless its own digest
     shows it. The check needs the whole ledger, so it is left out, with a line that says so, when the caller gives the
     rows

A revocation deletes the opening of the commitment and the link to the token from the local record, the signatures of
the approvals over c included (Algorithm 6.4, decision D16). The commitment of a revoked consent can therefore not be
recomputed at the closing: its token is taken from the mint receipt and its revocation state is compared. Its approvals
are still counted over the commitment on the token, but the count is printed as information ([--]) and is not a check:
without the opening, G and N are those of the record, which the server can rewrite, and nothing binds them to c. With
their signatures deleted no approval verifies, and the line says so: the ledger keeps the signatures in its SIGN_CONSENT
rows. The result of such a token is "not recomputed" (ok null), never a pass. The tokens of the contract are numbered
1 to consentCount (ConsentSBTv4.mintConsent: index + 1), and the closing run ends with the statement of which of them
could not be recomputed and why. A token that E names no consent for is stated there as a failed check ([XX]), with the
status FAILED in the JSON, and the run ends with SOME CHECKS FAILED (exit code 1). So that every token is covered
(decision D25), one token is checked right after its mint, before any revocation deletes the opening, with
verify_token() or

    ... python3 -m tools.verify_poc token <consent id> [--json PATH]

That check fails (exit code 1) whenever it does not recompute c, for instance when a revocation has already deleted the
opening: it must run right after the confirmed mint. As in check 1 of the closing run, every ONCHAIN_MINT row of the
consent that names a transaction is checked: a transaction that is not found or that reverted fails the token, and so
does a mint receipt in another block than the one its row names, and a mint receipt given without its row; a mint
that went to another contract is stated and left out. Every other mint of this contract for the consent that succeeded
must name, in its ConsentIssued event, the token that the record names, as the closing run checks each mint against the
record: a row that names the token of another consent fails the token. A mint receipt must also be a call of the
consent contract, and only the ConsentIssued event that this contract emitted is read from it. Its JSON names the
contract the token was checked against, the chainId of the chain read and its head block, read before the checks (not
the RPC URL, which can hold a key; the text of an error is printed without it). The closing run names the RPC endpoint
by its scheme and host only (https://<host>), on its first line and in its JSON, and prints the text of an error
without the URL. An error that stops a run (the chain cannot be read at its start, where the header and the chain data
are read, or during a check; a client cannot be made; E cannot be read) fails it, in both modes: one failed line with
the text of the error, without the URL, then the RESULT line SOME CHECKS FAILED and the exit code 1, and the JSON holds
the error. It is never a traceback, which would print the URL, and never the exit code 0.

Times in E without a zone (the decision time of a row, the window of a record) are local times of the run, as in the
rest of the prototype: the tool must run in the time zone of the run, which the header names. The approvals and the
request signatures are checked under the CHAIN_ID setting, which the header prints beside the chainId of the chain
read: CHAIN_ID must be the one of the run.

Beside the text, the result is written as JSON: to --json PATH, else to VERIFY_POC_JSON, else beside the database
file the tool reads, HALAH_DB_PATH or data/halah.db (verify_poc.json, or verify_poc_token_<first 8 characters of the
consent id>.json for one token).

Check 7 alone, over an exported ledger (a JSON list of the rows). The rows from before the chain must come first, in the
order of their times, and then the rows of the chain in the order of their numbers:

    RPC_URL=... LEDGER_ANCHOR_ADDRESS=... python3 -m tools.verify_poc ledger audit_ledger.json [--json PATH]

It needs no key and no database. The exit code is 0 only when every check passed. An error of the node, or a node that
does not hold a transaction of the ledger, gives the line "the check could not be completed" and the exit code 1: that is
no answer about the ledger, and the check is made again with another node. An account that has sent nothing on the chain
of the node fails, because no row was then checked against a root, and so do a file without rows and an object that gives
one key twice.

Without CONTRACT_V4_ADDRESS, or with the argument v3, the older contract ConsentSBTv3 is checked as before:

    RPC_URL=... CONTRACT_ADDRESS=... CONTRACT_VERSION=3 HALAH_DB_PATH=... python3 -m tools.verify_poc v3
"""

import json
import os
import sys
from datetime import datetime
from types import SimpleNamespace

from web3 import Web3
from web3.logs import DISCARD

from blockchain.contract import DEFAULT_RPC, ConsentContract, did_to_address
from database import db
from services.safe_text import endpoint, redact


def main_v3():
    c = ConsentContract()
    w3 = c.w3
    print(f"RPC {endpoint(c.rpc)} | chainId {w3.eth.chain_id} | head block {w3.eth.block_number}")
    print(f"Contract {c.address} | code {len(w3.eth.get_code(c.address))} bytes | owner {c.contract.functions.owner().call()}")
    print()
    events = db.all_rows("audit", "ts")
    onchain = [e for e in events if e.get("tx_hash")]
    print(f"Audit ledger: {len(events)} events, {len(onchain)} with a tx_hash")
    ok = True
    for e in onchain:
        try:
            r = w3.eth.get_transaction_receipt(e["tx_hash"])
            match = int(r["blockNumber"]) == int(e["block_number"])
            status = "SUCCESS" if r["status"] == 1 else "REVERTED"
            print(f"  [{'OK' if match and r['status'] == 1 else 'XX'}] {e['action']:<15} {e['tx_hash']} "
                  f"block {r['blockNumber']} (ledger {e['block_number']}) {status} gas {r['gasUsed']} to {r['to']}")
            ok &= match and r["status"] == 1
        except Exception as ex:
            print(f"  [XX] {e['action']} {e['tx_hash']} NOT FOUND: {_error_text(ex, c.rpc)}")
            ok = False
    print()
    consents = db.all_rows("consents")
    for row in consents:
        tid = str(row.get("token_id") or "")
        if not (tid.startswith("SBT-") and tid[4:].isdigit()):
            print(f"Consent {row['consent_id']}: token {tid or '-'} (not anchored)")
            continue
        n = int(tid[4:])
        mint = next((e for e in onchain if e["consent_id"] == row["consent_id"] and e["action"] == "ONCHAIN_MINT"), None)
        mint_to = w3.eth.get_transaction_receipt(mint["tx_hash"])["to"] if mint else None
        if mint_to and mint_to.lower() != c.address.lower():
            print(f"Consent {row['consent_id']} -> token #{n} lives on an older deployment {mint_to} - skipped")
            continue
        try:
            holder = c.contract.functions.ownerOf(n).call()
        except Exception:
            print(f"Consent {row['consent_id']} -> token #{n} does not exist on {c.address} - skipped")
            continue
        rec = c.contract.functions.consents(n).call()
        print(f"Consent {row['consent_id']} -> token #{n}")
        print(f"  ownerOf            {holder}  == did_to_address(patient) {holder == did_to_address(row['patient_did'])}")
        print(f"  requester          {rec[1]}  == did_to_address(doctor)  {rec[1] == did_to_address(row['requester_did'])}")
        print(f"  purposeHash        0x{rec[2].hex()}  == keccak('{row['purpose']}') {rec[2] == Web3.keccak(text=row['purpose'])}")
        print(f"  notBefore/expiry   {rec[3]} / {rec[4]}")
        print(f"  jurisdiction       {rec[5]!r}  revoked(on-chain) {rec[6]}  burnAuth {rec[7]}")
        print(f"  checkValid         {c.check_valid(n)}")
        print(f"  checkValidAt(AU)   {c.check_valid_at(n, 'AU')}   checkValidAt(US) {c.check_valid_at(n, 'US')}")
        print(f"  local ledger state revoked={row.get('revoked')}  (matches chain: {bool(row.get('revoked')) == bool(rec[6])})")
        ok &= bool(row.get("revoked")) == bool(rec[6])
    print()
    print("RESULT:", "ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# ConsentSBTv4 and the decision verifier
# ---------------------------------------------------------------------------
class _Report:
    """The lines of the check. One failed line fails the whole check."""

    def __init__(self, out):
        self.out, self.checks, self.failed = out, 0, 0

    def line(self, good, text):
        self.checks += 1
        self.failed += 0 if good else 1
        self.out(f"  [{'OK' if good else 'XX'}] {text}")
        return bool(good)

    def result(self):
        """The two closing lines, and whether every check passed."""
        self.out(f"{self.checks} checks, {self.failed} failed")
        self.out("RESULT: " + ("ALL CHECKS PASSED" if self.failed == 0 else "SOME CHECKS FAILED"))
        return self.failed == 0

    def summary(self):
        return {"checks": self.checks, "failed": self.failed, "passed": self.failed == 0,
                "result": "ALL CHECKS PASSED" if self.failed == 0 else "SOME CHECKS FAILED"}


def _same(a, b):
    return isinstance(a, str) and isinstance(b, str) and a.lower() == b.lower()


def _chain_token(row):
    """The number of the ConsentSBTv4 token that a local record names, or None."""
    tid = str(row.get("token_id") or "")
    return int(tid[4:]) if tid.startswith("SBT-") and tid[4:].isdigit() and row.get("token_address") else None


def _record(row):
    """The consent record of a row of the database file, in the form the services read a stored consent
    (database/consent_db): a Consent with every field the row does not carry at its default."""
    from models.consent import Consent
    try:
        return Consent(**{k: v for k, v in row.items() if k in Consent.__dataclass_fields__})
    except TypeError:
        return SimpleNamespace(**row)


def _issued_token(token, receipt):
    """(token number, commitment) of the one ConsentIssued event that the consent contract (token.address) emitted in a
    mint receipt, or (None, None). process_receipt decodes every log of the receipt whatever contract emitted it (web3
    8), so the logs of any other contract, another ConsentSBTv4 deployment among them, are left out first."""
    own = dict(receipt, logs=[log for log in receipt["logs"] if _same(log["address"], token.address)])
    issued = token.contract.events.ConsentIssued().process_receipt(own, errors=DISCARD)
    if len(issued) != 1:
        return None, None
    return int(issued[0]["args"]["tokenId"]), int(issued[0]["args"]["commitment"])


def _ledger_block(value):
    """The block number that a ledger row names, or None when it names none or a value that is not a block number (the
    row then fails the comparison with its receipt, as one that names another block). A block number is an int, or a
    string of the digits 0 to 9 only: 7.9 and "7.9" are not block numbers, and are not cut down to block 7, nor is a
    boolean, an empty string or a string with a sign or a space. Nor is a string of more digits than Python converts to
    an int (4300 by default, sys.int_info.default_max_str_digits): int() refuses it with a ValueError, which would
    otherwise stop the run with a traceback in place of a failed line."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return int(value)
    if isinstance(value, str) and value and value.isascii() and value.isdigit():
        try:
            return int(value)
        except ValueError:                      # more digits than int() converts: no block number
            return None
    return None


def _error_text(error, *rpc):
    """The text of an error without the RPC URL: a connection error of web3 or requests can name the URL, or its host
    with its path, and the path, the query or the user part of a provider URL can hold its key. Every URL in the text
    is reduced to its scheme and host, and the parts of each endpoint in `rpc` (the endpoints of the clients) and of the
    RPC_URL setting that can hold a key are hidden (services/safe_text.redact, the one rule of the application, its
    tools and the evidence)."""
    return redact(error, *rpc)


BLOCK_TIME = "block-timestamp"

# Why the commitment of a token could not be recomputed from the opening held in E, in the closing statement.
NOT_RECOMPUTED_REVOKED = ("the opening was deleted with the revocation (Algorithm 6.4); only the check right after the "
                          "mint (verify_token) recomputes it")
NOT_RECOMPUTED_LATE = "the opening was deleted with the revocation (Algorithm 6.4) before this check ran"
NOT_RECOMPUTED_NO_OPENING = "the local record holds no opening although the consent is not revoked"
NOT_RECOMPUTED_NO_RECORD = "the local record of this consent is missing"
NOT_RECOMPUTED_UNREADABLE = "the token could not be read from the contract"
NOT_RECOMPUTED_MISMATCH = "the opening held in E does not hash to the commitment on the token"
NOT_RECOMPUTED_NOT_NAMED = "E names no consent for this token (no ONCHAIN_MINT row and no record)"
# The same, when E holds an ONCHAIN_MINT row whose transaction the chain does not confirm (its receipt is not found, it
# reverted, or it went to this contract without its ConsentIssued event): no row of E that the chain confirms names the
# token, whatever token the unconfirmed row was meant for.
NOT_RECOMPUTED_NOT_CONFIRMED = "E names no consent for this token (no ONCHAIN_MINT row confirmed by the chain and no record)"
# A token that only a local record names (its token_id kept), with no ONCHAIN_MINT row confirmed by the chain, and whose
# c the record does not recompute: nothing in E that the chain confirms, nor the recomputation, ties a consent to it.
NOT_RECOMPUTED_RECORD_ONLY = ("only the local record names this token (no ONCHAIN_MINT row confirmed by the chain) and c "
                              "could not be recomputed from it")

# The status of one token: its commitment recomputed and every check of it passed, one check of it failed, or no check
# failed but c was not recomputed from the opening held in E (never a pass).
TOKEN_PASSED, TOKEN_FAILED, TOKEN_NOT_RECOMPUTED = "PASSED", "FAILED", "NOT RECOMPUTED"

# The header line that says what the tool checks, in the words of the supervisor (Chapter 5, point 13; Chapter 7, point 5),
# and the checks of the ledger beside them (checks 1, 3, 4 and 6).
WHAT_IS_CHECKED = ("What is checked (Chapter 5, point 13; Chapter 7, point 5): for every token of the contract, c "
                   "recomputed from the opening held in E and compared with the commitment on the token (a revoked token by "
                   "the check right after its mint, verify_token, since the revocation deletes the opening), so that each "
                   "token commits to the consent the guardians signed, and the guardians' approvals verified over that "
                   "commitment; for every DATA_ACCESS record with the outcome GRANTED, the ConsentVerified event it carries "
                   "and the requester's signature kept in E, so that an auditor who opens the tag can also check that the "
                   "requester asked. Chapter 7, point 5(b): \"every DATA_ACCESS record with the outcome GRANTED carries a "
                   "ConsentVerified event, and the completeness of E rests on the server, which releases data only through "
                   "Algorithm 6.5\". Checked as well: the receipt of every transaction of the ledger, the revocation state "
                   "of every token, the token that every revoke names and the time source of every decision")


def time_sources(events):
    """Check 6, as data: (the STATE_CHECK and DATA_ACCESS rows that name the source of their time, those among them
    that name another source than the block timestamp). A DATA_ACCESS row with the source "unavailable" is the
    refusal of a request whose chain could not be read: no time was used for it, so it is not among the second."""
    named, other = [], []
    for e in events:
        m = e.get("metadata") if isinstance(e.get("metadata"), dict) else {}
        if e.get("action") == "DATA_ACCESS":
            source = m.get("time_source")
        elif e.get("action") == "STATE_CHECK":
            source = (m.get("time") or {}).get("source") if isinstance(m.get("time"), dict) else m.get("time_source")
        else:
            continue
        if source is None:
            continue
        named.append(e)
        if source != BLOCK_TIME and not (e["action"] == "DATA_ACCESS" and source == "unavailable"):
            other.append({"event_id": e.get("event_id"), "action": e["action"], "consent_id": e.get("consent_id"),
                          "timestamp": e.get("timestamp"), "time_source": source})
    return named, other


def _receipts(w3, events, report, summary=None, rpc=None):
    """Check 1: the receipt of every ledger row that names a transaction. `rpc` is the endpoint of the client, hidden
    in the text of an error as the RPC_URL setting is. Returns tx_hash -> receipt."""
    found = {}
    for e in events:
        entry = {"action": e.get("action"), "consent_id": e.get("consent_id"), "tx_hash": e["tx_hash"],
                 "ledger_block": e.get("block_number"), "found": False, "block": None, "status": None, "ok": False}
        try:
            r = w3.eth.get_transaction_receipt(e["tx_hash"])
        except Exception as ex:
            entry["ok"] = report.line(False, f"{e['action']:<15} {e['tx_hash']} NOT FOUND: {_error_text(ex, rpc)}")
            if summary is not None:
                summary.setdefault("receipts", []).append(entry)
            continue
        found[e["tx_hash"]] = r
        same_block = _ledger_block(e.get("block_number")) == int(r["blockNumber"])
        entry.update(found=True, block=int(r["blockNumber"]), status=int(r["status"]))
        entry["ok"] = report.line(same_block and r["status"] == 1,
                                  f"{e['action']:<15} {e['tx_hash']} block {r['blockNumber']} (ledger {e.get('block_number')}) "
                                  f"{'SUCCESS' if r['status'] == 1 else 'REVERTED'} gas {r['gasUsed']} to {r['to']}")
        if summary is not None:
            summary.setdefault("receipts", []).append(entry)
    return found


def approvals_over_token(record, commitment):
    """The count of Algorithm 5.2 over the commitment on the token (decision D25): every approval recorded for the
    consent is verified against the key bound to its guardian over `commitment` (the commitment read from the token
    contract), with the count of access_service.threshold_check, which also compares the current commitment of the
    record with the one the record stores (COMMITMENT-NOT-CURRENT when a committed field was changed). The guardian set
    G and the threshold N of the count are those of the record. They are bound to c only through the opening (its
    guardians digest): the count verifies the approvals only while the opening is held and the record still holds the
    committed values. The approvals of a revoked consent, whose record has lost its commitment and its opening, are
    counted over the commitment on the token all the same, but against a G and an N that the server can rewrite: that
    count is information, not verification (_check_token does not count it as a check). The revocation deleted their
    signatures with the link to the token (decision D16), so none of them verifies. Returns the dict of
    threshold_check."""
    from services import access_service, commitment_service, identity_service
    verify = identity_service.approval_verifier(record, commitment=commitment_service.commitment_hex(commitment))
    return access_service.threshold_check(record, verify=verify)


def _token_result(consent_id, n):
    """The result of one token as data, before any check of it: failed until a check says otherwise."""
    return {"consent_id": consent_id, "token": n, "commitment_on_chain": None, "event_commitment_matches": None,
            "opening_held": None, "recomputed": None, "record_holds_committed_values": None, "record_names_token": None,
            "not_recomputed_because": None, "approvals": None, "revocation": None, "ok": False, "status": TOKEN_FAILED}


def _token_status(result, failed):
    """ok and status of one token: False / FAILED when one check of it failed, True / PASSED when none failed and c was
    recomputed from the opening held in E, None / NOT RECOMPUTED otherwise (never a pass without the recomputation)."""
    if failed:
        result.update(ok=False, status=TOKEN_FAILED)
    elif result.get("recomputed") is True:
        result.update(ok=True, status=TOKEN_PASSED)
    else:
        result.update(ok=None, status=TOKEN_NOT_RECOMPUTED)
    return result


def _check_token(token, n, row, report, event_commitment=None, at_mint=False):
    """Checks 2 and 3 for one token: the commitment against the opening held in E, the approvals over the commitment
    on the token, and the revocation state. `at_mint` is the check of one token right after its mint (verify_token):
    there a commitment that cannot be recomputed because the revocation deleted the opening is a failed line, while at
    the closing it is stated and the token is "not recomputed". Returns the result of the token as data."""
    from services import access_service, commitment_service
    out = report.out
    failed_before = report.failed
    result = _token_result((row or {}).get("consent_id"), n)
    try:
        stored = token.consent_of(n)
        valid = token.check_valid(n)
    except Exception as ex:
        report.line(False, f"token #{n} could not be read from {token.address}: {_error_text(ex, getattr(token, 'rpc', None))}")
        result["not_recomputed_because"] = NOT_RECOMPUTED_UNREADABLE
        return result
    result["commitment_on_chain"] = commitment_service.commitment_hex(stored["commitment"])
    if event_commitment is not None:
        result["event_commitment_matches"] = report.line(
            stored["commitment"] == event_commitment,
            f"commitment on chain {commitment_service.commitment_hex(stored['commitment'])} == commitment of the ConsentIssued event")
    if row is None:
        report.line(False, NOT_RECOMPUTED_NO_RECORD)
        result["not_recomputed_because"] = NOT_RECOMPUTED_NO_RECORD
        return result
    record = _record(row)
    opening = row.get("commitment_opening")
    result["opening_held"] = bool(opening)
    if opening:
        try:
            recomputed = commitment_service.open_commitment(opening)
        except Exception:
            recomputed = None
        result["recomputed"] = report.line(recomputed is not None and recomputed == stored["commitment"],
                                           "commitment recomputed from the opening held in E (canonical specification and "
                                           "blinding value of the consent record) == commitment on the token")
        if not result["recomputed"]:
            result["not_recomputed_because"] = NOT_RECOMPUTED_MISMATCH
        result["record_holds_committed_values"] = report.line(commitment_service.opening_matches_consent(record, opening),
                                                              "the local record still holds the values that were committed")
        try:
            holder = token.contract.functions.ownerOf(n).call()
        except Exception:
            holder = None
        result["record_names_token"] = report.line(row.get("token_id") == f"SBT-{n}" and _same(holder, row.get("token_address")),
                                                   f"the local record names token #{n} and its per-consent address {holder}")
    elif row.get("revoked") and at_mint:
        result["not_recomputed_because"] = NOT_RECOMPUTED_LATE
        report.line(False, f"token #{n}: c was not recomputed from the opening held in E ({NOT_RECOMPUTED_LATE}); "
                           "this check must run before any revocation deletes the opening")
    elif row.get("revoked"):
        out("  [--] the opening and the link to the token were deleted with the revocation: the commitment cannot be "
            "recomputed at the closing (only the check right after the mint can), and the revocation state is compared")
        result["not_recomputed_because"] = NOT_RECOMPUTED_REVOKED
    else:
        result["recomputed"] = report.line(False, NOT_RECOMPUTED_NO_OPENING)
        result["not_recomputed_because"] = NOT_RECOMPUTED_NO_OPENING
    # Decision D25: every approval recorded for the consent, verified over the commitment on the token. G and N are read
    # from the record, and the opening binds them to c (its guardians digest): the count is a check only while the
    # opening is held. Without it the count rests on a G and an N that the server can rewrite (SEC1), so it is printed
    # as information and not counted as a check.
    try:
        count = approvals_over_token(record, stored["commitment"])
    except Exception as ex:
        count = {"result": "ERROR", "reason": f"the count could not be made: {_error_text(ex, getattr(token, 'rpc', None))[:120]}",
                 "threshold": None, "approvals_recorded": [], "approvals_counted": [], "approvals_not_counted": []}
    counted, not_counted = list(count.get("approvals_counted") or []), list(count.get("approvals_not_counted") or [])
    met = count.get("result") == access_service.APPROVAL_THRESHOLD_MET
    bound = bool(opening) and result["recomputed"] is True and result["record_holds_committed_values"] is True
    text = (f"approvals over the commitment on the token: {len(counted)} of N={count.get('threshold')} recorded approvals verify "
            f"({', '.join(counted) or 'none'}" + (f"; not verified: {', '.join(not_counted)}" if not_counted else "")
            + f") -> {count.get('result')}" + (f", {count.get('reason')}" if count.get("reason") else ""))
    result["approvals"] = {"result": count.get("result"), "reason": count.get("reason"), "threshold": count.get("threshold"),
                           "recorded": list(count.get("approvals_recorded") or []), "counted": counted,
                           "not_counted": not_counted, "bound_to_commitment": bound, "checked": bool(opening), "ok": None}
    if opening:
        result["approvals"]["ok"] = report.line(met, text)
    elif row.get("revoked") and not any(isinstance(e, dict) and e.get("signature")
                                        for e in (getattr(record, "signature_data", None) or {}).values()):
        # decision D16: the revocation deleted the signatures of the approvals over c with the link to the token
        out(f"  [--] not a check: {text}; the revocation deleted the signatures of the approvals over c with the link to "
            "the token (Algorithm 6.4, decision D16), and the ledger keeps them in its SIGN_CONSENT rows")
    else:
        out(f"  [--] not a check: {text}; G and N are those of the record and are not bound to c without the opening")
    local = bool(row.get("revoked"))
    result["revocation"] = {"chain_revoked": stored["revoked"], "check_valid": valid, "local_revoked": local}
    result["revocation"]["ok"] = report.line(stored["revoked"] == local and valid == (not local),
                                             f"revocation state: chain revoked={stored['revoked']} checkValid={valid} | local revoked={local}")
    return _token_status(result, report.failed > failed_before)


def _row_inputs(e, record):
    """The public inputs of the decision proof that a DATA_ACCESS row determines, as name -> the values the
    ConsentVerified event may carry: t is the decision time of the row, the role is the clinician role of every request
    (CONSENT_ROLE), the purpose is the purpose of the row, the context is the context of the row (the context claim of
    the requester's credential), or 0 for a consent that names no context (it permits every context, and the statement
    then carries 0), and the tag is the request tag of the proof reference. A value the row does not give is left out,
    and the event fails on it."""
    from services import commitment_service as cs
    metadata = e.get("metadata") if isinstance(e.get("metadata"), dict) else {}
    reference = metadata.get("proof_reference") if isinstance(metadata.get("proof_reference"), dict) else {}
    expected = {}
    for name, value in (("t", lambda: cs.unix_seconds(metadata.get("decision_time"))),
                        ("role", lambda: cs.role_code(cs.CONSENT_ROLE)),
                        ("purpose", lambda: cs.purpose_code(e.get("purpose"))),
                        ("context", lambda: cs.context_code(metadata.get("context"))),
                        ("tag", lambda: int(reference.get("tag")))):
        try:
            expected[name] = {value()}
        except (TypeError, ValueError):
            pass
    if record is not None and not (getattr(record, "jurisdiction", None) or ""):
        expected.setdefault("context", set()).add(0)
    return expected


def _requester_signed(e, reference, args):
    """The requester's signature kept in E, rebuilt over the row (requester, consent, scope, nonce) and the seven
    public inputs of the ConsentVerified event: (recovers to the key bound to the requester identifier, the signer)."""
    from services import identity_service as ids
    kept = reference.get("reference") if isinstance(reference.get("reference"), dict) else {}
    signature, nonce = kept.get("signature"), kept.get("nonce")
    try:
        public = {name: int(args[name]) for name in ids.REQUEST_PUBLIC_INPUTS}
        typed = ids.request_typed_data(e["actor_did"], e["consent_id"], e.get("scope"), nonce, public)
    except (KeyError, TypeError, ValueError):
        return False, None
    if not isinstance(signature, str) or not signature:
        return False, None
    return bool(ids.verify_request_signature(e["actor_did"], typed, signature)), ids.recover_request_signer(typed, signature)


def _check_verification(verifier, e, report, record=None):
    """Check 5 for one granted request: the verification transaction that its proof reference names, the event and its
    public inputs against the row, the tag, the requester's signature and the proof read back. `record` is the consent
    record of the row, when there is one (whether the consent names a context). Returns the result of the row as data."""
    from services import commitment_service
    metadata = e.get("metadata") if isinstance(e.get("metadata"), dict) else {}
    reference = metadata.get("proof_reference") if isinstance(metadata.get("proof_reference"), dict) else {}
    tx, label = reference.get("tx_hash"), f"DATA_ACCESS {str(e.get('event_id'))[:8]} by {e.get('actor_did')}"
    result = {"event_id": e.get("event_id"), "requester": e.get("actor_did"), "consent_id": e.get("consent_id"),
              "scope": e.get("scope"), "tx_hash": tx, "verification_found": False, "receipt_ok": False,
              "public_inputs": None, "event_ok": False, "tag_opens": False, "signature_verified": False, "signer": None,
              "reverified": False, "ok": False}
    if not tx:
        report.line(False, f"{label}: GRANTED without a verification transaction (proof reference {metadata.get('proof_reference')!r})")
        return result
    if verifier is None:
        report.line(False, f"{label}: VERIFIER_ADDRESS is not set, so the verification {tx} cannot be checked")
        return result
    try:
        r = verifier.w3.eth.get_transaction_receipt(tx)
    except Exception as ex:
        report.line(False, f"{label}: verification {tx} NOT FOUND: {_error_text(ex, getattr(verifier, 'rpc', None))}")
        return result
    result["verification_found"] = True
    # the block the proof reference names, compared as in check 1: a value that is not a block number (none, 7.9, "7.9",
    # a word) is a failed line, never a traceback
    result["receipt_ok"] = report.line(
        r["status"] == 1 and _ledger_block(reference.get("block_number")) == int(r["blockNumber"]) and _same(r["to"], verifier.address),
        f"{label}: verification {tx} block {r['blockNumber']} (ledger {reference.get('block_number')}) "
        f"{'SUCCESS' if r['status'] == 1 else 'REVERTED'} gas {r['gasUsed']} to {r['to']}")
    events = verifier.contract.events.ConsentVerified().process_receipt(r, errors=DISCARD)
    args = dict(events[0]["args"]) if len(events) == 1 else {}
    result["public_inputs"] = {k: (int(v) if not isinstance(v, bool) else v) for k, v in args.items()} or None
    try:
        tag = int(reference.get("tag"))
    except (TypeError, ValueError):
        tag = None
    # the public inputs of the event against the row: t, role, purpose, context and tag (the two roots are checked by
    # the verifier contract against the roots of the consent contract, and the requester's signature covers them)
    expected = _row_inputs(e, record)
    differ = [name for name in ("t", "role", "purpose", "context", "tag")
              if name not in args or int(args[name]) not in expected.get(name, ())]
    result["event_ok"] = report.line(
        args.get("result") is True and not differ,
        f"  ConsentVerified event: result {args.get('result')}, its t, role, purpose, context and tag are those of the "
        f"ledger row (t {args.get('t')})" + (f"; not those of the row: {', '.join(differ)}" if differ else ""))
    nonce = (reference.get("reference") or {}).get("nonce") if isinstance(reference.get("reference"), dict) else None
    result["tag_opens"] = report.line(tag is not None and nonce is not None and commitment_service.open_tag(tag, e["actor_did"], nonce),
                                      "  the request tag opens to the requester of the row with the recorded nonce")
    # Chapter 7, Section 7.2.2: the requester's signature kept in E beside the nonce, over the public inputs of the
    # event and the request of the row, recovers to the key bound to the requester identifier: the requester asked.
    result["signature_verified"], result["signer"] = _requester_signed(e, reference, args)
    report.line(result["signature_verified"],
                f"  the requester's signature kept in E recovers to the key bound to {e.get('actor_did')} over the public inputs "
                f"of the event and the request of the row (signer {result['signer']})")
    try:
        submitted = verifier.submitted_proof(tx)
        again = verifier.reverify(submitted["proof"], submitted["publicSignals"])
    except Exception:
        again = False
    result["reverified"] = report.line(again, "  the proof read back from the transaction verifies again (call to the Groth16 verifier)")
    result["ok"] = all(result[k] for k in ("receipt_ok", "event_ok", "tag_opens", "signature_verified", "reverified"))
    return result


def _time_zone():
    """The local time zone the tool runs in: the zone in which it reads the times of E that carry none."""
    now = datetime.now().astimezone()
    return f"{now.tzname()}, UTC{now.strftime('%z')}"


def _chain_data(token):
    """What the result was read against, as data: the consent contract, the chainId of the chain read (w3.eth.chain_id),
    its head block, the CHAIN_ID under which the signatures are checked and the local time zone. The RPC URL is not part
    of it: it can hold the key of an RPC provider."""
    from services import identity_service
    w3 = token.w3
    return {"consent_contract": token.address, "chain_id": int(w3.eth.chain_id), "head_block": int(w3.eth.block_number),
            "signature_chain_id": int(identity_service.CHAIN_ID), "time_zone": _time_zone()}


def _header(token, verifier, report):
    out = report.out
    w3 = token.w3
    # the closing run names the RPC endpoint on its first line by its scheme and host only: its path or its query can
    # hold the key of an RPC provider, and the text goes into the evidence of the run
    header = {"rpc": endpoint(token.rpc), **_chain_data(token)}
    header.update(consent_count=token.consent_count(), verifier_contract=None)
    out(f"RPC {header['rpc']} | chainId {header['chain_id']} | head block {header['head_block']} | signatures checked under "
        f"CHAIN_ID {header['signature_chain_id']}" + ("" if header["signature_chain_id"] == header["chain_id"] else
                                                      " (not the chainId of the chain read: CHAIN_ID must be the one of the run)"))
    out(f"ConsentSBTv4 {token.address} | code {len(w3.eth.get_code(token.address))} bytes | "
        f"owner {token.contract.functions.owner().call()} | consentCount {header['consent_count']}")
    if verifier is not None:
        status = verifier.status()
        header["verifier_contract"] = verifier.address
        out(f"ConsentDecisionVerifier {verifier.address} | code {len(w3.eth.get_code(verifier.address))} bytes | "
            f"Groth16 verifier {status['proof_verifier']}")
        report.line(_same(status["consent_token"], token.address), "the decision verifier reads its roots from this consent contract")
    out("E is the audit ledger and the consent records of the database file: the opening of a commitment (the canonical "
        "specification and the blinding value) is held in the consent record")
    out(f"Times in E without a zone are local times of the run: the tool must run in the time zone of the run "
        f"(it runs in {header['time_zone']})")
    out(WHAT_IS_CHECKED)
    return header


def _not_recomputed_statement(tokens, report, count=None, unconfirmed_mints=0):
    """The closing statement: which tokens of the contract had their commitment recomputed from the opening held in E,
    and which could not be recomputed and why. `count` is consentCount: the tokens of the contract are 1 to count
    (ConsentSBTv4.mintConsent, tokenId = index + 1). A token among them that E names no consent for (no ONCHAIN_MINT row
    and no record) is a failed check: the result is reported for every token of the final run (decision D25), and the
    final run is made on fresh contracts (decision D18: all four deployed again, tokens from #1), so such a token was
    minted outside the system. It is added to `tokens` with the status FAILED. `unconfirmed_mints` is the number of
    ONCHAIN_MINT rows of E whose transaction the chain does not confirm as a mint: when there is one, the reason of such
    a token says that no row confirmed by the chain names it (NOT_RECOMPUTED_NOT_CONFIRMED), since E does hold a row.
    Returns the list of the tokens not recomputed, with the reason."""
    out = report.out
    unnamed = NOT_RECOMPUTED_NOT_CONFIRMED if unconfirmed_mints else NOT_RECOMPUTED_NOT_NAMED
    done = {t["token"] for t in tokens if t["recomputed"] is True}
    checked = {t["token"] for t in tokens if t.get("token") is not None}
    every = range(1, count + 1) if count is not None else sorted(checked)
    out(f"Commitments recomputed from the opening held in E: {len(done)} of the {len(every)} tokens on the contract"
        + (" (every token)" if every and all(n in done for n in every) else ""))
    missing = []
    for t in tokens:
        if t["recomputed"] is True:
            continue
        why = t["not_recomputed_because"] or "the opening could not be used"
        # the statement is information ([--]); a token that failed a check is said to have failed, so that the marker
        # is not read as its result (its failed line is above, and counted there)
        out(f"  [--] token #{t['token']} of consent {t['consent_id']}: not recomputed: {why}"
            + ("; the token FAILED (its failed check is above)" if t.get("status") == TOKEN_FAILED else ""))
        missing.append({"consent_id": t["consent_id"], "token": t["token"], "why": why})
    for n in every:
        if n not in checked:
            report.line(False, f"token #{n}: not recomputed: {unnamed}, so no consent the guardians signed can be "
                               "compared with it")
            missing.append({"consent_id": None, "token": n, "why": unnamed})
            tokens.append(dict(_token_result(None, n), not_recomputed_because=unnamed, mint_tx=None, mint_block=None))
    return missing


def verify_token(token, row, n=None, mint=None, out=print, summary=None, mint_row=None):
    """One token right after its mint (decision D25), before any revocation deletes the opening. `token` is a
    read-only client of blockchain/contract_v4.ConsentContractV4, `row` the consent record as the database file holds
    it, `n` the token number (default: the one the record names) and `mint` the receipt of its mint when the caller
    has it: the receipt must be a call of this consent contract, and the ConsentIssued event that the contract emitted
    in it gives the token and the commitment the mint wrote. `mint_row` is the ONCHAIN_MINT row of the ledger that the
    receipt was found from: the receipt must be in the block that the row names and its status must be 1, as in check 1
    of the closing run, or the token fails. A mint receipt given without its row fails as well, since nothing of E is
    there to compare it with. The JSON of the token records the mint (its transaction, whether its receipt was found,
    the contract it went to, its block and status, the block of its ledger row, and ok: whether the receipt passed the
    comparison, false when no ledger row was given). The checks are those of the closing run for one token: the
    commitment recomputed from the opening held in E against the commitment on the token, the record, the approvals
    over the commitment on the token and the revocation state. A token whose c is not recomputed from the opening held
    in E fails the check, whatever the cause (a revocation that already deleted the opening included): this check never
    passes without the recomputation. Prints through `out`, fills `summary` (a dict) when given, with the contract, the
    chainId and the head block it was read against (read before the checks; not the RPC URL), and returns True when
    every check passed. The final-run tool calls it after each confirmed mint, with the receipt and its ONCHAIN_MINT row,
    so that every token of the run is recomputed, also those revoked later, and takes a False as a failed check."""
    report, chain = _Report(out), _chain_data(token)          # what the token is checked against, before the checks
    result = _verify_token(token, row, report, n=n, mint=mint, mint_row=mint_row)
    passed = report.result()
    _token_summary(summary, chain, result, report)
    return passed


def _mint_entry(tx_hash, ledger_block, receipt=None):
    """One mint as data: its transaction, whether its receipt was found, the contract it went to, its block and status,
    the block of its ledger row, and ok (a receipt that was not found is not ok; the others are compared by the caller)."""
    found = receipt is not None
    return {"tx_hash": tx_hash, "found": found, "to": receipt["to"] if found else None,
            "block": int(receipt["blockNumber"]) if found else None, "status": int(receipt["status"]) if found else None,
            "ledger_block": ledger_block, "ok": None if found else False}


def _verify_token(token, row, report, n=None, mint=None, mint_row=None):
    """verify_token on the report of its caller: a failed line already on it (an ONCHAIN_MINT row of the consent that
    verify_token_of checked first) fails the token as well. Returns the result of the token as data."""
    out = report.out
    event_commitment, block, minted = None, None, None
    cid = (row or {}).get("consent_id")
    if mint is not None:
        minted = _mint_entry(Web3.to_hex(mint["transactionHash"]), None, mint)
        block = minted["block"]
        here = _same(mint["to"], token.address)
        if not here:                            # a mint of another contract is no mint of this token
            minted["ok"] = report.line(False, f"Consent {cid}: the mint receipt it was given went to {mint['to']}, not to the "
                                              f"consent contract {token.address}")
        issued, event_commitment = _issued_token(token, mint)
        if issued is None:
            report.line(False, f"Consent {cid}: the mint receipt it was given carries no ConsentIssued event of {token.address}")
        n = issued if issued is not None else n
        if mint_row is not None:                    # check 1 of the closing run, for the mint of this token
            ledger = mint_row.get("block_number")
            minted["ledger_block"] = ledger
            same = report.line(_ledger_block(ledger) == block and mint["status"] == 1,
                               f"Consent {cid}: mint {minted['tx_hash']} block {block} (ledger {ledger}) "
                               f"{'SUCCESS' if mint['status'] == 1 else 'REVERTED'}")
            minted["ok"] = same and here
        else:                                       # nothing of E to compare the receipt with: never a pass
            minted["ok"] = report.line(False, f"Consent {cid}: mint {minted['tx_hash']} block {block}: a mint receipt without "
                                              "its ONCHAIN_MINT row in E cannot be compared")
    if n is None:
        n = _chain_token(row) if row else None
    if n is None:
        report.line(False, f"Consent {cid}: no token to check (the record names none and no mint receipt was given)")
        result = {"consent_id": cid, "token": None, "recomputed": None, "not_recomputed_because": "the consent names no token",
                  "ok": False, "status": TOKEN_FAILED}
    else:
        out(f"Consent {cid} -> token #{n}" + (f" (mint in block {block})" if block is not None else "") + ", checked at its mint")
        result = _check_token(token, n, row, report, event_commitment=event_commitment, at_mint=True)
        if result.get("recomputed") is not True and report.failed == 0:           # never a pass without the recomputation
            report.line(False, f"token #{n}: c was not recomputed from the opening held in E "
                               f"({result.get('not_recomputed_because') or 'the opening could not be used'}); "
                               "this check must run before any revocation deletes the opening")
        _token_status(result, report.failed > 0)        # one token: a failed line of its mint fails the token as well
    if minted is not None:
        result["mint"] = minted
    return result


def _token_summary(summary, chain, result, report):
    """The JSON of the check of one token, in `summary` when given: what it was checked against (`chain`, read before
    the checks), the result of the token, the token when its c was not recomputed and why, and how the checks ended."""
    if summary is None:
        return
    summary.update(mode="token", **chain, token=result,
                   not_recomputed=[] if result.get("recomputed") is True else
                   [{"consent_id": result.get("consent_id"), "token": result.get("token"),
                     "why": result.get("not_recomputed_because")}])
    summary.update(report.summary())


def _mint_rows(token, consent_id, events, report, row=None):
    """Check 1 of the closing run for the ONCHAIN_MINT rows of one consent that name a transaction (token mode). A
    transaction that is not found is a failed line that names the row and the error (without the RPC URL). Of the
    receipts that are found, the one the token is checked with is the last that went to this contract and succeeded,
    else the last that went to it (verify_token then fails it on its status). Every other receipt is compared with its
    row as in check 1 (its block and its status), and one that went to another contract is stated ([--]) and left out,
    as the closing run leaves it out. One that went to this contract and succeeded is a mint of this contract as well:
    as in checks 2 of the closing run, the token its ConsentIssued event names is compared with the token that the
    record `row` names, and a row whose event names another token, or no token, fails. Returns (the receipt the token is
    checked with, its row, the rows as data with None in the place of that row), or (None, None, ...) when no receipt of
    this contract was found."""
    rows = [e for e in events if e.get("action") == "ONCHAIN_MINT" and e.get("consent_id") == consent_id and e.get("tx_hash")]
    receipts = {}
    for i, e in enumerate(rows):
        try:
            receipts[i] = token.w3.eth.get_transaction_receipt(e["tx_hash"])
        except Exception as ex:
            receipts[i] = ex
    here = [i for i, r in receipts.items() if not isinstance(r, Exception) and _same(r["to"], token.address)]
    chosen = next((i for i in reversed(here) if receipts[i]["status"] == 1), here[-1] if here else None)
    entries = []
    for i, e in enumerate(rows):
        r, ledger = receipts[i], e.get("block_number")
        if i == chosen:
            entries.append(None)                # its entry is the mint of the token (verify_token)
            continue
        if isinstance(r, Exception):
            entry = _mint_entry(e["tx_hash"], ledger)
            report.line(False, f"Consent {consent_id}: ONCHAIN_MINT {e['tx_hash']} (ledger {ledger}) NOT FOUND: "
                               f"{_error_text(r, getattr(token, 'rpc', None))}")
            entries.append(entry)
            continue
        entry = _mint_entry(e["tx_hash"], ledger, r)
        entry["ok"] = report.line(_ledger_block(ledger) == entry["block"] and r["status"] == 1,
                                  f"Consent {consent_id}: ONCHAIN_MINT {e['tx_hash']} block {entry['block']} (ledger {ledger}) "
                                  f"{'SUCCESS' if r['status'] == 1 else 'REVERTED'} to {r['to']}")
        if not _same(r["to"], token.address):
            entry["skipped"] = "the mint went to another contract"
            report.out(f"  [--] Consent {consent_id}: the mint {e['tx_hash']} went to another contract ({r['to']}) - skipped")
        elif r["status"] == 1:
            # a second mint of this contract for the consent: the token it names must be the token the record names,
            # as the closing run checks each mint against the record (a row that names the token of another consent fails)
            issued, _ = _issued_token(token, r)
            named = (row or {}).get("token_id")
            entry["token"] = issued
            entry["ok"] = report.line(issued is not None and named == f"SBT-{issued}",
                                      f"Consent {consent_id}: ONCHAIN_MINT {e['tx_hash']}: its ConsentIssued event names "
                                      + (f"token #{issued}" if issued is not None else "no token of this contract")
                                      + f" | the local record names {named or 'no token'}") and entry["ok"]
        entries.append(entry)
    if chosen is None:
        return None, None, entries
    return receipts[chosen], rows[chosen], entries


def verify_token_of(token, consent_id, events, consents, out=print, summary=None):
    """verify_token for the consent named on the command line: its record from the consent records and its mint from
    the ledger. Every ONCHAIN_MINT row of the consent that names a transaction is checked as in check 1 of the closing
    run (_mint_rows): a transaction that is not found or that reverted fails the token, and so does a mint receipt in
    another block than its row (verify_token, mint_row); a mint that went to another contract is stated and left out.
    The token is checked with the receipt of the last mint of this contract that succeeded (else of the last one that
    went to it, which its status fails), else from the token that the record names. Every other mint of this contract
    that succeeded must name the token that the record names, or the token fails. In the JSON, token.mint is the mint
    the token was checked with, else the last row whose transaction was not found, and token.mint_rows lists every
    ONCHAIN_MINT row of the consent with its outcome."""
    report, chain = _Report(out), _chain_data(token)          # what the token is checked against, before the checks
    row = next((r for r in consents if r.get("consent_id") == consent_id), None)
    if row is None:
        report.line(False, f"Consent {consent_id}: no local record")
        result = {"consent_id": consent_id, "token": None, "recomputed": None,
                  "not_recomputed_because": NOT_RECOMPUTED_NO_RECORD, "ok": False, "status": TOKEN_FAILED}
    else:
        mint, mint_row, entries = _mint_rows(token, consent_id, events, report, row=row)
        result = _verify_token(token, row, report, mint=mint, mint_row=mint_row)
        if entries:
            result["mint_rows"] = [entry if entry is not None else result.get("mint") for entry in entries]
            lost = [entry for entry in entries if entry is not None and entry["found"] is False]
            if mint is None and lost:
                result["mint"] = lost[-1]
    passed = report.result()
    _token_summary(summary, chain, result, report)
    return passed


def check_ledger(rows, report, w3=None, account=None, places=False, chain=None):
    """Check 7: the chain of the whole ledger `rows`, and its roots on the chain of `w3` when `account`, the anchor
    account, is given. `chain` is a reading of the chain (ledger_anchor.read_chain) in place of `w3`. Returns the result
    as data."""
    from blockchain.ledger_anchor import CONFIRMED, SUBMITTED, NodeIncomplete, read_anchors
    from services import ledger_chain
    try:
        chain = read_anchors(w3, account, rows, chain) if account else {"anchors": [], "missing": [], "unsent": []}
    except NodeIncomplete:                                 # what the rows show by themselves is said before the check stops
        for fault in ledger_chain.check(rows, places=places)["faults"]:
            report.line(False, f"{fault['kind']}: {fault['text']}")
        raise
    result = ledger_chain.check(rows, chain["anchors"], places=places)
    last, failed_before = result["last"], report.failed
    report.out(f"Chain of the ledger: {result['chained']} rows of {result['rows']}" + (f", 0 to {last}" if last is not None else "")
               + (f". {result['old_rows']} rows from before the chain" if result["old_rows"] else ""))
    for fault in result["faults"]:
        report.line(False, f"{fault['kind']}: {fault['text']}")
    placed = ", and stands in its place in the file" if places else ""
    if result["old_rows"] and not result["faults"]:
        report.line(True, "every row from before the chain matches its own digest, which covers six fields and no other row" + placed)
    if result["chained"] and not result["faults"]:
        report.line(True, "every row has its number, its digest and the digest of the row before it" + placed)
    for a in result["anchors"]:
        covers = (f"the rows 0 to {a['covers'] - 1}" if a["covers"] else "the rows from before the chain") if a["holds"] else "its rows"
        report.line(a["holds"], f"root {a['nonce']} in block {a['block_number']} ({a['block_time_utc']}, {a['tx_hash']}) "
                                f"{'is the root of ' + covers if a['holds'] else 'is not the root of its rows'}")
    for n in chain["missing"]:
        report.line(False, f"cut: root {n} of {account} is on the chain and no row of the ledger opens it. The row that "
                           f"opens it is missing or changed (last row of the ledger: {last})")
    shown = [a["tx_hash"] for a in result["anchors"]]
    for r in rows if account else ():
        if r.get("action") == CONFIRMED and r.get("tx_hash") not in shown:
            report.line(False, f"root not found: {ledger_chain._words(r)} says that {r.get('tx_hash')} put a root on the chain, and the "
                               f"node shows no such root of {account}. It serves another chain, or it is behind, or the account is not "
                               "the one of this ledger, or a row was changed")
    if chain["unsent"]:
        report.out(f"  [--] {len(chain['unsent'])} {SUBMITTED} rows name a transaction that the chain does not hold for the account")
    if account and report.failed > failed_before:
        report.out("  [--] the rows that no root covers are not counted, because the ledger does not pass")
    elif account and not result["anchors"]:
        report.out(f"  [--] the node shows no root of {account}: a ledger written again as a whole is not found")
    elif account:
        open_rows = result["chained"] - result["covered"]
        report.out(f"  [--] rows that no root covers yet: {open_rows}. A change or a cut there, with new digests, is not found")
    elif any(r.get("action") == SUBMITTED for r in rows):
        report.line(False, "the ledger names roots on the chain and LEDGER_ANCHOR_ADDRESS is not set: they were not checked")
    elif rows:
        report.out("  [--] no anchor account (LEDGER_ANCHOR_ADDRESS): a ledger written again as a whole is not found")
    return {**{k: v for k, v in result.items() if k != "anchors"}, "anchor_account": account, "missing_roots": chain["missing"],
            "roots": [{k: v for k, v in a.items() if k != "salt"} for a in result["anchors"]]}


def main_ledger(argv, w3=None, chain=None, summary=None):
    """Check 7 alone, over an exported ledger. An error stops it as a failed run, as in main. `chain` is a reading of the
    chain (ledger_anchor.read_chain) that takes the place of the node. `summary` (a dict), when given, is filled with the
    result as data: "completed" is False when an error stopped the check, which is then no answer about the ledger."""
    json_path = _json_path(argv, None)
    account, rpc = os.environ.get("LEDGER_ANCHOR_ADDRESS"), os.environ.get("RPC_URL", DEFAULT_RPC)
    report, data = _Report(print), {"mode": "ledger", "file": os.path.basename(argv[0]) if argv else None, "completed": False}
    twice = []

    def object_of(pairs):                                  # json.load takes the last of two equal keys and says nothing
        if len(dict(pairs)) < len(pairs):
            twice.append(dict(pairs).get("event_id"))
        return dict(pairs)
    try:
        with open(argv[0] if argv else "", encoding="utf-8") as f:
            rows = json.load(f, object_pairs_hook=object_of)
        if not isinstance(rows, list):
            raise ValueError("the file does not hold a list of rows")
        if account and chain is None:
            from blockchain.ledger_anchor import read_chain
            chain = read_chain(w3 or Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30})), account, rows)
        print(f"Ledger {data['file']}: {len(rows)} rows" + (f" | chainId {chain['chain_id']} | head block {chain['head_block']}" if account else ""))
        if not rows:
            report.line(False, "the file holds no row: every row was deleted, or this is not the export of a ledger")
        for event in twice:
            report.line(False, f"repeated: a key stands twice in one object of the file{f' (event {str(event)[:8]})' if event else ''}. Two programs "
                               "can read two different values from it, and the digests cover the last one")
        data["ledger_chain"] = check_ledger(rows, report, account=account, places=True, chain=chain)
        if account and not data["ledger_chain"]["roots"] and not data["ledger_chain"]["missing_roots"]:
            report.line(False, f"the anchor account was given, and {account} has sent nothing on chain {chain['chain_id']}: no row was "
                               "checked against a root. Is this the account of the ledger, and the chain of its roots?")
        data["completed"] = True
    except Exception as error:
        data["error"] = _error_text(f"{type(error).__name__}: {error}", rpc)
        report.line(False, "the check could not be completed: " + data["error"])
    passed = report.result()
    data.update(report.summary())
    if summary is not None:
        summary.update(data)
    write_json(json_path, data)
    return 0 if passed else 1


def verify_v4(token, events, consents, verifier=None, out=print, summary=None, whole_ledger=False):
    """The check for ConsentSBTv4. `token` and `verifier` are read-only clients of blockchain/contract_v4
    (ConsentContractV4, DecisionVerifierContract), `events` the rows of the audit ledger in order and `consents` the
    consent records, both as the database file holds them. Prints through `out`, fills `summary` (a dict) with the
    result as data when given, and returns True when every check passed. Check 7 needs every row of the ledger:
    `whole_ledger` says that `events` holds them."""
    w3 = token.w3
    report = _Report(out)
    data = {"mode": "closing", **_header(token, verifier, report)}
    out("")

    onchain = [e for e in events if e.get("tx_hash")]
    out(f"Audit ledger: {len(events)} events, {len(onchain)} with a tx_hash")
    data["ledger"] = {"events": len(events), "with_tx_hash": len(onchain)}
    receipts = _receipts(w3, onchain, report, summary=data, rpc=getattr(token, "rpc", None))
    out("")

    # Checks 2 and 3: every token, from its mint receipt, against the local record.
    records = {row["consent_id"]: row for row in consents}
    tokens, results = {}, []
    # The ONCHAIN_MINT rows whose transaction the chain does not confirm as a mint: its receipt is not found, it
    # reverted (both failed in check 1), or it went to this contract and carries no ConsentIssued event of it (failed
    # below). The closing statement names them in the reason of a token that no row and no record names.
    unconfirmed = 0
    for e in onchain:
        if e.get("action") != "ONCHAIN_MINT":
            continue
        r, cid = receipts.get(e["tx_hash"]), e.get("consent_id")
        if r is None or r["status"] != 1:
            unconfirmed += 1
            if r is None:
                continue
        if not _same(r["to"], token.address):
            out(f"Consent {cid}: the mint {e['tx_hash']} went to another contract ({r['to']}) - skipped")
            tokens.setdefault(cid, None)
            continue
        n, event_commitment = _issued_token(token, r)
        if n is None:
            unconfirmed += 1 if r["status"] == 1 else 0              # a reverted one is counted above
            report.line(False, f"Consent {cid}: the mint {e['tx_hash']} carries no ConsentIssued event")
            continue
        tokens[cid] = n
        out(f"Consent {cid} -> token #{n} (mint in block {r['blockNumber']})")
        result = _check_token(token, n, records.get(cid), report, event_commitment=event_commitment)
        result.update(consent_id=cid, mint_tx=e["tx_hash"], mint_block=int(r["blockNumber"]))
        results.append(result)
    for row in consents:
        cid = row["consent_id"]
        if cid in tokens:
            continue
        n = _chain_token(row)
        if n is not None:                       # recorded from the chain without its mint transaction (Sync)
            out(f"Consent {cid} -> token #{n} (no mint transaction in the ledger)")
            tokens[cid] = n
            result = _check_token(token, n, row, report)
            result.update(mint_tx=None, mint_block=None)
            if result["status"] == TOKEN_NOT_RECOMPUTED:
                # Named by the record alone (its token_id kept), which the server can rewrite: no row of E that the
                # chain confirms names this token and its c is not recomputed, so no consent the guardians signed can be
                # compared with it. It fails as a token that E names no consent for (decision D25).
                why = f"{NOT_RECOMPUTED_RECORD_ONLY} ({result['not_recomputed_because'] or 'the opening could not be used'})"
                report.line(False, f"token #{n} of consent {cid}: not recomputed: {why}, so no consent the guardians signed "
                                   "can be compared with it")
                result["not_recomputed_because"] = why
                _token_status(result, True)
            results.append(result)
        else:
            out(f"Consent {cid}: token {row.get('token_id') or '-'} (not anchored on this contract)")
    data["tokens"] = results
    data["not_recomputed"] = _not_recomputed_statement(results, report, count=data["consent_count"],
                                                       unconfirmed_mints=unconfirmed)
    out("")

    # Check 4: every revoke names the token of its consent.
    data["revocations"] = []
    for e in onchain:
        if e.get("action") != "ONCHAIN_REVOKE" or e["tx_hash"] not in receipts:
            continue
        r, cid = receipts[e["tx_hash"]], e.get("consent_id")
        if not _same(r["to"], token.address):
            out(f"  [--] ONCHAIN_REVOKE {e['tx_hash']} went to another contract ({r['to']}) - skipped")
            continue
        revoked = [int(x["args"]["tokenId"]) for x in token.contract.events.ConsentRevoked().process_receipt(r, errors=DISCARD)]
        ok = report.line(len(revoked) == 1 and tokens.get(cid) is not None and revoked[0] == tokens[cid],
                         f"ONCHAIN_REVOKE {e['tx_hash']}: ConsentRevoked names token {revoked} == token #{tokens.get(cid)} of consent {cid}")
        data["revocations"].append({"tx_hash": e["tx_hash"], "consent_id": cid, "tokens_named": revoked, "token_of_consent": tokens.get(cid), "ok": ok})

    # Check 5: every granted request. Each one was verified on chain, or the row fails (Chapter 7, Section 7.8: every
    # DATA_ACCESS record with the outcome GRANTED carries a ConsentVerified event).
    data["accesses"] = []
    for e in events:
        if e.get("action") == "DATA_ACCESS" and e.get("result") == "GRANTED":
            row = records.get(e.get("consent_id"))           # the row as it is stored: a missing jurisdiction is none
            data["accesses"].append(_check_verification(verifier, e, report, record=SimpleNamespace(**row) if row else None))
    out("")

    # Check 6: with a chain configured every decision is taken at the block timestamp, never at the server clock.
    decided, other = time_sources(events)
    for row in other:
        report.line(False, f"time source: {row['action']} {str(row['event_id'])[:8]} of consent {row['consent_id']} "
                           f"({row['timestamp']}) names {row['time_source']}, not the block timestamp")
    if not other:
        report.line(True, f"time source: the {len(decided)} STATE_CHECK and DATA_ACCESS rows that name one name the block timestamp")
    data["time_sources"] = {"rows": len(decided), "other": other}
    out("")

    # Check 7: the chain of the ledger and its roots on the chain.
    if whole_ledger:
        data["ledger_chain"] = check_ledger(events, report, w3, os.environ.get("LEDGER_ANCHOR_ADDRESS"))
    else:
        out("  [--] the chain of the ledger was not checked: the rows were given by the caller")
    passed = report.result()
    data.update(report.summary())
    if summary is not None:
        summary.update(data)
    return passed


def _json_path(argv, name):
    """Where the JSON result goes: --json PATH (taken out of argv), else VERIFY_POC_JSON, else `name` beside the database
    file the tool reads (HALAH_DB_PATH, or data/halah.db), else nowhere (a database in memory). With `name` None only the
    argument is looked at."""
    if "--json" in argv:
        at = argv.index("--json")
        path = argv[at + 1] if at + 1 < len(argv) else ""
        del argv[at:at + 2]
        if path:
            return path
    if name is None:
        return None
    if os.environ.get("VERIFY_POC_JSON"):
        return os.environ["VERIFY_POC_JSON"]
    database = db.db_path()
    if database and database != ":memory:":
        return os.path.join(os.path.dirname(os.path.abspath(database)), name)
    return None


def write_json(path, summary):
    """The result as data, beside the text."""
    if not path:
        return None
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, default=str)
    return path


def _run_stopped(error, one, token=None, verifier=None, consent_id="", out=print):
    """A run that could not be completed: an error of the chain (at the start of the run, where the header and the
    chain data are read, or during a check), of a client that could not be made, or of E that could not be read. The run
    fails, never a pass: one failed line with the text of the error and the RESULT line, and no traceback, which would
    print the RPC URL (an HTTP error of requests names it in full, "401 Client Error: ... for url: https://<host>/v3/<key>",
    and a connection error names its path, "Max retries exceeded with url: /v3/<key>"). The text of the error is passed
    through _error_text with the endpoints of the clients. Returns the JSON of the run: the error, the consent contract,
    the consent in token mode, and in the closing run the endpoint by its scheme and host only (as on its first line)."""
    text = _error_text(f"{type(error).__name__}: {error}", getattr(token, "rpc", None), getattr(verifier, "rpc", None))
    out(f"  [XX] the run could not be completed: {text}")
    out("RESULT: SOME CHECKS FAILED")
    data = {"mode": "token" if one else "closing", "consent_contract": getattr(token, "address", None), "error": text,
            "completed": False, "passed": False, "result": "SOME CHECKS FAILED"}
    if one:
        data["consent_id"] = consent_id
    else:
        data["rpc"] = endpoint(getattr(token, "rpc", None) or os.environ.get("RPC_URL"))
    return data


def main(argv=None, token=None, verifier=None, events=None, consents=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["ledger"]:
        return main_ledger(argv[1:])
    if "v3" in argv or not (token is not None or os.environ.get("CONTRACT_V4_ADDRESS")):
        return main_v3()
    json_argument = _json_path(argv, None)                 # --json PATH is taken out of argv first
    one = bool(argv) and argv[0] == "token"
    consent_id = argv[1] if one and len(argv) > 1 else ""
    json_path = json_argument or _json_path([], f"verify_poc_token_{consent_id[:8] or 'none'}.json" if one else "verify_poc.json")
    if json_path:
        print(f"JSON result: {json_path}")             # written when the checks are done; the last line stays the RESULT
    summary = {}
    # The clients, E and the checks: an error of any of them stops the run as a failed run (_run_stopped), with its text
    # printed without the RPC URL, never as a traceback and never with the exit code 0.
    try:
        from blockchain.contract_v4 import ConsentContractV4, DecisionVerifierContract
        token = token or ConsentContractV4(read_only=True)
        if verifier is None and os.environ.get("VERIFIER_ADDRESS"):
            verifier = DecisionVerifierContract(w3=token.w3, read_only=True)        # the same connection as the token client
        whole_ledger = events is None
        events = db.all_rows("audit", "ts") if whole_ledger else events
        consents = db.all_rows("consents") if consents is None else consents
        if one:
            ok = verify_token_of(token, consent_id, events, consents, summary=summary)
        else:
            ok = verify_v4(token, events, consents, verifier, summary=summary, whole_ledger=whole_ledger)
    except Exception as error:
        ok, summary = False, _run_stopped(error, one, token=token, verifier=verifier, consent_id=consent_id)
    try:
        write_json(json_path, summary)
    except OSError as error:                                 # the checks were made: the text says how they ended
        print(f"the JSON result could not be written to {json_path}: {error}", file=sys.stderr)
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
