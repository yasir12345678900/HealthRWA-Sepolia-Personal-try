"""Where a take-over at majority (Algorithm 6.3) and a revocation (Algorithm 6.4) of one consent cross.

The mint of the take-over waits for its receipt, and the patient can revoke the old consent in another session while it
waits. She withdrew the consent, so its re-issue must not carry it on: after the mint the record of the old consent is
read again, and a re-issue whose consent was revoked meanwhile is revoked with it (Section 6.3.4). The tests follow that
crossing without a chain, on the in-memory chain and on the Patient screen, and then the others: the revocation that
comes before the mint, a mint that fails, an on-chain revoke that fails, a consent store that fails, a process that stops
between the steps, a revocation and two take-overs at the same moment, and a re-issue that is revoked while the old token
waits for its own revoke.

The chain is an in-memory EVM with the real bytecode of blockchain/abi. The Groth16 verifier is replaced by
MockDecisionVerifier, which proves nothing."""
import sqlite3
import threading
from datetime import datetime, timedelta
import pytest

from test_revocation_wiring import (app_test, base, chain, onchain, patients, treated,           # noqa: F401 (fixtures)
                                    _anchored, _ask, _click, _consent, _mock_verifier, _no_pause, _patient_screen, _rows,
                                    _source, _stored)


@pytest.fixture(autouse=True)
def stores_in_memory(monkeypatch):
    """The key store and the vault of the Controller are kept in memory for each test."""
    from services import data_vault, key_store
    keys = key_store.KeyStore()
    monkeypatch.setattr(key_store, "_default", keys)
    monkeypatch.setattr(data_vault, "_default", data_vault.DataVault(keys))
    return data_vault.default_vault()


def _prepared(c):
    """The re-issue of `c` as the Patient screen prepares it: committed, and signed by the patient over its commitment."""
    from services import capacity_service, commitment_service, identity_service as ids
    new = capacity_service.prepare_successor(c, datetime.now())
    commitment_service.commit_consent(new)
    return dict(successor=new, signature=ids.sign_consent_v2(c.patient_did, new.consent_id, new.commitment)[0],
                verify_sig=ids.approval_verifier(new))


def _take_over(c, mint, revoke=None, prepared=None):
    from services import blockchain_service as bc, capacity_service
    return capacity_service.execute_transition(c, mint, revoke or bc.revoke_onchain, now=datetime.now(), source=_source,
                                               **(prepared or _prepared(c)))


def _withdraw(c, **kw):
    """The patient revokes the consent, as the Patient screen asks for it."""
    from services import blockchain_service as bc, revocation_service
    if bc.v4_enabled():
        kw = dict(dict(onchain_revoke=bc.revoke_onchain, onchain_read=bc.revocation_on_chain), **kw)
    return revocation_service.revoke(c, c.patient_did, signature=revocation_service.sign_revocation(c.patient_did, c.consent_id)[0],
                                     **dict(dict(onchain_revoke=revocation_service.NO_CHAIN), **kw))


def _local_mint(new):
    return f"SBT-LOCAL-{new.consent_id[:8]}"


def _revoked_while(c, mint, said=None, **kw):
    """The mint of a take-over during which the patient revokes the old consent: the receipt of a mint takes a block or more."""
    def waiting(new):
        receipt = mint(new)
        answer = _withdraw(c, **kw)
        assert answer["result"] == "REVOKED"
        if said is not None:
            said.update(answer)
        return receipt
    return waiting


def _store_fails(monkeypatch, consent_id, times=None):
    """The database file refuses the record of this consent, `times` times, or until the returned function is called."""
    from database import db
    put, left = db.put, [times]

    def fails(table, key_col, key, obj):
        if key == consent_id and left[0] != 0:
            left[0] = left[0] and left[0] - 1
            raise sqlite3.OperationalError("database is locked")
        return put(table, key_col, key, obj)
    monkeypatch.setattr(db, "put", fails)
    return lambda: monkeypatch.setattr(db, "put", put)


def _started_again(monkeypatch):
    """The Controller is started again: its memory is lost, and the consents are read from the database file."""
    from database import consent_db
    from services import revocation_service
    monkeypatch.setattr(consent_db, "CONSENTS", {})
    monkeypatch.setattr(revocation_service, "REISSUES", {})
    consent_db._load()
    return consent_db.CONSENTS


def _closed(c, vault):
    """The consent is REVOKED in memory and in the database file, has no key and no copy, and gives no data."""
    from services.state_service import lifecycle_state
    assert c.revoked is True and lifecycle_state(c, datetime.now()) == "REVOKED"
    assert (_stored(c.consent_id)["revoked"], _stored(c.consent_id)["state"]) == (True, "REVOKED")
    assert not vault.has_copy(c.consent_id) and not vault.key_store.has_key(c.consent_id)
    answer = _ask(c, source=_source)
    assert (answer["outcome"], answer["data"]) == ("DENIED", {}) and "REVOKED" in answer["decision"]["DENY"]
    assert not vault.has_copy(c.consent_id)                            # the request sealed nothing either
    return True


# ---- the revocation arrives while the mint of the take-over waits for its receipt -------------------------------------

def test_reissue_of_a_consent_revoked_while_its_take_over_was_minted_is_revoked_with_it(stores_in_memory, patients):
    from database import consent_db
    from services import capacity_service as cap, revocation_service
    vault, patient = stores_in_memory, patients[40]
    c = _consent(patient, scope=["Observation", "Medication"], majority_in=-1)
    vault.seal_from_source(c, _source)
    said = {}
    out = _take_over(c, _revoked_while(c, _local_mint, said))
    new = out["successor"]
    assert (out["status"], out["reason"]) == (cap.WITHDRAWN, cap.CONSENT_REVOKED) and out["pending"] == []
    # the ledger: the revocation of the patient, the crossing, and the completion of the re-issue by Algorithm 6.4
    assert [(e["action"], e["result"]) for e in _rows(c.consent_id)][-2:] == [("REVOKE_CONSENT", "SUCCESS"), ("CAPACITY_TRANSITION", "WITHDRAWN")]
    crossing = _rows(c.consent_id, "CAPACITY_TRANSITION")[-1]["metadata"]
    assert (crossing["reason"], crossing["successor_id"], crossing["revoked_by"]) == ("CONSENT-REVOKED", new.consent_id, patient)
    assert [(e["action"], e["result"]) for e in _rows(new.consent_id)] == [
        ("SIGN_CONSENT", "SUCCESS"), ("MINT_SBT", "SUCCESS"), ("REVOCATION_COMPLETION", "PENDING"), ("REVOCATION_COMPLETION", "SUCCESS")]
    assert revocation_service.pending_steps(new.consent_id) == []
    assert consent_db.get(new.consent_id) is new and _closed(new, vault) and _closed(c, vault)
    assert vault.key_store.is_destroyed(new.consent_id)                # no key can be made for the re-issue later
    # the record of the old consent says what the patient did, and the re-issue carries the same withdrawal
    assert (c.revoked_by, c.revoked_at) == (patient, said["revoked_at"]) and c.successor_id is None
    assert (new.revoked_by, new.revoked_at, new.predecessor_id) == (patient, said["revoked_at"], c.consent_id)
    # nothing is offered a second time: the take-over is refused, and a second revocation finds the consent withdrawn
    assert cap.execute_transition(c, _local_mint, lambda x: 1 / 0, now=datetime.now())["reason"] == cap.CONSENT_REVOKED
    assert _withdraw(c)["result"] == "ALREADY_REVOKED"


def test_revoked_consent_read_from_the_store_ends_the_reissue_when_the_caller_holds_a_copy_of_the_record(stores_in_memory, patients):
    import copy
    from services import capacity_service as cap
    c = _consent(patients[41], majority_in=-1)
    out = _take_over(copy.deepcopy(c), _revoked_while(c, _local_mint))
    assert out["status"] == cap.WITHDRAWN and _closed(out["successor"], stores_in_memory)
    assert _stored(c.consent_id)["revoked_by"] == patients[41] and out["successor"].revoked_by == patients[41]


def test_token_of_the_reissue_is_revoked_on_chain_and_the_named_clinician_receives_nothing(stores_in_memory, onchain, monkeypatch, patients):
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    _mock_verifier(onchain, monkeypatch)
    patient = patients[42]
    c = _consent(patient, majority_in=-1)
    old_token = _anchored(c)["token_id"]
    root = onchain.token.revocation_root()
    out = _take_over(c, _revoked_while(c, bc.mint_consent_v4))
    new = out["successor"]
    assert out["status"] == cap.WITHDRAWN and out["pending"] == [] and out["mint"]["token_id"] == old_token + 1
    # both tokens are revoked on chain, each by one transaction of its own
    assert onchain.token.check_valid(old_token) is False and onchain.token.check_valid(old_token + 1) is False
    assert {old_token, old_token + 1} <= set(onchain.token.revoked_token_ids()) and onchain.token.revocation_root() != root
    (first,), (second,) = _rows(c.consent_id, "ONCHAIN_REVOKE"), _rows(new.consent_id, "ONCHAIN_REVOKE")
    assert first["result"] == second["result"] == "SUCCESS" and first["tx_hash"] != second["tx_hash"]
    assert second["tx_hash"] == out["revoke"]["tx_hash"] and second["metadata"]["times"]["submitted_at"] > 0
    assert _closed(new, stores_in_memory) and _closed(c, stores_in_memory)
    assert not _stored(new.consent_id)["token_id"] and not _stored(new.consent_id)["commitment"]        # the link is deleted
    assert _rows(new.consent_id, "REVOCATION_COMPLETION")[-1]["result"] == "SUCCESS"
    assert not _rows(new.consent_id, "WITHDRAWAL_NOTIFICATION")        # nobody received data under the re-issue
    assert revocation_service.revocation_evidence(new)["link_deleted"] is True


def test_recipient_of_the_old_consent_is_notified_once_when_the_reissue_is_revoked_with_it(stores_in_memory, onchain, monkeypatch, patients):
    from services import blockchain_service as bc, notification_service, revocation_service
    _mock_verifier(onchain, monkeypatch)
    c = _consent(patients[43], majority_in=1)                          # she is eighteen tomorrow
    _anchored(c)
    assert _ask(c, source=_source)["outcome"] == "GRANTED"
    c.transitions[0]["due"] = (datetime.now() - timedelta(hours=1)).isoformat()                 # and today she is
    c.patient_birth_date = _consent(patients[43], majority_in=-1).patient_birth_date
    out = _take_over(c, _revoked_while(c, bc.mint_consent_v4))
    new = out["successor"]
    (notice,) = [n for n in notification_service.OUTBOX if n["patient_did"] == patients[43]]
    assert notice["consent_id"] == c.consent_id and out["pending"] == []
    assert revocation_service.revocation_evidence(c)["notification"] is True
    assert revocation_service.revocation_evidence(new)["notification"] is True and revocation_service.revocation_evidence(new)["recipients"] == []


def test_patient_screen_says_that_the_reissue_was_revoked_with_the_consent(app_test, stores_in_memory, onchain, monkeypatch, patients):
    from database import consent_db
    from services import blockchain_service as bc
    patient = patients[44]
    c = _consent(patient, majority_in=-1)
    old_token = _anchored(c)["token_id"]
    monkeypatch.setattr(bc, "mint_consent_v4", _revoked_while(c, bc.mint_consent_v4))
    at = _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    (new,) = [x for x in consent_db.get_patient_consent(patient) if x.predecessor_id == c.consent_id]
    assert any(w.value == "The consent was revoked while its re-issue was minted, so the re-issued consent was revoked with "
               "it. Neither gives access." for w in at.warning) and not any("re-issued" in x.value for x in at.success)
    assert onchain.token.check_valid(old_token) is False and onchain.token.check_valid(old_token + 1) is False
    assert _closed(new, stores_in_memory) and not any(m.value.startswith("RE-ISSUED") for m in at.markdown)
    assert [m.value for m in at.markdown if m.value in ("REVOKED", "**ACTIVE**")] == ["REVOKED", "REVOKED"]
    assert not {f"{kind}_{x.consent_id}" for kind in ("tr", "rv", "cr") for x in (c, new)} & {b.key for b in at.button}


# ---- a step fails, or the process stops --------------------------------------------------------------------------------

def test_failed_revoke_of_the_reissue_leaves_it_closed_and_complete_revocation_finishes_it(app_test, stores_in_memory, onchain, monkeypatch, patients):
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    patient = patients[45]
    c = _consent(patient, majority_in=-1)
    old_token = _anchored(c)["token_id"]
    working, sent = bc.revoke_onchain, []

    def receipt_lost(consent):
        sent.append(consent.consent_id)
        working(consent)                                              # mined, and its receipt does not arrive
        raise TimeoutError("the receipt of the transaction did not arrive in time")
    waits = _no_pause(monkeypatch, stop_after=0)                       # the process stops before the first retry
    out = _take_over(c, _revoked_while(c, bc.mint_consent_v4), revoke=receipt_lost)
    new = out["successor"]
    assert out["status"] == cap.WITHDRAWN and out["pending"] == ["onchain_revoke", "link_deletion"] and waits == [2]
    assert cap.outcome_words(out) == ("The consent was revoked while its re-issue was minted, so the re-issued consent was "
                                      "revoked with it. Neither gives access. Still pending: on-chain revoke, link deletion. "
                                      "Click Complete Revocation to finish it.")
    assert _closed(new, stores_in_memory) and new.token_id == f"SBT-{old_token + 1}"             # the token is kept for the retry
    assert revocation_service.pending_steps(new.consent_id) == ["onchain_revoke", "link_deletion"]
    # Complete Revocation on the Patient screen reads the chain first, and sends no second transaction
    monkeypatch.setattr(bc, "revoke_onchain", lambda consent: sent.append("again"))
    at = _patient_screen(app_test, patient)
    assert f"cr_{new.consent_id}" in [b.key for b in at.button] and f"cr_{c.consent_id}" not in [b.key for b in at.button]
    at = _click(at, key=f"cr_{new.consent_id}")
    assert sent == [new.consent_id] and onchain.token.check_valid(old_token + 1) is False
    assert revocation_service.pending_steps(new.consent_id) == [] and not _stored(new.consent_id)["token_id"]


def test_on_chain_revoke_of_the_reissue_is_retried_until_it_confirms_with_the_chain_read_before_each_retry(stores_in_memory, onchain, monkeypatch, patients):
    from services import blockchain_service as bc, capacity_service as cap
    c = _consent(patients[46], majority_in=-1)
    old_token = _anchored(c)["token_id"]
    sent = []

    def receipt_lost(consent):
        sent.append(bc.revoke_onchain(consent))
        raise TimeoutError("the receipt of the transaction did not arrive in time")
    waits = _no_pause(monkeypatch, stop_after=3)
    out = _take_over(c, _revoked_while(c, bc.mint_consent_v4), revoke=receipt_lost)
    assert out["status"] == cap.WITHDRAWN and out["pending"] == [] and len(sent) == 1 and waits == [2]
    attempts = _rows(out["successor"].consent_id, "ONCHAIN_REVOKE")
    assert [(e["result"], e["metadata"]["already_revoked"]) for e in attempts] == [("FAILED", False), ("SUCCESS", True)]
    assert onchain.token.check_valid(old_token + 1) is False


class _Stopped(BaseException):
    """The process stops here."""


@pytest.mark.parametrize("step", ["the keys", "the on-chain revoke"])
def test_process_that_stops_while_the_reissue_is_revoked_leaves_it_closed_and_the_rest_pending(step, stores_in_memory, onchain, monkeypatch, patients):
    from services import blockchain_service as bc, revocation_service
    vault, c = stores_in_memory, _consent(patients[47 if step == "the keys" else 48], majority_in=-1)
    old_token = _anchored(c)["token_id"]
    seen, destroy = {}, vault.key_store.destroy

    def stops(consent, **kw):
        seen["id"] = getattr(consent, "consent_id", consent)
        raise _Stopped()

    def destroyed_for_the_old_one_only(consent_id, **kw):
        return destroy(consent_id, **kw) if consent_id == c.consent_id else stops(consent_id)
    if step == "the keys":
        monkeypatch.setattr(vault.key_store, "destroy", destroyed_for_the_old_one_only)
    with pytest.raises(_Stopped):
        _take_over(c, _revoked_while(c, bc.mint_consent_v4), revoke=stops)
    monkeypatch.setattr(vault.key_store, "destroy", destroy)
    from database import consent_db
    new = consent_db.get(seen["id"])
    assert new.predecessor_id == c.consent_id and onchain.token.check_valid(old_token + 1) is True
    assert _closed(new, vault) and _closed(c, vault)
    assert revocation_service.pending_steps(new.consent_id) == ["crypto_shredding", "onchain_revoke", "link_deletion"]
    done = revocation_service.complete_revocation(new, onchain_revoke=bc.revoke_onchain, onchain_read=bc.revocation_on_chain)
    assert done["complete"] is True and onchain.token.check_valid(old_token + 1) is False
    assert vault.key_store.is_destroyed(new.consent_id) and revocation_service.pending_steps(new.consent_id) == []


def test_vault_that_cannot_be_opened_leaves_the_reissue_closed_with_every_step_pending(stores_in_memory, onchain, monkeypatch, patients):
    from services import blockchain_service as bc, capacity_service as cap, data_vault, revocation_service
    c = _consent(patients[49], majority_in=-1)
    _anchored(c)
    opened = data_vault.default_vault

    def closed():
        raise OSError("unable to open the database file")
    mint = _revoked_while(c, bc.mint_consent_v4)

    def then_closed(new):
        receipt = mint(new)
        monkeypatch.setattr(data_vault, "default_vault", closed)
        return receipt
    out = _take_over(c, then_closed)
    monkeypatch.setattr(data_vault, "default_vault", opened)
    new = out["successor"]
    assert out["status"] == cap.WITHDRAWN and "unable to open" in out["error"]
    assert out["pending"] == revocation_service.pending_steps(new.consent_id) == ["crypto_shredding", "onchain_revoke", "link_deletion"]
    assert _closed(new, stores_in_memory)
    assert revocation_service.complete_revocation(new, onchain_revoke=bc.revoke_onchain)["complete"] is True


FAILS = ["once", "until it is mended"]


@pytest.mark.parametrize("fails", FAILS)
def test_reissue_that_cannot_be_stored_as_revoked_is_revoked_all_the_same(fails, stores_in_memory, onchain, monkeypatch, patients):
    """Its token was minted, so Algorithm 6.4 goes on: it stores the record again, and what fails then stays pending."""
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    c = _consent(patients[60 + FAILS.index(fails)], majority_in=-1)
    _anchored(c)
    prepared = _prepared(c)
    new, once = prepared["successor"], fails == "once"
    mended = _store_fails(monkeypatch, new.consent_id, times=1 if once else None)
    out = _take_over(c, _revoked_while(c, bc.mint_consent_v4), prepared=prepared)
    assert out["status"] == cap.WITHDRAWN and out["pending"] == ([] if once else ["link_deletion"])
    assert onchain.token.consent_count() == 2 and set(onchain.token.revoked_token_ids()) == {1, 2}
    assert [(e["action"], e["result"]) for e in _rows(new.consent_id)][:2] == [("SIGN_CONSENT", "SUCCESS"), ("ONCHAIN_MINT", "SUCCESS")]
    assert revocation_service.pending_steps(new.consent_id) == out["pending"]
    if not once:
        assert cap.outcome_words(out).endswith(" Still pending: link deletion. Click Complete Revocation to finish it.")
        mended()
        assert revocation_service.complete_revocation(new, onchain_revoke=bc.revoke_onchain)["complete"] is True
    assert _closed(new, stores_in_memory) and _closed(c, stores_in_memory)


@pytest.mark.parametrize("fails", FAILS)
def test_revocation_goes_on_when_the_store_refuses_the_record_that_it_marks(fails, app_test, stores_in_memory, onchain, monkeypatch, patients):
    """A consent that is REVOKED in the memory of the Controller does not keep its key, its copy and its token because its
    row could not be written. Step 4 stores the record again, and stays pending when that fails too."""
    from services import revocation_service
    _mock_verifier(onchain, monkeypatch)
    vault, patient, once = stores_in_memory, patients[62 + FAILS.index(fails)], fails == "once"
    c = _consent(patient)
    token = _anchored(c)["token_id"]
    assert _ask(c, source=_source)["outcome"] == "GRANTED" and vault.key_store.has_key(c.consent_id)
    mended = _store_fails(monkeypatch, c.consent_id, times=1 if once else None)
    answer = _withdraw(c)
    assert answer["result"] == "REVOKED" and answer["pending"] == ([] if once else ["link_deletion"])
    assert vault.key_store.is_destroyed(c.consent_id) and not vault.has_copy(c.consent_id)
    assert onchain.token.check_valid(token) is False and revocation_service.pending_steps(c.consent_id) == answer["pending"]
    if not once:
        # the file still holds the record as it was. A Controller that is started again on it gives no data under it
        with monkeypatch.context() as m:
            as_it_was = _started_again(m)[c.consent_id]
            assert as_it_was.revoked is False and _ask(as_it_was, source=_source)["data"] == {}
        mended()
        _click(_patient_screen(app_test, patient), key=f"cr_{c.consent_id}")
        assert revocation_service.pending_steps(c.consent_id) == []
    assert _closed(c, vault)
    again = _started_again(monkeypatch)[c.consent_id]
    assert again is not c and _closed(again, vault)


# ---- the revocation arrives before the mint, or the mint fails ---------------------------------------------------------

def test_take_over_signed_before_the_revocation_is_refused_after_it_and_nothing_is_minted(stores_in_memory, patients):
    from database import consent_db
    from services import capacity_service as cap
    c = _consent(patients[50], majority_in=-1)
    prepared, calls = _prepared(c), []                                # prepared and signed in one session
    assert _withdraw(c)["result"] == "REVOKED"                        # and revoked in another before the click
    out = _take_over(c, lambda new: calls.append(new), lambda old: calls.append(old), prepared)
    assert (out["status"], out["reason"]) == (cap.REFUSED, cap.CONSENT_REVOKED) and calls == []
    assert consent_db.get(prepared["successor"].consent_id) is None and c.revoked_by == patients[50]


def test_mint_that_fails_while_the_patient_revokes_leaves_the_revocation_as_it_is(stores_in_memory, patients):
    from database import consent_db
    from services import capacity_service as cap
    c = _consent(patients[51], majority_in=-1)
    prepared = _prepared(c)
    out = _take_over(c, _revoked_while(c, lambda new: {"status": 0, "tx_hash": "0x" + "ee" * 32}), prepared=prepared)
    assert out["status"] == cap.MINT_FAILED and out["successor"] is None
    assert _closed(c, stores_in_memory) and c.revoked_by == patients[51] and c.successor_id is None
    assert consent_db.get(prepared["successor"].consent_id) is None
    assert _take_over(c, _local_mint, prepared=prepared)["reason"] == cap.CONSENT_REVOKED         # nor by a second click


def test_patient_screen_says_that_nothing_is_reissued_when_the_consent_was_revoked_and_the_mint_failed(app_test, stores_in_memory, onchain, monkeypatch, patients):
    """She revoked the consent, so the screen does not ask her to try again."""
    from services import blockchain_service as bc
    patient = patients[64]
    c = _consent(patient, majority_in=-1)
    _anchored(c)
    monkeypatch.setattr(bc, "mint_consent_v4", _revoked_while(c, lambda new: None))              # no receipt, and not mined
    at = _click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    assert [w.value for w in at.warning if "mint" in w.value] == [
        "The mint of the re-issued consent failed. The consent was revoked meanwhile, so nothing is re-issued."]
    assert _closed(c, stores_in_memory) and f"tr_{c.consent_id}" not in [b.key for b in at.button]


# ---- both at the same moment -------------------------------------------------------------------------------------------

def test_revocation_that_arrives_as_the_consents_are_linked_waits_and_names_the_reissue(stores_in_memory, monkeypatch, patients):
    """After the mint the record is read again and the two consents are linked in one step. A revocation that arrives
    between the reading and the link waits for it. It then finds a consent that was replaced and names the one to revoke:
    it does not answer that the consent is revoked while its re-issue stays in force."""
    from services import capacity_service as cap
    c = _consent(patients[52], majority_in=-1)
    again, answer = cap._revoked_meanwhile, {}
    other = threading.Thread(target=lambda: answer.update(_withdraw(c)))

    def read_then_revoked(consent):
        found = again(consent)
        other.start()
        other.join(1.0)                                               # long enough for a revocation that does not wait
        return found
    monkeypatch.setattr(cap, "_revoked_meanwhile", read_then_revoked)
    out = _take_over(c, _local_mint, lambda old: {"status": 1})
    other.join(20)
    assert out["status"] == cap.COMPLETED and c.revoked_by == cap.RETIRED_BY and out["successor"].revoked is False
    assert (answer["result"], answer["reason"], answer["successor_id"]) == ("DENIED", "CONSENT-SUPERSEDED", out["successor_id"])
    assert _withdraw(out["successor"])["result"] == "REVOKED" and _closed(out["successor"], stores_in_memory)


def test_two_take_overs_of_one_consent_at_the_same_moment_leave_one_reissue(stores_in_memory, patients):
    """Two sessions of the patient, each with a re-issue it prepared and she signed. Two re-issues in force would be two
    consents, of which a revocation withdraws one."""
    from database import consent_db
    from services import capacity_service as cap
    c = _consent(patients[53], majority_in=-1)
    minted, minting, second_came = [], threading.Event(), threading.Event()

    def mint(new):
        minted.append(new.consent_id)
        minting.set()
        second_came.wait(1.0)                                         # long enough for a second mint, if there is one
        return _local_mint(new)
    prepared, out = [_prepared(c), _prepared(c)], [None, None]

    def click(i):
        if i:
            minting.wait(20)
        out[i] = _take_over(c, mint, lambda old: {"status": 1}, prepared[i])
    clicks = [threading.Thread(target=click, args=(i,)) for i in (0, 1)]
    for t in clicks:
        t.start()
    for t in clicks:
        t.join(30)
    first, second = prepared[0]["successor"], prepared[1]["successor"]
    assert out[0]["status"] == cap.COMPLETED and (out[1]["status"], out[1]["reason"]) == (cap.REFUSED, cap.ALREADY_TRANSITIONED)
    assert minted == [first.consent_id] and c.successor_id == first.consent_id and consent_db.get(second.consent_id) is None
    assert [x.consent_id for x in consent_db.get_patient_consent(patients[53]) if not x.revoked] == [first.consent_id]


def test_function_that_stores_the_old_consent_as_it_is_linked_does_not_undo_the_link(stores_in_memory, monkeypatch, patients):
    """A request or an attestation stores the old consent as well. When it reads the record before the link and writes it
    after it, the file holds a consent in force that names no re-issue, and a restart would bring it back."""
    from database import consent_db
    from services import capacity_service as cap
    c, again, read = _consent(patients[76], majority_in=-1), consent_db.asdict, threading.Event()
    evaluation = threading.Thread(target=consent_db.save, args=(c,))

    def slowly(consent):
        content = again(consent)
        if threading.current_thread() is evaluation:
            read.set()
            read_by_the_link.wait(0.5)                                # long enough for a link that does not wait
        return content
    read_by_the_link = threading.Event()
    monkeypatch.setattr(consent_db, "asdict", slowly)

    def mint(new):
        evaluation.start()
        assert read.wait(20)
        return _local_mint(new)
    out = _take_over(c, mint, lambda old: (_ for _ in ()).throw(TimeoutError("the old token waits for its revoke")))
    read_by_the_link.set()
    evaluation.join(20)
    assert out["successor_id"] == c.successor_id and _stored(c.consent_id)["successor_id"] == c.successor_id
    after = _started_again(monkeypatch)
    assert [x.consent_id for x in after.values() if x.patient_did == patients[76] and not x.revoked] == [c.successor_id]
    assert after[c.consent_id].revoked_by == cap.RETIRED_BY


def test_function_that_stores_the_old_consent_just_after_the_link_is_written_stores_it_with_the_link(stores_in_memory, monkeypatch, patients):
    from database import consent_db, db
    from services import capacity_service as cap
    c, put_many = _consent(patients[79], majority_in=-1), db.put_many
    evaluation = threading.Thread(target=consent_db.save, args=(c,))

    def written(table, key_col, rows, then=None):
        def between():
            evaluation.start()
            evaluation.join(0.5)                                      # long enough for a function that does not wait
            then()
        return put_many(table, key_col, rows, then and between)
    monkeypatch.setattr(db, "put_many", written)
    out = _take_over(c, _local_mint, lambda old: (_ for _ in ()).throw(TimeoutError("the old token waits for its revoke")))
    evaluation.join(20)
    assert _stored(c.consent_id)["successor_id"] == c.successor_id == out["successor_id"] and c.revoked_by == cap.RETIRED_BY


def test_withdrawal_that_the_store_never_took_is_read_from_the_ledger_after_a_restart(stores_in_memory, onchain, monkeypatch, patients):
    """The store refuses the record of the withdrawal at every step, and the Controller is then started again. The file
    says that the consent is in force. The ledger says that it was withdrawn, so nothing is re-issued from it."""
    from database import audit_db, db
    from services import capacity_service as cap
    _mock_verifier(onchain, monkeypatch)
    c, sent = _consent(patients[77], majority_in=-1), []
    _anchored(c)
    mended = _store_fails(monkeypatch, c.consent_id)
    said = _withdraw(c)
    assert (said["result"], said["pending"]) == ("REVOKED", ["link_deletion"])
    mended()
    read = _started_again(monkeypatch)[c.consent_id]
    monkeypatch.setattr(audit_db, "AUDIT", db.all_rows("audit", "ts"))
    assert read.revoked is False and _stored(c.consent_id)["revoked"] is False
    out = _take_over(read, sent.append)
    assert (out["status"], out["reason"], sent) == (cap.REFUSED, cap.CONSENT_REVOKED, []) and read.successor_id is None
    assert (_ask(read, source=_source)["outcome"], stores_in_memory.has_copy(c.consent_id)) == ("DENIED", False)


@pytest.mark.parametrize("stops", ["before the on-chain revoke", "after the on-chain revoke"])
def test_withdrawal_that_stops_before_its_row_is_read_from_the_destroyed_keys(stops, stores_in_memory, onchain, monkeypatch, patients):
    """As above, but the process stops before the row of the withdrawal is written. The keys are destroyed by then, and
    only a revocation destroys the keys of a consent that has no successor."""
    from database import audit_db, db
    from services import blockchain_service as bc, capacity_service as cap, revocation_service

    class Stopped(BaseException):
        pass

    def stop(consent):
        if stops.startswith("after"):
            bc.revoke_onchain(consent)
        raise Stopped()
    _mock_verifier(onchain, monkeypatch)
    c, sent = _consent(patients[80 if stops.startswith("before") else 81], majority_in=-1), []
    _anchored(c)
    stores_in_memory.seal_from_source(c, _source)
    mended = _store_fails(monkeypatch, c.consent_id)
    with pytest.raises(Stopped):
        _withdraw(c, onchain_revoke=stop)
    mended()
    read = _started_again(monkeypatch)[c.consent_id]
    monkeypatch.setattr(audit_db, "AUDIT", db.all_rows("audit", "ts"))
    assert read.revoked is False and revocation_service.pending_steps(c.consent_id) == []
    out = _take_over(read, sent.append)
    assert (out["status"], out["reason"], sent) == (cap.REFUSED, cap.CONSENT_REVOKED, []) and read.successor_id is None
    assert _withdraw(read)["result"] == "REVOKED" and _closed(read, stores_in_memory)          # a second withdrawal closes it


# ---- the old token waits for its own revoke ----------------------------------------------------------------------------

@pytest.mark.parametrize("when", ["while it is submitted", "after it failed"])
def test_reissue_revoked_while_the_old_token_waits_for_its_revoke_ends_with_both_tokens_revoked(when, stores_in_memory, onchain, patients):
    from services import blockchain_service as bc, capacity_service as cap, revocation_service
    c = _consent(patients[54 if when.startswith("while") else 55], majority_in=-1)
    old_token, prepared = _anchored(c)["token_id"], _prepared(c)
    new, answers = prepared["successor"], []

    def fails(old):
        if when.startswith("while"):
            answers.append(_withdraw(new))
        raise ConnectionError("the node does not answer")
    assert _take_over(c, bc.mint_consent_v4, fails, prepared)["status"] == cap.REVOKE_PENDING
    if not answers:
        answers.append(_withdraw(new))
    assert answers[0]["result"] == "REVOKED" and answers[0]["pending"] == ["link_deletion"]       # the old token still needs its link
    assert onchain.token.check_valid(old_token + 1) is False and onchain.token.check_valid(old_token) is True
    assert _closed(new, stores_in_memory) and _closed(c, stores_in_memory)
    again = cap.execute_transition(c, bc.mint_consent_v4, bc.revoke_onchain, now=datetime.now())  # the same click again
    assert again["status"] == cap.COMPLETED and onchain.token.check_valid(old_token) is False
    assert onchain.token.consent_count() == old_token + 1 and _closed(new, stores_in_memory)      # nothing is minted again
    assert revocation_service.complete_revocation(new, onchain_revoke=bc.revoke_onchain)["complete"] is True
