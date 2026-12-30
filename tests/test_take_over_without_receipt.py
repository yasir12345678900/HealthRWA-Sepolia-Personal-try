"""The mint of a take-over at majority (Algorithm 6.3) that raised or gave no confirmed receipt.

A mint can be mined although its receipt did not arrive. The chain is therefore asked for the token of the commitment of
the re-issue before the mint is called failed, and again before it is submitted a second time, as Algorithm 5.3 has it for
the first mint of a consent. The answer has three cases, and the tests follow each of them to the second click: the token
is on chain, it is not on chain (and may be mined later), and the chain cannot be read. In each of them the patient also
revokes the old consent while the mint is under way (Algorithm 6.4). What counts in the end is the chain: one take-over
leaves one token in force, and the record names it.

The Patient screen prepares a new re-issue after every click, so the second click brings another commitment than the
first. The chain is an in-memory EVM with the real bytecode of blockchain/abi. The Groth16 verifier is replaced by
MockDecisionVerifier, which proves nothing."""
import contextlib
import copy
import sqlite3
import threading
from datetime import datetime
import pytest

from test_revocation_wiring import (app_test, base, chain, onchain, patients, treated,           # noqa: F401 (fixtures)
                                    _anchored, _ask, _click, _consent, _mock_verifier, _patient_screen, _rows, _source, _stored)
from test_take_over_and_revocation import (stores_in_memory,                                     # noqa: F401 (fixture)
                                           _closed, _prepared, _started_again, _Stopped, _store_fails, _take_over, _withdraw)

LOST = "the transaction is not in the chain after 240 seconds"


@pytest.fixture(autouse=True)
def nothing_submitted(monkeypatch):
    """The Controller starts without a re-issue that waits for its mint."""
    from services import revocation_service
    monkeypatch.setattr(revocation_service, "REISSUES", {})


def _mined(new):
    """The mint of a re-issue is mined, and nothing of it reaches the record that the take-over holds."""
    from services import blockchain_service as bc
    return bc.mint_consent_v4(copy.deepcopy(new))


def _raises(new):
    _mined(new)
    raise TimeoutError(LOST)


def _no_receipt(new):
    _mined(new)


def _receipt_without_a_token(new):
    return dict(_mined(new), token_id=None)


def _reverted_after_the_first(new):
    """The mint was sent twice: the first is mined, and the second reverts, because a commitment is issued once."""
    _mined(new)
    return {"status": 0, "tx_hash": "0x" + "ee" * 32, "token_id": None}


def _not_mined(new):
    raise TimeoutError(LOST)


def _unreadable(monkeypatch):
    """The chain cannot be asked for a token, until the returned function is called."""
    from services import anchor_service
    find = anchor_service.find_onchain_token_v4

    def fails(consent, lookback_blocks=60000):
        raise ConnectionError("the node does not answer")
    monkeypatch.setattr(anchor_service, "find_onchain_token_v4", fails)
    return lambda: monkeypatch.setattr(anchor_service, "find_onchain_token_v4", find)


def _lookups(c):
    return [(e["result"], e["metadata"]["before"]) for e in _rows(c.consent_id, "ONCHAIN_LOOKUP")]


def _in_force(onchain):
    """The tokens on chain that are not revoked."""
    return set(range(1, onchain.token.consent_count() + 1)) - set(onchain.token.revoked_token_ids())


def _number(c):
    return int(str(c.token_id)[4:])


def _one_token_and_its_record(onchain, c, new):
    """The take-over left one token in force. The record of the re-issue names it, the old consent is retired and its
    token revoked, and the named clinician receives data under the re-issue."""
    from services.state_service import lifecycle_state
    assert _in_force(onchain) == {_number(new)} and new.token_address == onchain.token.contract.functions.ownerOf(_number(new)).call()
    assert onchain.token.token_of_commitment(new.commitment) == _number(new)
    assert c.successor_id == new.consent_id and lifecycle_state(new, datetime.now()) == "ACTIVE"
    assert (_stored(new.consent_id)["token_id"], _stored(new.consent_id)["token_address"]) == (new.token_id, new.token_address)
    assert _ask(new, source=_source)["outcome"] == "GRANTED"
    return True


# ---- the commitment is on chain ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("mint", [_raises, _no_receipt, _receipt_without_a_token, _reverted_after_the_first])
def test_mint_that_was_mined_without_a_receipt_completes_the_take_over(mint, stores_in_memory, onchain, monkeypatch, patients):
    from services import capacity_service as cap
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patients[0], majority_in=-1)
    old_token, prepared = _anchored(c)["token_id"], _prepared(c)
    out = _take_over(c, mint, prepared=prepared)
    assert out["status"] == cap.COMPLETED and out["successor"] is prepared["successor"]
    assert onchain.token.consent_count() == old_token + 1 and _one_token_and_its_record(onchain, c, out["successor"])
    # the ledger: the answer of the chain, and the mint as it was read from the chain, without times of its own
    assert _lookups(c) == [("FOUND", "MINT-FAILED")]
    (asked,), (minted,) = _rows(c.consent_id, "ONCHAIN_LOOKUP"), _rows(out["successor_id"], "ONCHAIN_MINT")
    assert minted["result"] == "SUCCESS" and minted["metadata"]["reconciled_from_chain"] is True and "times" not in minted["metadata"]
    assert (asked["metadata"]["mint_tx"], asked["metadata"]["mint_block"]) == (minted["tx_hash"], minted["block_number"])
    receipt = onchain.w3.eth.get_transaction_receipt(minted["tx_hash"])
    assert receipt["status"] == 1 and receipt["blockNumber"] == minted["block_number"]
    assert [e["result"] for e in _rows(c.consent_id, "CAPACITY_TRANSITION")] == ["SUCCESS"]


@pytest.mark.parametrize("event", ["read", "not served by the node"])
def test_reissue_that_was_mined_without_a_receipt_is_revoked_with_the_consent_revoked_meanwhile(event, stores_in_memory, onchain, monkeypatch, patients):
    """The token is found by its commitment and revoked on chain, also when the node does not say which transaction minted it."""
    from services import anchor_service, capacity_service as cap, revocation_service
    c = _consent(patients[1 if event == "read" else 2], majority_in=-1)
    _anchored(c)
    find = anchor_service.find_onchain_token_v4
    if event != "read":
        monkeypatch.setattr(anchor_service, "find_onchain_token_v4", lambda consent: find(consent)[:2] + (None, None))

    def revoked_while_it_waits(new):
        assert _withdraw(c)["result"] == "REVOKED"
        _raises(new)
    out = _take_over(c, revoked_while_it_waits)
    new = out["successor"]
    assert (out["status"], out["pending"], _lookups(c)) == (cap.WITHDRAWN, [], [("FOUND", "MINT-FAILED")])
    assert _in_force(onchain) == set() and onchain.token.consent_count() == 2
    assert _closed(new, stores_in_memory) and _closed(c, stores_in_memory) and c.successor_id is None
    assert [e["result"] for e in _rows(new.consent_id, "ONCHAIN_REVOKE")] == ["SUCCESS"] and not _rows(new.consent_id, "MINT_SBT")
    (minted,) = _rows(new.consent_id, "ONCHAIN_MINT")
    assert minted["metadata"]["reconciled_from_chain"] is True and bool(minted["tx_hash"]) is (event == "read")
    assert revocation_service.REISSUES == {}


# ---- the commitment is not on chain ------------------------------------------------------------------------------------

def test_mint_that_is_not_on_chain_is_called_failed_and_the_second_click_mints_the_same_reissue(stores_in_memory, onchain, monkeypatch, patients):
    """Nothing was mined. The second click brings another prepared re-issue. The first is minted in its place, so the
    commitments that are submitted for one take-over are one."""
    from database import consent_db
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patients[3], majority_in=-1)
    old_token, first, second = _anchored(c)["token_id"], _prepared(c), _prepared(c)
    out = _take_over(c, _not_mined, prepared=first)
    assert (out["status"], out["error"], out["successor"]) == (cap.MINT_FAILED, LOST, None)
    assert c.revoked is False and c.successor_id is None and consent_db.get(first["successor"].consent_id) is None
    assert [(e["action"], e["result"]) for e in _rows(c.consent_id)][-2:] == [("ONCHAIN_LOOKUP", "NOT_FOUND"), ("CAPACITY_TRANSITION", "FAILED")]
    submitted = []
    out = _take_over(c, lambda new: submitted.append(new) or bc.mint_consent_v4(new), prepared=second)
    new = out["successor"]
    assert out["status"] == cap.COMPLETED and submitted == [new] and new is first["successor"]
    assert _lookups(c) == [("NOT_FOUND", "MINT-FAILED"), ("NOT_FOUND", "resubmission")]
    assert onchain.token.consent_count() == old_token + 1 and _one_token_and_its_record(onchain, c, new)
    assert onchain.token.token_of_commitment(second["successor"].commitment) is None and consent_db.get(second["successor"].consent_id) is None
    # the approval of the record is the signature over the commitment that was minted, and the mint has its own times
    (signed,), (minted,) = _rows(new.consent_id, "SIGN_CONSENT"), _rows(new.consent_id, "ONCHAIN_MINT")
    assert signed["metadata"]["signature"] == first["signature"] == new.signature_data[c.patient_did]["signature"]
    assert minted["metadata"]["times"]["submitted_at"] > 0 and "reconciled_from_chain" not in minted["metadata"]
    assert revocation_service.REISSUES == {}


def test_mint_that_is_mined_after_the_first_click_is_found_by_the_second_which_sends_nothing(stores_in_memory, onchain, monkeypatch, patients):
    from services import capacity_service as cap
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patients[4], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    assert _take_over(c, _not_mined, prepared=first)["status"] == cap.MINT_FAILED
    _mined(first["successor"])                                         # between the two clicks
    blocks, sent = onchain.w3.eth.block_number, []
    out = _take_over(c, sent.append)                                   # another prepared re-issue, as from another session
    assert out["status"] == cap.COMPLETED and out["successor"] is first["successor"] and sent == []
    assert _lookups(c) == [("NOT_FOUND", "MINT-FAILED"), ("FOUND", "resubmission")]
    assert onchain.w3.eth.block_number == blocks + 1                   # the revoke of the old token alone
    assert onchain.token.consent_count() == 2 and _one_token_and_its_record(onchain, c, out["successor"])


def test_mint_that_is_mined_while_it_is_sent_again_is_refused_by_the_contract_and_found(stores_in_memory, onchain, monkeypatch, patients):
    """The first transaction still waits when the chain is asked, and is mined before the second is estimated."""
    from services import blockchain_service as bc, capacity_service as cap
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patients[5], majority_in=-1)
    _anchored(c)
    assert _take_over(c, _not_mined)["status"] == cap.MINT_FAILED
    refused = []

    def sent_again(new):
        _mined(new)
        try:
            return bc.mint_consent_v4(new)
        except Exception as error:
            refused.append(str(error))
            raise
    out = _take_over(c, sent_again)
    assert out["status"] == cap.COMPLETED and "commitment already issued" in refused[0]
    assert _lookups(c)[1:] == [("NOT_FOUND", "resubmission"), ("FOUND", "MINT-FAILED")]
    assert onchain.token.consent_count() == 2 and _one_token_and_its_record(onchain, c, out["successor"])


def test_reissue_that_is_taken_again_carries_the_attestations_that_the_consent_records_now(stores_in_memory, onchain, patients):
    """Between the two clicks the trigger of the old consent is satisfied. The re-issue of the first click is minted, and
    it is not left waiting for a trigger that was attested."""
    from services import capacity_service as cap
    c = _consent(patients[6], majority_in=-1, trigger="Hospital admission confirmed")
    _anchored(c)
    assert _take_over(c, _not_mined)["status"] == cap.MINT_FAILED
    c.attestations = [{"id": "att-1", "event": "Hospital admission confirmed"}]
    c.triggers[0].update(satisfied=True, attestation_id="att-1")
    new = _take_over(c, _mined)["successor"]
    assert (new.triggers, new.attestations) == (c.triggers, c.attestations) and new.triggers[0]["satisfied"] is True
    assert [t["done"] for t in new.transitions] == [True]


# ---- the chain cannot be read ------------------------------------------------------------------------------------------

def test_mint_is_called_failed_while_the_chain_cannot_be_read_and_is_found_once_it_can(stores_in_memory, onchain, monkeypatch, patients):
    """The mint was mined and the chain does not answer. A second click while it does not answer issues no second token,
    because the same commitment is submitted and ConsentSBTv4 refuses it. A click after that finds the token."""
    from services import blockchain_service as bc, capacity_service as cap
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patients[7], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    answers = _unreadable(monkeypatch)
    out = _take_over(c, _raises, prepared=first)
    assert out["status"] == cap.MINT_FAILED and out["error"] == LOST and c.revoked is False
    assert _rows(c.consent_id, "ONCHAIN_LOOKUP")[-1]["metadata"]["error"] == "the node does not answer"
    out = _take_over(c, bc.mint_consent_v4)
    assert out["status"] == cap.MINT_FAILED and "commitment already issued" in out["error"] and onchain.token.consent_count() == 2
    assert _lookups(c) == [("FAILED", "MINT-FAILED"), ("FAILED", "resubmission"), ("FAILED", "MINT-FAILED")]
    answers()
    out = _take_over(c, bc.mint_consent_v4)
    assert out["status"] == cap.COMPLETED and out["successor"] is first["successor"] and _lookups(c)[-1] == ("FOUND", "resubmission")
    assert onchain.token.consent_count() == 2 and _one_token_and_its_record(onchain, c, out["successor"])


# ---- the patient revokes the old consent -------------------------------------------------------------------------------

REVOKED_WHEN = ["while the signature is checked", "while the mint is under way", "after the mint failed"]


@pytest.mark.parametrize("case", ["not on chain", "chain not read"])
@pytest.mark.parametrize("when", REVOKED_WHEN)
def test_revocation_stays_when_the_mint_is_not_found_and_the_second_click_is_refused(when, case, stores_in_memory, onchain, monkeypatch, patients):
    """Nothing is re-issued, and the revocation drops the re-issue that was kept, with its opening."""
    from database import consent_db
    from services import capacity_service as cap, revocation_service
    c = _consent(patients[20 + 3 * (case == "not on chain") + REVOKED_WHEN.index(when)], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    if case != "not on chain":
        _unreadable(monkeypatch)
    check = first["verify_sig"]

    def verify_sig(*signed):
        if when == "while the signature is checked":
            assert _withdraw(c)["result"] == "REVOKED"
        return check(*signed)

    def mint(new):
        if when == "while the mint is under way":
            assert _withdraw(c)["result"] == "REVOKED"
        raise TimeoutError(LOST)
    out = _take_over(c, mint, prepared=dict(first, verify_sig=verify_sig))
    before = when == "while the signature is checked"                 # read just before the mint, which is not sent
    asked = [] if before else [("NOT_FOUND" if case == "not on chain" else "FAILED", "MINT-FAILED")]
    assert out["status"] == (cap.REFUSED if before else cap.MINT_FAILED) and _lookups(c) == asked
    if when == "after the mint failed":
        assert revocation_service.REISSUES[c.consent_id] is first["successor"] and _withdraw(c)["result"] == "REVOKED"
    assert revocation_service.REISSUES == {}
    assert _closed(c, stores_in_memory) and c.revoked_by == c.patient_did and c.successor_id is None
    sent = []
    again = _take_over(c, sent.append, prepared=first)
    assert (again["status"], again["reason"], sent) == (cap.REFUSED, cap.CONSENT_REVOKED, []) and _lookups(c) == asked
    assert _in_force(onchain) == set() and consent_db.get(first["successor"].consent_id) is None


def test_revocation_during_the_second_click_revokes_the_reissue_that_the_chain_holds(stores_in_memory, onchain, monkeypatch, patients):
    from services import anchor_service, capacity_service as cap
    c = _consent(patients[12], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    assert _take_over(c, _not_mined, prepared=first)["status"] == cap.MINT_FAILED
    _mined(first["successor"])
    find = anchor_service.find_onchain_token_v4

    def revoked_while_the_chain_is_asked(new):
        found = find(new)
        assert _withdraw(c)["result"] == "REVOKED"
        return found
    monkeypatch.setattr(anchor_service, "find_onchain_token_v4", revoked_while_the_chain_is_asked)
    out = _take_over(c, lambda new: 1 / 0)
    assert out["status"] == cap.WITHDRAWN and out["successor"] is first["successor"] and out["pending"] == []
    assert _in_force(onchain) == set() and _closed(out["successor"], stores_in_memory) and _closed(c, stores_in_memory)


def test_revocation_that_comes_as_the_second_click_checks_the_signature_sends_no_other_reissue(stores_in_memory, onchain, patients):
    """It drops the re-issue of the first click. The one that the second click brings is not minted in its place: the two
    could both be mined, and no record would name either."""
    from services import capacity_service as cap, revocation_service
    c = _consent(patients[65], majority_in=-1)
    first, second, sent = (_anchored(c), _prepared(c))[1], _prepared(c), []
    assert _take_over(c, _not_mined, prepared=first)["status"] == cap.MINT_FAILED

    def revoked_while_it_is_checked(*signed):
        assert _withdraw(c)["result"] == "REVOKED"
        return second["verify_sig"](*signed)
    out = _take_over(c, sent.append, prepared=dict(second, verify_sig=revoked_while_it_is_checked))
    assert (out["status"], out["reason"], sent) == (cap.REFUSED, cap.CONSENT_REVOKED, []) and len(_lookups(c)) == 1
    assert _rows(c.consent_id, "CAPACITY_TRANSITION")[-1]["metadata"]["reason"] == "CONSENT-REVOKED"
    assert cap.outcome_words(out) == "The consent was not re-issued: it has ended."
    assert revocation_service.REISSUES == {} and _closed(c, stores_in_memory) and _in_force(onchain) == set()


def test_revocation_that_comes_between_the_two_readings_before_the_mint_waits_for_them(stores_in_memory, onchain, monkeypatch, patients):
    """The record of the consent and the re-issue that is kept for it are read in one step. A revocation between the two
    would drop the re-issue of the first click after the consent was found in force, and another one would be minted."""
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    c = _consent(patients[66], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    assert _take_over(c, _not_mined, prepared=first)["status"] == cap.MINT_FAILED
    again, answer, minted, commitment = cap._revoked_meanwhile, {}, [], first["successor"].commitment
    other = threading.Thread(target=lambda: answer.update(_withdraw(c)))

    def read_then_revoked(consent):
        found = again(consent)
        if other.ident is None:
            other.start()
            other.join(1.0)                                           # long enough for a revocation that does not wait
        return found

    def mint(new):
        other.join(60)
        minted.append(new.commitment)
        return bc.mint_consent_v4(new)
    monkeypatch.setattr(cap, "_revoked_meanwhile", read_then_revoked)
    out = _take_over(c, mint)
    assert answer["result"] == "REVOKED" and minted == [commitment] and out["status"] == cap.WITHDRAWN
    assert out["successor"] is first["successor"] and out["pending"] == [] and revocation_service.REISSUES == {}
    assert onchain.token.consent_count() == 2 and _in_force(onchain) == set()


def test_revocation_while_the_chain_is_asked_before_the_mint_is_sent_again_ends_with_the_reissue_revoked(stores_in_memory, onchain, monkeypatch, patients):
    """The chain does not hold the token, so the re-issue of the first click is sent again. No other commitment is."""
    from services import anchor_service, blockchain_service as bc, capacity_service as cap
    c = _consent(patients[67], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    assert _take_over(c, _not_mined, prepared=first)["status"] == cap.MINT_FAILED
    find = anchor_service.find_onchain_token_v4

    def revoked_while_the_chain_is_asked(new):
        assert _withdraw(c)["result"] == "REVOKED"
        return find(new)
    monkeypatch.setattr(anchor_service, "find_onchain_token_v4", revoked_while_the_chain_is_asked)
    out = _take_over(c, bc.mint_consent_v4)
    assert out["status"] == cap.WITHDRAWN and out["successor"] is first["successor"] and out["pending"] == []
    assert onchain.token.consent_count() == 2 and _in_force(onchain) == set() and _closed(out["successor"], stores_in_memory)


def test_mint_that_was_mined_while_the_chain_could_not_be_read_leaves_the_same_token_when_the_consent_is_revoked(stores_in_memory, onchain, monkeypatch, patients):
    """The case that stays open, reached without a later mining: the last lookup could not read the chain."""
    from database import consent_db, db
    from services import capacity_service as cap
    c = _consent(patients[68], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    answers = _unreadable(monkeypatch)
    assert _take_over(c, _raises, prepared=first)["status"] == cap.MINT_FAILED
    answers()
    said = _withdraw(c)
    assert said["result"] == "REVOKED" and said["complete"] is True and _closed(c, stores_in_memory)
    assert _in_force(onchain) == {onchain.token.token_of_commitment(first["successor"].commitment)}
    assert consent_db.get(first["successor"].consent_id) is None
    assert not [r for r in db.all_rows("consents") if r["consent_id"] == first["successor"].consent_id]


@pytest.mark.parametrize("why", ["the consent was revoked", "the process was started again"])
def test_mint_that_is_mined_when_no_later_click_asks_for_it_leaves_a_token_that_no_record_names(why, stores_in_memory, onchain, monkeypatch, patients):
    """The case that stays open. The chain did not hold the token when it was asked, and the transaction is mined later. No
    record of the store names the token or its commitment, so no request can be made under it."""
    from database import db
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    revoked = why == "the consent was revoked"
    c = _consent(patients[17 if revoked else 18], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    assert _take_over(c, _not_mined, prepared=first)["status"] == cap.MINT_FAILED
    if revoked:
        assert _withdraw(c)["result"] == "REVOKED"
    else:
        monkeypatch.setattr(revocation_service, "REISSUES", {})        # the memory of the Controller is lost
    _mined(first["successor"])
    out = _take_over(c, bc.mint_consent_v4)
    assert (out["status"], out["reason"]) == ((cap.REFUSED, cap.CONSENT_REVOKED) if revoked else (cap.COMPLETED, None))
    left_over = onchain.token.token_of_commitment(first["successor"].commitment)
    assert _in_force(onchain) == ({left_over} if revoked else {left_over, _number(out["successor"])})
    records = db.all_rows("consents")
    assert not [r for r in records if r["commitment"] == first["successor"].commitment or r["consent_id"] == first["successor"].consent_id]


# ---- the process, the screen, and the mode without a chain -------------------------------------------------------------

@pytest.mark.parametrize("stops", ["while it waits for the receipt", "before the re-issue is stored"])
def test_click_that_ends_between_the_mint_and_the_record_is_finished_by_the_next(stops, stores_in_memory, onchain, monkeypatch, patients):
    from database import db
    from services import capacity_service as cap
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patients[13 if stops.startswith("while") else 14], majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]

    def mint(new):
        receipt = _mined(new)
        if stops.startswith("while"):
            raise _Stopped()
        return receipt

    def not_stored(*rows, **more):
        raise OSError("unable to open the database file")
    with monkeypatch.context() as m, pytest.raises((_Stopped, OSError)):
        if not stops.startswith("while"):
            m.setattr(db, "put_many", not_stored)
        _take_over(c, mint, prepared=first)
    out = _take_over(c, lambda new: 1 / 0)
    assert out["status"] == cap.COMPLETED and out["successor"] is first["successor"] and _lookups(c) == [("FOUND", "resubmission")]
    assert onchain.token.consent_count() == 2 and _one_token_and_its_record(onchain, c, out["successor"])


@contextlib.contextmanager
def _refused_by_the_database(consent_id):
    """SQLite itself refuses the row of this consent, inside the transaction that writes it."""
    from database import db
    with db._LOCK, db._conn() as f:
        f.execute(f"CREATE TRIGGER refused BEFORE INSERT ON consents WHEN NEW.consent_id = '{consent_id}' "
                  "BEGIN SELECT RAISE(ABORT, 'the row is refused'); END")
    try:
        yield
    finally:
        with db._LOCK, db._conn() as f:
            f.execute("DROP TRIGGER refused")


REFUSED_ROW, THEN = ["the re-issue", "the old consent"], ["the patient revokes", "she clicks again", "the process is started again"]


@pytest.mark.parametrize("then", THEN)
@pytest.mark.parametrize("row", REFUSED_ROW)
def test_store_that_fails_as_the_consents_are_linked_leaves_neither_of_them_changed(row, then, stores_in_memory, onchain, monkeypatch, patients):
    """The records of the re-issue and of the old consent are one transaction. A re-issue in force that the old consent does
    not name would give data after the patient revoked the old one, and a revocation would not find it."""
    from database import consent_db, db
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    _mock_verifier(onchain, monkeypatch)
    patient = patients[69 + 3 * REFUSED_ROW.index(row) + THEN.index(then)]
    c = _consent(patient, majority_in=-1)
    first = (_anchored(c), _prepared(c))[1]
    new = first["successor"]
    with _refused_by_the_database(new.consent_id if row == "the re-issue" else c.consent_id):
        with pytest.raises(sqlite3.Error, match="the row is refused"):
            _take_over(c, _mined, prepared=first)

    def in_force():
        """The records of the patient that are not revoked, in memory and in the file."""
        return ([x.consent_id for x in consent_db.get_patient_consent(patient) if not x.revoked],
                [r["consent_id"] for r in db.all_rows("consents") if r["patient_did"] == patient and not r["revoked"]])
    assert in_force() == ([c.consent_id], [c.consent_id]) and (c.successor_id, c.revoked_by) == (None, None)
    assert consent_db.get(new.consent_id) is None and revocation_service.REISSUES == {c.consent_id: new}
    if then == "the patient revokes":
        said = _withdraw(c)
        assert (said["result"], said["pending"], in_force()) == ("REVOKED", [], ([], [])) and _closed(c, stores_in_memory)
        assert _in_force(onchain) == {onchain.token.token_of_commitment(new.commitment)} and revocation_service.REISSUES == {}
    elif then == "she clicks again":
        out = _take_over(c, lambda other: 1 / 0)
        assert out["status"] == cap.COMPLETED and out["successor"] is new and _one_token_and_its_record(onchain, c, new)
        assert (len(_rows(new.consent_id, "SIGN_CONSENT")), len(_rows(new.consent_id, "ONCHAIN_MINT"))) == (1, 1)
        assert in_force() == ([new.consent_id], [new.consent_id]) and revocation_service.REISSUES == {}
    else:
        read = _started_again(monkeypatch)[c.consent_id]
        other = _take_over(read, bc.mint_consent_v4)["successor"]
        assert read.successor_id == other.consent_id and in_force() == ([other.consent_id], [other.consent_id])
        assert _withdraw(other)["result"] == "REVOKED" and in_force() == ([], [])
        assert _in_force(onchain) == {onchain.token.token_of_commitment(new.commitment)}              # no record names it


def test_patient_screen_completes_with_the_next_click_after_a_store_that_failed(app_test, stores_in_memory, onchain, monkeypatch, patients):
    """The page keeps the re-issue that the patient signed when the click ends with the error of the store."""
    from request_signing import sign_steps
    _mock_verifier(onchain, monkeypatch)
    patient = patients[78]
    c = _consent(patient, majority_in=-1)
    _anchored(c)
    at = _patient_screen(app_test, patient)
    with _refused_by_the_database(c.consent_id):
        sign_steps(at)
        at.button(key=f"tr_{c.consent_id}").click().run()
        assert len(at.exception) == 1 and c.successor_id is None and onchain.token.consent_count() == 2
    at = _click(at.run(), key=f"tr_{c.consent_id}")
    from database import consent_db
    new = consent_db.get(c.successor_id)
    assert not at.exception and any(s.value.startswith(f"Consent re-issued to the patient: {new.consent_id}") for s in at.success)
    assert onchain.token.consent_count() == 2 and _one_token_and_its_record(onchain, c, new)


def test_revocation_whose_record_is_not_stored_drops_the_reissue_that_was_kept(stores_in_memory, onchain, monkeypatch, patients):
    from services import capacity_service as cap, revocation_service
    c, sent = _consent(patients[75], majority_in=-1), []
    _anchored(c)
    assert _take_over(c, _not_mined)["status"] == cap.MINT_FAILED and c.consent_id in revocation_service.REISSUES
    _store_fails(monkeypatch, c.consent_id, times=1)
    assert _withdraw(c)["result"] == "REVOKED" and revocation_service.REISSUES == {} and _closed(c, stores_in_memory)
    assert _take_over(c, sent.append, prepared={"signature": ""})["reason"] == cap.CONSENT_REVOKED and sent == []


def test_patient_screen_completes_the_take_over_whose_mint_was_mined_after_the_first_click(app_test, stores_in_memory, onchain, monkeypatch, patients):
    """The screen drops the re-issue it prepared after each click, and a page that is loaded again prepares another."""
    from services import blockchain_service as bc
    patient = patients[15]
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patient, majority_in=-1)
    _anchored(c)
    mint, sent = bc.mint_consent_v4, []

    def lost(new):
        sent.append(new)
        raise TimeoutError(LOST)
    monkeypatch.setattr(bc, "mint_consent_v4", lost)
    at = _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    assert any(w.value == f"The mint of the re-issued consent failed and nothing was changed. Try again. ({LOST})" for w in at.warning)
    mint(copy.deepcopy(sent[0]))
    at = _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    (new,) = [n for n in sent if n.consent_id == c.successor_id]
    assert len(sent) == 1 and any(s.value.startswith(f"Consent re-issued to the patient: {new.consent_id}") for s in at.success)
    assert any(x.value.startswith(f"New token #2 minted in block {_rows(new.consent_id, 'ONCHAIN_MINT')[0]['block_number']} ") for x in at.caption)
    assert new.signature_data[patient]["version"] == 2 and _one_token_and_its_record(onchain, c, new)


def test_mint_that_fails_without_a_chain_is_not_looked_up_and_keeps_no_reissue(stores_in_memory, patients):
    from services import capacity_service as cap, revocation_service
    c = _consent(patients[16], majority_in=-1)
    assert _take_over(c, lambda new: None)["status"] == cap.MINT_FAILED
    assert _lookups(c) == [] and revocation_service.REISSUES == {}
    second = _prepared(c)
    out = _take_over(c, lambda new: f"SBT-LOCAL-{new.consent_id[:8]}", lambda old: {"status": 1}, second)
    assert out["status"] == cap.COMPLETED and out["successor"] is second["successor"]


def test_reissue_without_a_commitment_is_not_kept_and_the_next_one_is_minted(stores_in_memory, onchain, patients):
    """Such a re-issue cannot be minted at all, so it must not stand in the place of the one that is prepared next."""
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    c = _consent(patients[19], majority_in=-1)
    _anchored(c)
    out = _take_over(c, bc.mint_consent_v4, prepared=dict(successor=cap.prepare_successor(c, datetime.now()), signature="0x00",
                                                          verify_sig=lambda *signed: True))
    assert out["status"] == cap.MINT_FAILED and "no commitment" in out["error"]
    assert _lookups(c) == [] and revocation_service.REISSUES == {}
    second = _prepared(c)
    out = _take_over(c, bc.mint_consent_v4, prepared=second)
    assert out["status"] == cap.COMPLETED and out["successor"] is second["successor"] and _in_force(onchain) == {_number(out["successor"])}
