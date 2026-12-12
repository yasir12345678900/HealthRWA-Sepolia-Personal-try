"""What the application records when the background on-chain mint of a consent fails, and that it can be retried.

Decision D9: in on-chain mode the consent becomes ACTIVE when the receipt of its mint is confirmed. A raised, reverted or
missing receipt is recorded FAILED and leaves the consent PENDING_TOKEN, with the local identifier in the record. The
mint is replaced here, so no chain is contacted: the on-chain rule is read from the setting that names ConsentSBTv4.
The same failures on the in-memory chain, with the lookup before a resubmission, are in tests/test_issuance_wiring.py."""
import threading
from datetime import datetime, timedelta
import pytest
from database import consent_db, audit_db, db
from services import anchor_service, blockchain_service as bc, state_service
from services.consent_service import create_consent
from services.identity_service import sign_consent
from services.access_service import guardian_approvals

ADDRESS = "0x" + "11" * 20          # the setting that names ConsentSBTv4 (no chain is behind it here)
PER_CONSENT = "0x" + "22" * 20      # the per-consent address that a confirmed mint records


@pytest.fixture(autouse=True)
def onchain_setting(monkeypatch):
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", ADDRESS)


def _approved_consent():
    c = create_consent("did:patient:x", "did:hospital:001", ["did:parent:A", "did:parent:B"], ["Observation"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat())
    for g in c.guardian_dids:
        s, a = sign_consent(g, c.consent_id); c.signatures.append(g); c.signature_data[g] = {"signer": a, "signature": s}
    assert len(guardian_approvals(c)) == c.threshold
    c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"; consent_db.save(c)
    return c


def _anchor(c):
    job = anchor_service.anchor_async(consent_db.get(c.consent_id), audit_db, consent_db)
    for t in threading.enumerate():
        if t.name == f"anchor-{c.consent_id[:8]}":
            t.join(timeout=30)
    return job


def _mints(c):
    return [e for e in audit_db.get() if e["consent_id"] == c.consent_id and e["action"] == "ONCHAIN_MINT"]


def _stored_token(c):
    return [r for r in db.all_rows("consents") if r["consent_id"] == c.consent_id][0]["token_id"]


def _raise(consent):
    raise RuntimeError("rpc down")


def _pending(c):
    """The consent is PENDING_TOKEN, and a data access is refused by VL with the pending code."""
    stored = consent_db.get(c.consent_id)
    check = state_service.validate_lifecycle(stored)
    return state_service.lifecycle_state(stored) == "PENDING_TOKEN" and check["deny_code"] == "TOKEN-PENDING" \
        and check["VALID"] is False


def test_mint_that_raises_is_recorded_as_failed_and_leaves_the_consent_pending(monkeypatch):
    monkeypatch.setattr(bc, "mint_consent", _raise)                 # the endpoint is down
    c = _approved_consent()
    assert _pending(c)                                               # the local identifier does not issue the consent
    job = _anchor(c)
    assert job["status"] == "failed" and "rpc down" in job["error"]
    assert anchor_service.job_status(c.consent_id) is job
    rows = _mints(c)
    assert len(rows) == 1 and rows[0]["result"] == "FAILED"
    assert "rpc down" in rows[0]["metadata"]["error"]
    assert rows[0]["tx_hash"] is None and rows[0]["onchain"] is False
    assert consent_db.get(c.consent_id).token_id == f"SBT-LOCAL-{c.consent_id[:8]}"
    assert _stored_token(c) == f"SBT-LOCAL-{c.consent_id[:8]}"    # no on-chain token number written
    assert _pending(c)


def test_reverted_mint_receipt_is_recorded_as_failed_and_leaves_the_consent_pending(monkeypatch):
    reverted = {"tx_hash": "0x" + "ab" * 32, "status": 0, "block_number": 11, "gas_used": 21000, "token_id": None,
                "explorer_tx": "https://sepolia.etherscan.io/tx/0x" + "ab" * 32}
    monkeypatch.setattr(bc, "mint_consent", lambda consent: reverted)
    c = _approved_consent()
    job = _anchor(c)
    assert job["status"] == "failed" and job["error"] == "the mint transaction reverted (receipt status 0)"
    rows = _mints(c)
    assert len(rows) == 1 and rows[0]["result"] == "FAILED" and rows[0]["tx_hash"] == reverted["tx_hash"]
    assert rows[0]["metadata"]["error"] == "the mint transaction reverted (receipt status 0)"
    assert consent_db.get(c.consent_id).token_id == f"SBT-LOCAL-{c.consent_id[:8]}"
    assert _stored_token(c) == f"SBT-LOCAL-{c.consent_id[:8]}"
    assert _pending(c)


def test_mint_without_a_receipt_is_recorded_as_failed_and_leaves_the_consent_pending(monkeypatch):
    for answer in (None, {"tx_hash": "0x" + "ef" * 32}):            # no result at all, and a transaction without its receipt
        monkeypatch.setattr(bc, "mint_consent", lambda consent: answer)
        c = _approved_consent()
        job = _anchor(c)
        assert job["status"] == "failed" and job["error"] == "no receipt of the mint transaction was returned"
        (row,) = _mints(c)
        assert row["result"] == "FAILED" and row["metadata"]["error"] == "no receipt of the mint transaction was returned"
        assert _stored_token(c) == f"SBT-LOCAL-{c.consent_id[:8]}" and _pending(c)


def test_failed_mint_can_be_submitted_again(monkeypatch):
    monkeypatch.setattr(bc, "mint_consent", _raise)
    c = _approved_consent()
    first = _anchor(c)
    assert first["status"] == "failed" and _pending(c)
    ok = {"tx_hash": "0x" + "cd" * 32, "status": 1, "block_number": 12, "gas_used": 180000, "token_id": 42,
          "token_address": PER_CONSENT, "explorer_tx": "https://sepolia.etherscan.io/tx/0x" + "cd" * 32}

    def confirmed(consent):                                          # as mint_consent_v4 records a confirmed mint
        consent.token_address = ok["token_address"]
        return ok
    monkeypatch.setattr(bc, "mint_consent", confirmed)
    second = _anchor(c)
    assert second is not first and second["status"] == "done"     # a new job, not the failed one
    assert anchor_service.job_status(c.consent_id) is second
    rows = _mints(c)
    assert [r["result"] for r in rows] == ["FAILED", "SUCCESS"]
    assert rows[-1]["tx_hash"] == ok["tx_hash"] and rows[-1]["block_number"] == 12
    assert rows[-1]["metadata"]["token_id"] == 42 and rows[-1]["metadata"]["gas_used"] == 180000
    assert consent_db.get(c.consent_id).token_id == "SBT-42"
    assert _stored_token(c) == "SBT-42"
    assert state_service.lifecycle_state(consent_db.get(c.consent_id)) == "ACTIVE"   # the receipt is confirmed


def test_on_chain_the_token_number_needs_its_address_and_demo_mode_keeps_the_local_identifier(monkeypatch):
    """In on-chain mode only a token number with its per-consent address issues the consent. Demo mode (no chain
    configured) keeps the rule of the build: no receipt can come, so the local identifier issues the consent."""
    c = _approved_consent()
    assert state_service.lifecycle_state(c) == "PENDING_TOKEN" and state_service.token_confirmed(c) is False
    c.token_id = "SBT-7"                                             # a number alone, as an older contract left it
    assert state_service.lifecycle_state(c) == "PENDING_TOKEN"
    c.token_address = PER_CONSENT
    assert state_service.chain_token_recorded(c) and state_service.lifecycle_state(c) == "ACTIVE"
    monkeypatch.delenv("CONTRACT_V4_ADDRESS")
    c.token_id, c.token_address = f"SBT-LOCAL-{c.consent_id[:8]}", None
    assert state_service.onchain_mode() is False and state_service.lifecycle_state(c) == "ACTIVE"
