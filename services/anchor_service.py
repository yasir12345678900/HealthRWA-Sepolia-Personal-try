"""Navigation-proof anchoring + chain reconciliation. anchor_async(): background mint that writes the
ledger itself. reconcile(): back-fills a consent that was minted on-chain but never recorded locally.
anchor_again(): a mint submitted again ("Anchor now"), after a lookup of the commitment on chain.
2026-12-12 (decision D9): in on-chain mode a consent becomes ACTIVE when the receipt of its mint is confirmed
(state_service.token_confirmed). A raised, reverted or missing receipt is recorded FAILED with its reason, the
job is marked failed, and the record keeps the local identifier, so the consent stays PENDING_TOKEN.
2026-12-17 (decision D13): the token of a consent revoked while its mint was under way is revoked by the job, retried
until it confirms, with the chain read before each retry.
2026-12-17 (decision D16): the receipt of the mint that a job keeps names the token, its per-consent address and the
commitment c beside the consent. It is a link held outside the audit ledger, so a revocation deletes it with the link in
the consent record once the token is revoked on chain (forget_receipt).
2026-12-22 (decisions D22 and D27): the ONCHAIN_MINT row of a confirmed mint keeps the times of its transaction as the
client of the chain took them (times: submitted_at, just before the signed transaction was sent, and confirmed_at, just
after its receipt, time_source.transaction_times), as the proof reference of a verification keeps those of the
verification. A row written from the chain (reconcile) has none: the job that writes it did not send the mint."""
import logging, os, threading
from services import blockchain_service as bc
from services.time_source import transaction_times
from services.safe_text import redact      # the text of an error of the chain is kept and logged without the RPC endpoint
log = logging.getLogger("halah.anchor")
_JOBS = {}; _LOCK = threading.Lock()
ZERO = "0x0000000000000000000000000000000000000000"

def _is_real(token_id):
    t = str(token_id or ""); return t.startswith("SBT-") and t[4:].isdigit()

def job_status(consent_id):
    return _JOBS.get(consent_id)

def forget_receipt(consent):
    """Algorithm 6.4, step 4 (decision D16): the job of the consent and the receipt of its mint are dropped, as the
    link to the token that is held outside the consent record. revocation_service calls it as delete_link once the
    token is revoked on chain. A job that is still running is kept, so its mint is not submitted twice: it records the
    mint and completes the revocation itself (_revoke_if_withdrawn), which calls this again."""
    with _LOCK:
        j = _JOBS.get(consent.consent_id)
        if j is not None and j.get("status") != "running":
            del _JOBS[consent.consent_id]

def receipt_failure(r):
    """Why the result of a mint does not confirm a token, or None for a confirmed mint: a missing receipt, a
    reverted receipt (status 0), or a receipt that names no token."""
    if not isinstance(r, dict) or r.get("status") is None:
        return "no receipt of the mint transaction was returned"
    if r.get("status") != 1:
        return f"the mint transaction reverted (receipt status {r.get('status')})"
    if r.get("token_id") is None:
        return "the receipt of the mint names no token"
    return None

def anchor_async(consent, audit_db, consent_db):
    cid = consent.consent_id
    with _LOCK:
        j = _JOBS.get(cid)
        if j and j.get("status") == "running": return j
        job = {"status": "running", "consent_id": cid}; _JOBS[cid] = job
    def run():
        try:
            r = bc.mint_consent(consent)
            failure = receipt_failure(r)
            if failure is None:                    # Algorithm 5.3: the token is recorded on a confirmed receipt only
                consent.token_id = f"SBT-{r['token_id']}"
                consent_db.update(consent)
            r = r if isinstance(r, dict) else {}
            meta = {"token_id": r.get("token_id"), "gas_used": r.get("gas_used"), "explorer_tx": r.get("explorer_tx"), "async": True}
            if failure is not None:
                meta["error"] = failure
            else:
                meta["times"] = transaction_times(r)       # the submit-to-confirmation time of the mint (decision D27)
            audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT",
                         patient_did=consent.patient_did, consent_id=cid, scope=consent.scope, purpose=consent.purpose,
                         result="SUCCESS" if failure is None else "FAILED", tx_hash=r.get("tx_hash"),
                         block_number=r.get("block_number"), metadata=meta)
            if failure is not None:
                # a failed job can be submitted again from the Guardian screen
                job.update(status="failed", result=r, error=failure)
                return
            job.update(status="done", result=r)
        except Exception as e:
            log.warning("async anchor failed for %s: %s", cid, redact(e))
            audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT",
                         patient_did=consent.patient_did, consent_id=cid, result="FAILED", metadata={"error": redact(e)[:300], "async": True})
            job.update(status="failed", error=redact(e)[:300])
            return
        _revoke_if_withdrawn(consent)
    threading.Thread(target=run, daemon=True, name=f"anchor-{cid[:8]}").start()
    return job

def _revoke_if_withdrawn(consent):
    """A consent that was revoked while its mint was under way (Algorithm 6.4): the token that the mint issued is
    revoked on chain at once, the link to it is deleted from the record, and the outcome is recorded in the ledger
    as a REVOCATION_COMPLETION record. The time is the time of the chain. The keys were destroyed by the revocation
    already. The revoke is retried in this job until it confirms, with the chain read before each retry (decision
    D13); a job that stops before it leaves the step pending for Complete Revocation."""
    if not getattr(consent, "revoked", False) or not bc.has_chain_token(consent): return
    try:
        from services import revocation_service
        t = bc.chain_time()
        revocation_service.complete_revocation(consent, onchain_revoke=bc.revoke_onchain, now=t["time"], time_label=t["source"],
                                               delete_link=forget_receipt,
                                               onchain_read=bc.revocation_on_chain)
    except Exception as e:
        log.warning("the revocation of %s could not be completed after its mint: %s", consent.consent_id, redact(e))

def find_onchain_tokens(consent, lookback_blocks=60000):
    from blockchain.contract import did_to_address
    c = bc.chain.ConsentContract(); w3 = c.w3
    patient = did_to_address(consent.patient_did); requester = did_to_address(consent.requester_did); expiry = bc._expiry_ts(consent)
    exp_idx = 4 if c.has_v3() else 3  # v3 struct: (patient, requester, purposeHash, notBefore, expiry, ...)
    out = []
    for e in c.contract.events.Transfer().get_logs(from_block=max(0, w3.eth.block_number - lookback_blocks)):
        if e["args"]["from"] != ZERO: continue
        tid = int(e["args"]["tokenId"]); rec = c.contract.functions.consents(tid).call()
        if rec[0] == patient and rec[1] == requester and int(rec[exp_idx]) == expiry:
            out.append((tid, w3.to_hex(e["transactionHash"]), int(e["blockNumber"])))
    return out

def find_onchain_token_v4(consent, lookback_blocks=60000):
    """ConsentSBTv4: the token of a consent is found by the commitment of the record, the only consent data on chain.
    Returns (token id, per-consent address, tx hash, block number) or None. The transaction of the mint is read from
    the ConsentIssued event. When the node does not serve that query, the token is still returned, without it."""
    if not getattr(consent, "commitment", None): return None
    c = bc.token_client(read_only=True)
    tid = c.token_of_commitment(consent.commitment)
    if tid is None: return None
    tx = blk = None
    try:
        first = max(int(os.environ.get("CONTRACT_V4_DEPLOY_BLOCK") or 0), c.w3.eth.block_number - lookback_blocks, 0)
        for e in c.contract.events.ConsentIssued().get_logs(from_block=first, argument_filters={"tokenId": tid}):
            tx, blk = c.w3.to_hex(e["transactionHash"]), int(e["blockNumber"])
    except Exception as e:
        log.warning("could not read the ConsentIssued event of token %s: %s", tid, redact(e))
    return tid, c.contract.functions.ownerOf(tid).call(), tx, blk

def _reconcile_v4(consent, audit_db, consent_db, found=None):
    found = found or find_onchain_token_v4(consent)
    if not found: return {"status": "none"}
    tid, address, tx, blk = found
    consent.token_id = f"SBT-{tid}"; consent.token_address = address; consent_db.update(consent)
    audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT", patient_did=consent.patient_did,
                 consent_id=consent.consent_id, scope=consent.scope, purpose=consent.purpose, result="SUCCESS", tx_hash=tx, block_number=blk,
                 metadata={"token_id": tid, "reconciled_from_chain": True, "explorer_tx": bc.explorer_tx(tx) if tx else None, "duplicates": 0})
    return {"status": "reconciled", "token_id": tid, "tx_hash": tx, "block_number": blk, "duplicates": 0}   # a commitment is issued once

def reconcile(consent, audit_db, consent_db):
    if _is_real(consent.token_id): return {"status": "already", "token_id": consent.token_id}
    if bc.v4_enabled(): return _reconcile_v4(consent, audit_db, consent_db)
    found = find_onchain_tokens(consent)
    if not found: return {"status": "none"}
    tid, tx, blk = found[0]
    consent.token_id = f"SBT-{tid}"; consent_db.update(consent)
    audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_MINT", patient_did=consent.patient_did,
                 consent_id=consent.consent_id, scope=consent.scope, purpose=consent.purpose, result="SUCCESS", tx_hash=tx, block_number=blk,
                 metadata={"token_id": tid, "reconciled_from_chain": True, "explorer_tx": f"https://sepolia.etherscan.io/tx/{tx}", "duplicates": len(found) - 1})
    return {"status": "reconciled", "token_id": tid, "tx_hash": tx, "block_number": blk, "duplicates": len(found) - 1}

def anchor_again(consent, audit_db, consent_db):
    """A mint submitted again, from "Anchor on <network> now" on the Guardian screen (decision D9, Algorithm 5.3).
    A mint whose receipt was lost may be on chain all the same, so with ConsentSBTv4 the chain is asked first for the
    token of the commitment of the record, and the answer is recorded as an ONCHAIN_LOOKUP row: FOUND, NOT_FOUND, or
    FAILED when the chain could not be asked. A token that is found is recorded as the mint of the consent (the
    ONCHAIN_MINT row of reconcile) and nothing is sent. Otherwise the mint is submitted as a background job. A failed
    lookup does not hold the mint back: ConsentSBTv4 refuses a second mint of the same commitment, so a resubmission
    cannot issue a second token. Returns the job. A token found on chain gives a job that is done and is marked
    found_on_chain."""
    cid = consent.consent_id
    j = _JOBS.get(cid)
    if j and j.get("status") == "running": return j         # the mint is under way: nothing is sent twice
    if not bc.v4_enabled(): return anchor_async(consent, audit_db, consent_db)
    found = error = None
    try:
        found = find_onchain_token_v4(consent)
    except Exception as e:
        error = redact(e)[:300]
        log.warning("the chain could not be asked for the token of %s: %s", cid, error)
    meta = {"lookup": "token of the commitment of the record", "before": "resubmission", "token_id": found[0] if found else None,
            "mint_tx": found[2] if found else None, "mint_block": found[3] if found else None}
    if error: meta["error"] = error
    audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="ONCHAIN_LOOKUP", patient_did=consent.patient_did,
                 consent_id=cid, scope=consent.scope, purpose=consent.purpose,
                 result="FAILED" if error else "FOUND" if found else "NOT_FOUND", metadata=meta)
    if found:
        r = _reconcile_v4(consent, audit_db, consent_db, found)
        job = {"status": "done", "consent_id": cid, "found_on_chain": True,
               "result": {"token_id": r["token_id"], "tx_hash": r["tx_hash"], "block_number": r["block_number"],
                          "explorer_tx": bc.explorer_tx(r["tx_hash"]) if r["tx_hash"] else None}}
        with _LOCK: _JOBS[cid] = job
        return job
    return anchor_async(consent, audit_db, consent_db)
