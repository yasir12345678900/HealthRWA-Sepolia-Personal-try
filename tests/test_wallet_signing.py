"""Wallet signing for every party (decisions D3 and D4; Chapter 5 points 10 and 12, Chapter 6 point 13).
Guardians, clinicians and attesting clinicians have did:key identifiers made from the public key of their wallet,
which is recovered once from a first signature, and their signatures must recover to the key of the identifier. The
patient keeps did:patient:<record id>, and her signatures must recover to the wallet address registered in the
consent record, which is bound inside the commitment c (decision SEC1): a record whose address was written over
verifies no signature of the patient, and no longer holds the consent its c commits to. On the application path, with
a chain configured, a signature made with a key derived from an identifier is refused wherever it is verified: the
approval, the revocation request, the attestation, the re-issued consent and the access request, and a guardian is
bound by a did:key alone. The wallets of these tests are keys made in the tests themselves. Offline: the chain
setting is a name in the environment, and no chain is read."""
import copy, json, os, uuid
from datetime import datetime, timedelta
import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_keys import keys
from web3 import Web3
from models.consent import Consent
from database import audit_db, consent_db
from services import access_service as acc
from services import capacity_service as cap
from services import commitment_service, did_resolver, request_service, revocation_service as rev
from services import identity_service as ids
from services import trigger_service as trg
from services.data_vault import DataVault
from services.key_store import KeyStore

NOW = datetime(2026, 12, 12, 10, 0, 0)
PATIENT = "did:patient:fe621c76-a591-b7be-5668-b77f00240d82"
EVENT = "loss-of-capacity"


def wallet(name):
    """A wallet of the test: a key made here, which no identifier derives."""
    return Account.from_key(Web3.keccak(text=f"test wallet: {name}"))


def did_key(account):
    return did_resolver.did_key(keys.PrivateKey(account.key).public_key.to_compressed_bytes())


FATHER_WALLET, MOTHER_WALLET, PATIENT_WALLET, DOCTOR_WALLET = (wallet("Mr Faisal"), wallet("Mrs Huda"), wallet("Layan"),
                                                                wallet("Dr Mitchell"))
FATHER, MOTHER, DOCTOR = did_key(FATHER_WALLET), did_key(MOTHER_WALLET), did_key(DOCTOR_WALLET)


def signed(account, typed_data):
    """The signature a wallet gives for eth_signTypedData_v4 over this typed data."""
    return "0x" + bytes(account.sign_message(encode_typed_data(full_message=typed_data)).signature).hex()


@pytest.fixture()
def wallet_credentials(tmp_path, monkeypatch):
    """The credentials of the parties, issued by the demo issuer to their did:key identifiers, in a store of the test:
    the guardians name the patient as their ward, and the clinician carries the context AU and treats the patient."""
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    issued = [ids.issue_credential(FATHER, "guardian", guardian_of=[PATIENT]),
              ids.issue_credential(MOTHER, "guardian", guardian_of=[PATIENT]),
              ids.issue_credential(DOCTOR, "doctor", "Hospital 001", context="AU", treating_clinician_of=[PATIENT])]
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + issued)), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    return path


@pytest.fixture()
def application(monkeypatch):
    """The application path with a chain configured: the setting of the test harness that keeps the derived keys is
    off, as it is in the application."""
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", "0x" + "4c" * 20)
    assert ids.chain_configured() and not ids.demo_key_allowed()


def consent(guardians=(FATHER, MOTHER), patient_address=PATIENT_WALLET.address, **kw):
    """Layan's consent, committed, with its token confirmed on chain and the patient's wallet address registered."""
    c = Consent(consent_id="ws-" + str(uuid.uuid4()), patient_did=PATIENT, requester_did=DOCTOR,
                guardian_dids=list(guardians), purpose="Treatment", scope=["Observation", "Medication"],
                threshold=len(guardians), start_date=(NOW - timedelta(days=1)).isoformat(),
                expiry_date=(NOW + timedelta(days=30)).isoformat(), state="ACTIVE", patient_address=patient_address)
    commitment_service.commit_consent(c)
    c.token_id, c.token_address = "SBT-7", "0x" + "5a" * 20
    for name, value in kw.items():
        setattr(c, name, value)
    consent_db.save(c)
    return c


def approve(c, did, account):
    """The approval of `did`, signed by `account` over the typed data of the consent, recorded as the screen does."""
    sig = signed(account, ids.approval_typed_data(did, c.consent_id, c.commitment))
    c.signatures.append(did)
    c.signature_data[did] = {"scheme": "EIP-712", "version": 2, "signer": account.address, "signature": sig}
    return sig


def rows(consent_id, action):
    return [e for e in audit_db.get() if e["consent_id"] == consent_id and e["action"] == action]


# ---------------------------------------------------------------------------
# did:key from a first signature (decision D3, Chapter 5 point 12)
# ---------------------------------------------------------------------------
def test_did_key_made_from_a_public_key_recovered_from_a_signature_resolves_and_its_signatures_verify(wallet_credentials):
    held = wallet("a guardian who signs once")
    typed = ids.identifier_typed_data()
    assert typed["primaryType"] == "Identifier" and typed["domain"]["chainId"] == 11155111
    first = signed(held, typed)
    assert ids.recover_public_key(typed, first) == keys.PrivateKey(held.key).public_key.to_compressed_bytes()
    made = ids.did_key_from_signature(typed, first)
    assert made == did_key(held) and made.startswith("did:key:zQ3s")            # a secp256k1 did:key
    document = did_resolver.resolve(made)
    assert did_resolver.verify_document(made, document) and did_resolver.ethereum_address(document) == held.address
    assert ids.bound_address(made, allow_demo_key=False) == held.address
    # its signatures verify against the identifier, with no address registered and no derived key
    c = consent()
    sig = signed(held, ids.approval_typed_data(made, c.consent_id, c.commitment))
    assert ids.verify_signature_v2(made, c.consent_id, c.commitment, sig, allow_demo_key=False) is True
    other = signed(wallet("another wallet"), ids.approval_typed_data(made, c.consent_id, c.commitment))
    assert ids.verify_signature_v2(made, c.consent_id, c.commitment, other, allow_demo_key=True) is False
    # the party of a credential issued to the identifier passes Algorithm 5.1 with the key of its wallet as evidence
    r = ids.verify_identity(FATHER, role="guardian", now=NOW, patient=PATIENT)
    assert r.valid and r.evidence["key_address"] == FATHER_WALLET.address
    # a malformed signature, and the second signature of high s, reveal no key
    assert ids.recover_public_key(typed, "0x1234") is None and ids.did_key_from_signature(typed, "0x" + "00" * 65) is None
    raw = bytes.fromhex(first[2:])
    s = int.from_bytes(raw[32:64], "big")
    high = raw[:32] + (ids._SECP256K1_N - s).to_bytes(32, "big") + bytes([raw[64] ^ 1])
    assert ids.recover_public_key(typed, "0x" + high.hex()) is None


def test_the_identifier_statement_approves_nothing():
    """The first signature names no consent and no party: it is not an approval, a request or a revocation."""
    held = wallet("a guardian who signs once")
    first = signed(held, ids.identifier_typed_data())
    c = consent(guardians=(did_key(held),))
    assert ids.verify_signature_v2(did_key(held), c.consent_id, c.commitment, first, allow_demo_key=False) is False
    assert rev.verify_revocation_signature(did_key(held), c.consent_id, first, allow_demo_key=False) is False


# ---------------------------------------------------------------------------
# The application path (decisions D3 and D4, Chapter 5 point 10, Chapter 6 point 13)
# ---------------------------------------------------------------------------
def test_derived_keys_are_refused_only_where_a_chain_is_configured_and_kept_for_the_tests(monkeypatch):
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    assert not ids.chain_configured() and ids.demo_key_allowed()               # demo mode without a chain
    for name in ids.CHAIN_SETTINGS:
        monkeypatch.setenv(name, "0x" + "4c" * 20)
        assert ids.chain_configured() and not ids.demo_key_allowed()
        monkeypatch.delenv(name)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", "0x" + "4c" * 20)
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", True)                       # the setting of the test harness
    assert ids.demo_key_allowed()
    monkeypatch.setenv("DEMO_KEYS_IN_TESTS", "1")                              # no setting of the environment makes it
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    assert not ids.demo_key_allowed()


def test_approval_signed_in_the_guardian_wallet_is_accepted_and_the_derived_key_refused(application, wallet_credentials):
    c = consent(guardians=(FATHER, "did:parent:B"))
    check = ids.approval_check(c)
    assert check(FATHER, c.consent_id, approve(c, FATHER, FATHER_WALLET)) is True
    derived, _ = ids.sign_consent_v2("did:parent:B", c.consent_id, c.commitment)
    assert check("did:parent:B", c.consent_id, derived) is False                  # the key derived from the identifier
    assert ids.approval_check(c, allow_demo_key=True)("did:parent:B", c.consent_id, derived) is True   # a test may still
    # a did:key guardian's approval made with the key rebuilt from the identifier string, or in another wallet
    forged = signed(ids.guardian_account(FATHER), ids.approval_typed_data(FATHER, c.consent_id, c.commitment))
    assert check(FATHER, c.consent_id, forged) is False
    assert check(FATHER, c.consent_id, signed(MOTHER_WALLET, ids.approval_typed_data(FATHER, c.consent_id, c.commitment))) is False
    # no registered address can put another key in the place of a did:key
    c.guardian_addresses = {FATHER: MOTHER_WALLET.address}
    assert ids.approval_check(c)(FATHER, c.consent_id, c.signature_data[FATHER]["signature"]) is False
    # the approval over consent identifier of a record made before the commitment has the derived key only
    old = Consent("ws-old-" + uuid.uuid4().hex[:8], PATIENT, DOCTOR, ["did:parent:A"], "Treatment", ["Observation"], 1)
    sig, _ = ids.sign_consent("did:parent:A", old.consent_id)
    assert ids.approval_check(old)("did:parent:A", old.consent_id, sig) is False
    assert ids.verify_signature("did:parent:A", old.consent_id, sig, allow_demo_key=True) is True


def test_revocation_request_signed_in_the_wallet_is_accepted_and_the_derived_key_refused(application, wallet_credentials):
    vault = DataVault(KeyStore())
    for revoker, account in ((FATHER, FATHER_WALLET), (PATIENT, PATIENT_WALLET)):
        c = consent(guardians=(FATHER, "did:parent:B"))
        typed = rev.revocation_typed_data(revoker, c.consent_id)
        derived = signed(ids.guardian_account(revoker), typed)
        r = rev.revoke(c, revoker, signature=derived, now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
        assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_SIGNATURE_INVALID and not c.revoked
        assert rows(c.consent_id, "REVOKE_CONSENT")[-1]["result"] == "DENIED"           # the refusal is recorded
        r = rev.revoke(c, revoker, signature=signed(account, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
        assert r["result"] == "REVOKED" and c.revoked and r["revoker_did"] == revoker
    # a guardian of a demonstration identifier has the derived key only, which the application refuses because a chain
    # is configured: the same signature is accepted where the derived keys are (a test may still use them)
    c = consent(guardians=(FATHER, "did:parent:B"))
    derived, _ = rev.sign_revocation("did:parent:B", c.consent_id)
    r = rev.revoke(c, "did:parent:B", signature=derived, now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_SIGNATURE_INVALID
    assert rev.verify_revocation_signature("did:parent:B", c.consent_id, derived, allow_demo_key=True) is True
    # a patient without a registered address cannot sign on the application path at all: the derived key is refused
    # because a chain is configured, not because of an address, as the call that accepts the derived keys shows
    c = consent(patient_address=None)
    typed = rev.revocation_typed_data(PATIENT, c.consent_id)
    for account in (PATIENT_WALLET, ids.guardian_account(PATIENT)):
        assert rev.verify_revocation_signature(PATIENT, c.consent_id, signed(account, typed)) is False
    assert rev.verify_revocation_signature(PATIENT, c.consent_id, signed(ids.guardian_account(PATIENT), typed),
                                           allow_demo_key=True) is True
    r = rev.revoke(c, PATIENT, signature=signed(ids.guardian_account(PATIENT), typed), now=NOW,
                   onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_SIGNATURE_INVALID and not c.revoked
    with pytest.raises(ValueError):
        rev.sign_revocation(FATHER, c.consent_id)                               # a did:key has no derived key


def test_attestation_signed_in_the_clinician_wallet_is_accepted_and_the_derived_key_refused(application, wallet_credentials):
    c = consent()
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    trigger = trg.add_trigger(c, EVENT, attester_role="doctor", now=NOW)
    prepared = trg.prepare_attestation(DOCTOR, c, EVENT, signed_at=NOW)
    assert "signature" not in prepared and prepared["attester_did"] == DOCTOR and prepared["consent_id"] == c.consent_id
    typed = trg.attestation_typed_data(prepared, c.patient_did)
    # the key rebuilt from the identifier string, and the derived key of a demonstration clinician, are refused
    forged = dict(prepared, signature=signed(ids.guardian_account(DOCTOR), typed))
    r = trg.present_attestation(c, forged, now=NOW)
    assert r["VALID"] is False and r["reason"] == trg.ATTESTATION_SIGNATURE_INVALID and not trigger["satisfied"]
    derived = trg.sign_attestation("did:hospital:001", c, EVENT, signed_at=NOW)
    assert trg.verify_attestation_signature(derived, c) is False
    assert trg.verify_attestation_signature(derived, c, allow_demo_key=True) is True
    # the attestation signed in the wallet of the did:key clinician
    r = trg.present_attestation(c, dict(prepared, signature=signed(DOCTOR_WALLET, typed)), now=NOW)
    assert r["VALID"] is True and trigger["satisfied"] is True
    assert rows(c.consent_id, "PRESENT_ATTESTATION")[-1]["result"] == "SUCCESS"


def test_every_signature_of_a_party_is_recovered_one_way(application, wallet_credentials):
    """The revocation request and the attestation are recovered as the approval and the access request are
    (identity_service.recover_address): the second signature that ECDSA allows for the same message, of high s, is
    refused, so one message has one encoding wherever it is verified."""
    def twin(signature):
        raw = bytes.fromhex(signature[2:])
        s = int.from_bytes(raw[32:64], "big")
        return "0x" + (raw[:32] + (ids._SECP256K1_N - s).to_bytes(32, "big") + bytes([55 - raw[64]])).hex()

    c = consent()
    typed = rev.revocation_typed_data(FATHER, c.consent_id)
    sig = signed(FATHER_WALLET, typed)
    assert Account.recover_message(encode_typed_data(full_message=typed), signature=twin(sig)) == FATHER_WALLET.address
    assert rev.verify_revocation_signature(FATHER, c.consent_id, sig) is True
    assert rev.verify_revocation_signature(FATHER, c.consent_id, twin(sig)) is False
    prepared = trg.prepare_attestation(DOCTOR, c, EVENT, signed_at=NOW)
    typed = trg.attestation_typed_data(prepared, c.patient_did)
    sig = signed(DOCTOR_WALLET, typed)
    assert Account.recover_message(encode_typed_data(full_message=typed), signature=twin(sig)) == DOCTOR_WALLET.address
    assert trg.verify_attestation_signature(dict(prepared, signature=sig), c) is True
    assert trg.verify_attestation_signature(dict(prepared, signature=twin(sig)), c) is False
    typed = ids.approval_typed_data(FATHER, c.consent_id, c.commitment)
    sig = signed(FATHER_WALLET, typed)
    assert ids.verify_signature_v2(FATHER, c.consent_id, c.commitment, twin(sig)) is False
    assert ids.recover_address(encode_typed_data(full_message=typed), sig) == FATHER_WALLET.address
    assert ids.recover_address(encode_typed_data(full_message=typed), twin(sig)) is None


def test_wallet_approvals_and_attestation_still_verify_at_the_next_request(application, wallet_credentials):
    """Approvals and attestations are verified again at every request (Algorithm 6.1, where VA counts the approvals
    that verify over the current c, decisions D10 and D11, and Algorithm 6.3): the same binding holds then, and an
    approval that a record carries with a key derived from the identifier makes VA false."""
    c = consent()
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    trg.add_trigger(c, EVENT, attester_role="doctor", now=NOW)
    prepared = trg.prepare_attestation(DOCTOR, c, EVENT, signed_at=NOW)
    attested = dict(prepared, signature=signed(DOCTOR_WALLET, trg.attestation_typed_data(prepared, c.patient_did)))
    assert trg.present_attestation(c, attested, now=NOW)["VALID"] is True
    later = NOW + timedelta(minutes=5)
    assert [t["satisfied"] for t in trg.evaluate_triggers(c)] == [True]
    identity = ids.verify_identity(DOCTOR, role="doctor", now=later, patient=PATIENT)
    m = request_service.decide(c, DOCTOR, ["Observation"], "Treatment", now=later, identity=identity, signed=True)
    assert m["VI"] is True and m["VA"] is True
    # the same record with one approval made by the key rebuilt from the identifier string does not verify any more
    c.signature_data[MOTHER]["signature"] = signed(ids.guardian_account(MOTHER),
                                                   ids.approval_typed_data(MOTHER, c.consent_id, c.commitment))
    assert request_service.decide(c, DOCTOR, ["Observation"], "Treatment", now=later, identity=identity,
                                  signed=True)["VA"] is False


def test_reissue_signed_in_the_patient_wallet_is_accepted_and_the_derived_key_refused(application, wallet_credentials):
    def minor(patient_address=PATIENT_WALLET.address):
        # Layan is eighteen on the day of the test
        c = consent(patient_birth_date="2008-12-12", patient_address=patient_address)
        approve(c, FATHER, FATHER_WALLET)
        approve(c, MOTHER, MOTHER_WALLET)
        assert cap.schedule_majority_transition(c, now=NOW - timedelta(days=30)) is not None
        return c

    calls = []

    def mint(new):
        calls.append(("mint", new.consent_id))
        return {"token_id": 8, "tx_hash": "0x" + "ab" * 32, "block_number": 9, "status": 1}

    def revoke(old):
        calls.append(("revoke", old.token_id))
        return {"tx_hash": "0x" + "cd" * 32, "block_number": 10, "status": 1}

    for account in (ids.guardian_account(PATIENT), PATIENT_WALLET):
        old = minor()
        new = cap.prepare_successor(old, NOW)
        commitment_service.commit_consent(new)
        assert new.patient_address == PATIENT_WALLET.address                 # carried over with the re-issue
        sig = signed(account, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
        r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig,
                                   verify_sig=ids.approval_verifier(new))
        if account is PATIENT_WALLET:
            assert r["status"] == cap.COMPLETED and r["successor_id"] == new.consent_id
            assert new.signature_data[PATIENT]["signature"] == sig and calls[-2:] == [("mint", new.consent_id), ("revoke", "SBT-7")]
        else:
            assert r["status"] == cap.REFUSED and r["reason"] == cap.PATIENT_SIGNATURE_INVALID and calls == []
    # without a signature the default check of the service knows only the derived key, which is refused here
    old, before = minor(), len(calls)
    r = cap.execute_transition(old, mint, revoke, now=NOW)
    assert r["status"] == cap.REFUSED and r["reason"] == cap.PATIENT_SIGNATURE_INVALID and len(calls) == before
    # a prepared consent whose registered address was changed is not the re-issue of the consent
    old = minor()
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    new.patient_address = wallet("someone else").address
    sig = signed(wallet("someone else"), ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig, verify_sig=ids.approval_verifier(new))
    assert r["status"] == cap.REFUSED and r["reason"] == cap.SUCCESSOR_MISMATCH
    # nor can an entry for the patient in guardian_addresses put another key in the place of the registered address
    old = minor()
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    new.guardian_addresses = {PATIENT: wallet("someone else").address}
    assert ids.party_address(new, PATIENT) == PATIENT_WALLET.address
    sig = signed(wallet("someone else"), ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig, verify_sig=ids.approval_verifier(new))
    assert r["status"] == cap.REFUSED and r["reason"] == cap.PATIENT_SIGNATURE_INVALID and not old.revoked
    sig = signed(PATIENT_WALLET, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig, verify_sig=ids.approval_verifier(new))
    assert r["status"] == cap.COMPLETED and new.signature_data[PATIENT]["signer"] == PATIENT_WALLET.address
    # a patient with no registered address: the derived key is refused because a chain is configured, as the call
    # that accepts the derived keys shows, and not because of an address
    before = len(calls)
    for allow, status in ((None, cap.REFUSED), (True, cap.COMPLETED)):
        old = minor(patient_address=None)
        new = cap.prepare_successor(old, NOW)
        commitment_service.commit_consent(new)
        assert new.patient_address is None and ids.party_address(new, PATIENT) is None
        sig = signed(ids.guardian_account(PATIENT), ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
        r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig,
                                   verify_sig=ids.approval_verifier(new, allow_demo_key=allow))
        assert r["status"] == status
        if status == cap.REFUSED:
            assert r["reason"] == cap.PATIENT_SIGNATURE_INVALID and len(calls) == before


def test_access_request_signed_in_the_clinician_wallet_is_accepted_and_the_derived_key_refused(application, wallet_credentials):
    """Line 1 of Algorithm 6.1 (decision D5, the request of package C) under the same binding."""
    c = consent()
    nonce, signals = 77, [int(NOW.timestamp()), 1, 2, 16725, 5, 6, 7]
    prepared = {"statement": {"audit": {"nonce": nonce}, "publicSignals": signals}}
    for requester, account, verified in ((DOCTOR, DOCTOR_WALLET, True),
                                         (DOCTOR, ids.guardian_account(DOCTOR), False),
                                         ("did:hospital:001", ids.guardian_account("did:hospital:001"), False)):
        typed = ids.request_typed_data(requester, c.consent_id, ["Observation"], nonce, signals)
        sig = signed(account, typed)
        assert ids.verify_request_signature(requester, typed, sig) is verified
        evidence = request_service.signed_by_requester(c, requester, ["Observation"], prepared, sig)
        assert evidence["verified"] is verified and evidence["signer"] == account.address
        if not verified:
            assert evidence["reason"] == request_service.SIGNATURE_INVALID
    typed = ids.request_typed_data("did:hospital:001", c.consent_id, ["Observation"], nonce, signals)
    assert ids.verify_request_signature("did:hospital:001", typed, signed(ids.guardian_account("did:hospital:001"), typed),
                                        allow_demo_key=True) is True


# ---------------------------------------------------------------------------
# The patient's wallet address bound inside the commitment (decision SEC1, Chapter 5 point 10, Chapter 6 point 13)
# ---------------------------------------------------------------------------
def _minor(patient_address=PATIENT_WALLET.address):
    """Layan's consent, approved by both guardians in their wallets, with a majority transition due on the day of the
    test (she is eighteen that day)."""
    c = consent(patient_birth_date="2008-12-12", patient_address=patient_address)
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    assert cap.schedule_majority_transition(c, now=NOW - timedelta(days=30)) is not None
    return c


def _onchain_stubs(calls):
    def mint(new):
        calls.append(("mint", new.consent_id))
        return {"token_id": 8, "tx_hash": "0x" + "ab" * 32, "block_number": 9, "status": 1}

    def revoke(old):
        calls.append(("revoke", old.token_id))
        return {"tx_hash": "0x" + "cd" * 32, "block_number": 10, "status": 1}
    return mint, revoke


def test_patient_address_written_over_after_the_approvals_is_refused_at_the_count(application, wallet_credentials):
    """The registered address is the patient field of the opening (commitment_service.patient_field), so the count of
    Algorithm 5.2 (access_service.threshold_check, decision D10) finds the record changed: REJECTED with
    COMMITMENT-NOT-CURRENT and the patient field named, no approval counted, and so no mint. With c computed again
    from the rewritten record, the guardians' approvals over the earlier c do not verify over it."""
    c = consent(token_id=None, token_address=None, state="PENDING_SIGNATURE")
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    assert int(c.commitment_opening["patient"]) == commitment_service.patient_field(PATIENT, PATIENT_WALLET.address)
    check = acc.threshold_check(c)
    assert (check["result"], check["approvals_counted"]) == ("THRESHOLD-MET", sorted([FATHER, MOTHER]))
    committed = (c.commitment, dict(c.commitment_opening))
    c.patient_address = wallet("someone else").address
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["changed_fields"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT", ["patient"])
    assert check["approvals_counted"] == [] and check["approvals_not_counted"] == sorted([FATHER, MOTHER])
    assert check["commitment_recorded"] == c.commitment and check["commitment"] != c.commitment
    assert "(patient changed)" in acc.count_refusal_words(check)
    assert acc.threshold_met(c) is True                                      # the names alone would reach N
    # c and its opening computed again from the rewritten record: the approvals were given over the earlier c
    commitment_service.commit_consent(c)
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_not_counted"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", sorted([FATHER, MOTHER]))
    assert ids.verify_signature_v2(FATHER, c.consent_id, committed[0], c.signature_data[FATHER]["signature"]) is True
    assert ids.verify_signature_v2(FATHER, c.consent_id, c.commitment, c.signature_data[FATHER]["signature"]) is False
    # the record as the guardians approved it counts again
    c.patient_address = PATIENT_WALLET.address
    c.commitment, c.commitment_opening = committed
    assert acc.threshold_check(c)["result"] == "THRESHOLD-MET"


def test_revocation_request_signed_by_a_wallet_written_into_the_record_is_refused(application, wallet_credentials):
    """Whoever can write the record can register another address; the commitment c does not bind it, so the address
    counts for nothing (identity_service.party_address) and the request is refused: revoke() reads the record against c
    first, and the count of Algorithm 5.2 refuses it (COMMITMENT-NOT-CURRENT, the patient field changed). The patient's
    own wallet does not open the rewritten record either: it verifies again once the record holds the address its c
    binds."""
    vault = DataVault(KeyStore())
    c = consent()
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    other = wallet("someone else")
    typed = rev.revocation_typed_data(PATIENT, c.consent_id)
    assert ids.party_address(c, PATIENT) == PATIENT_WALLET.address
    c.patient_address = other.address
    assert ids.party_address(c, PATIENT) is None and commitment_service.patient_address_committed(c) is False
    for account in (other, PATIENT_WALLET):
        r = rev.revoke(c, PATIENT, signature=signed(account, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
        assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_COMMITMENT_NOT_CURRENT and not c.revoked
        assert r["count"]["changed_fields"] == ["patient"]
        row = rows(c.consent_id, "REVOKE_CONSENT")[-1]
        assert row["result"] == "DENIED" and row["metadata"]["count"]["reason"] == "COMMITMENT-NOT-CURRENT"
    assert consent_db.get(c.consent_id).revoked is False
    c.patient_address = PATIENT_WALLET.address
    assert ids.party_address(c, PATIENT) == PATIENT_WALLET.address
    r = rev.revoke(c, PATIENT, signature=signed(other, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_SIGNATURE_INVALID
    r = rev.revoke(c, PATIENT, signature=signed(PATIENT_WALLET, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "REVOKED" and c.revoked and r["revoker_did"] == PATIENT
    # a record without an opening keeps the registered address, as before (the revocation deleted the opening)
    assert c.commitment_opening is None and commitment_service.patient_address_committed(c) is None
    assert ids.party_address(c, PATIENT) == PATIENT_WALLET.address


def test_reissue_signed_by_a_wallet_written_into_the_record_is_refused(application, wallet_credentials):
    """The re-issue at majority carries the registered address over, so the address written into the old record would
    be the one the re-issued consent is signed under. The commitment c the guardians approved does not bind it:
    execute_transition refuses with COMMITMENT-NOT-CURRENT, the patient field named, and nothing is minted or retired.
    With the address its c binds, the patient's wallet re-issues the consent, and the re-issued record is held to the
    same rule at the next request (VI)."""
    calls = []
    mint, revoke = _onchain_stubs(calls)
    old = _minor()
    other = wallet("someone else")
    old.patient_address = other.address                                      # the record rewritten after the approvals
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    assert new.patient_address == other.address                              # carried over as the record stands
    sig = signed(other, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    assert ids.approval_verifier(new)(PATIENT, new.consent_id, sig) is True  # the prepared consent alone would accept it
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig, verify_sig=ids.approval_verifier(new))
    assert (r["status"], r["reason"]) == (cap.REFUSED, "COMMITMENT-NOT-CURRENT") and calls == [] and not old.revoked
    assert cap.COMMITMENT_NOT_CURRENT == acc.COUNT_COMMITMENT_NOT_CURRENT
    row = rows(old.consent_id, "CAPACITY_TRANSITION")[-1]
    assert (row["result"], row["metadata"]["reason"], row["metadata"]["changed_fields"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT", ["patient"])
    assert "not the one bound in its commitment c" in cap.outcome_words(r)
    # the same when the service prepares the successor itself, whoever would sign
    r = cap.execute_transition(old, mint, revoke, now=NOW, verify_sig=ids.approval_verifier(new, allow_demo_key=True))
    assert (r["status"], r["reason"]) == (cap.REFUSED, "COMMITMENT-NOT-CURRENT") and calls == []
    # with the address its commitment binds, the patient's wallet re-issues it
    old.patient_address = PATIENT_WALLET.address
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    sig = signed(PATIENT_WALLET, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig, verify_sig=ids.approval_verifier(new))
    assert r["status"] == cap.COMPLETED and calls == [("mint", new.consent_id), ("revoke", "SBT-7")]
    assert int(new.commitment_opening["patient"]) == commitment_service.patient_field(PATIENT, PATIENT_WALLET.address)
    # the re-issued consent is the patient's alone: its approval is verified again at a request under the same rule,
    # by the count of VA (decision D11)
    new.token_id, new.state = "SBT-8", "ACTIVE"
    identity = ids.verify_identity(DOCTOR, role="doctor", now=NOW, patient=PATIENT)
    assert request_service.decide(new, DOCTOR, ["Observation"], "Treatment", now=NOW, identity=identity, signed=True)["VA"] is True
    new.patient_address = other.address
    assert request_service.decide(new, DOCTOR, ["Observation"], "Treatment", now=NOW, identity=identity, signed=True)["VA"] is False
    assert acc.threshold_check(new)["reason"] == "COMMITMENT-NOT-CURRENT"


def test_patient_address_blanked_and_registered_in_guardian_addresses_binds_nothing(application, wallet_credentials):
    """The commitment c decides the patient's address first, whatever the record registers: with patient_address blanked
    the stored opening binds another patient field, so the record was written over, and an entry for the patient in
    guardian_addresses (which a re-issued consent may carry) is not consulted. The revocation request of the wallet so
    registered is refused, and so is its approval of the re-issued consent at a request (VI) and at the count."""
    vault = DataVault(KeyStore())
    c = consent()
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    other = wallet("someone else")
    c.patient_address, c.guardian_addresses = None, {PATIENT: other.address}
    assert commitment_service.patient_address_committed(c) is False and ids.party_address(c, PATIENT) is None
    assert ids.bound_address(PATIENT, ids.party_address(c, PATIENT)) is None       # a chain is configured: no derived key
    typed = rev.revocation_typed_data(PATIENT, c.consent_id)
    for account in (other, PATIENT_WALLET):
        r = rev.revoke(c, PATIENT, signature=signed(account, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
        assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_COMMITMENT_NOT_CURRENT and not c.revoked
        assert r["count"]["changed_fields"] == ["patient"]                    # the record is read against c first
    assert rows(c.consent_id, "REVOKE_CONSENT")[-1]["result"] == "DENIED"
    # the re-issued consent, the patient's alone, rewritten the same way with the other wallet's approval in place
    old = _minor()
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    sig = signed(PATIENT_WALLET, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    new.signatures = [PATIENT]
    new.signature_data = {PATIENT: {"scheme": "EIP-712", "version": 2, "signer": PATIENT_WALLET.address, "signature": sig}}
    new.token_id, new.state = "SBT-8", "ACTIVE"
    identity = ids.verify_identity(DOCTOR, role="doctor", now=NOW, patient=PATIENT)
    assert request_service.decide(new, DOCTOR, ["Observation"], "Treatment", now=NOW, identity=identity, signed=True)["VI"] is True
    new.patient_address, new.guardian_addresses = None, {PATIENT: other.address}
    forged = signed(other, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    new.signature_data[PATIENT] = {"scheme": "EIP-712", "version": 2, "signer": other.address, "signature": forged}
    assert ids.party_address(new, PATIENT) is None
    assert ids.approval_check(new)(PATIENT, new.consent_id, forged) is False
    assert ids.approval_check(new, allow_demo_key=True)(PATIENT, new.consent_id, forged) is False
    d = request_service.decide(new, DOCTOR, ["Observation"], "Treatment", now=NOW, identity=identity, signed=True)
    assert d["VA"] is False and d["VI"] is True and d["ALLOW"] is False       # the approval is not counted (D11)
    check = acc.threshold_check(new)
    assert (check["result"], check["reason"], check["changed_fields"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT", ["patient"])
    assert check["approvals_counted"] == []
    # with the address its c binds back in the record, the entry in guardian_addresses still counts for nothing
    new.patient_address = PATIENT_WALLET.address
    new.signature_data[PATIENT] = {"scheme": "EIP-712", "version": 2, "signer": PATIENT_WALLET.address, "signature": sig}
    assert ids.party_address(new, PATIENT) == PATIENT_WALLET.address
    assert ids.approval_check(new)(PATIENT, new.consent_id, forged) is False
    assert request_service.decide(new, DOCTOR, ["Observation"], "Treatment", now=NOW, identity=identity, signed=True)["VI"] is True


def test_record_without_an_opening_that_registers_an_address_verifies_no_signature_of_the_patient(application, wallet_credentials):
    """Fail closed: on the application path every unrevoked record is committed and only a revocation deletes the
    opening, so an unrevoked record that registers an address and holds no opening was written over, and nothing binds
    the address. No wallet revokes it, not even the patient's own, and the refusals are recorded. A revoked record
    keeps the registered address, so the patient's second request gives ALREADY_REVOKED. A record that registers no
    address and holds no opening keeps its behaviour: the derived key, where the derived keys are accepted."""
    vault = DataVault(KeyStore())
    c = consent()
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    other = wallet("someone else")
    c.patient_address, c.commitment_opening = other.address, None
    assert commitment_service.patient_address_committed(c) is None and ids.party_address(c, PATIENT) is None
    typed = rev.revocation_typed_data(PATIENT, c.consent_id)
    for account in (other, PATIENT_WALLET):
        # the record holds a c and no opening of it: it is not the record c commits to, and the count refuses it first
        r = rev.revoke(c, PATIENT, signature=signed(account, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
        assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_COMMITMENT_NOT_CURRENT and not c.revoked
        assert rows(c.consent_id, "REVOKE_CONSENT")[-1]["result"] == "DENIED"
    assert consent_db.get(c.consent_id).revoked is False
    # the patient's own address without an opening is refused the same way: no opening, nothing to bind it
    c.patient_address = PATIENT_WALLET.address
    assert ids.party_address(c, PATIENT) is None
    r = rev.revoke(c, PATIENT, signature=signed(PATIENT_WALLET, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_COMMITMENT_NOT_CURRENT and not c.revoked
    # a revoked record keeps the registered address (the revocation deleted the opening): ALREADY_REVOKED
    c = consent()
    typed = rev.revocation_typed_data(PATIENT, c.consent_id)
    r = rev.revoke(c, PATIENT, signature=signed(PATIENT_WALLET, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "REVOKED" and c.revoked and c.commitment_opening is None
    assert commitment_service.patient_address_committed(c) is None and ids.party_address(c, PATIENT) == PATIENT_WALLET.address
    r = rev.revoke(c, PATIENT, signature=signed(PATIENT_WALLET, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "ALREADY_REVOKED"
    r = rev.revoke(c, PATIENT, signature=signed(other, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_SIGNATURE_INVALID
    # a record that registers no address and holds a c without its opening is not the record c commits to either, in
    # demo mode as well
    c = consent(patient_address=None)
    c.commitment_opening = None
    assert ids.party_address(c, PATIENT) is None
    typed = rev.revocation_typed_data(PATIENT, c.consent_id)
    for demo in (None, True):
        r = rev.revoke(c, PATIENT, signature=signed(ids.guardian_account(PATIENT), typed), now=NOW,
                       onchain_revoke=rev.NO_CHAIN, vault=vault, allow_demo_key=demo)
        assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_COMMITMENT_NOT_CURRENT and not c.revoked
    # a record made before the commitment existed (no c, no opening, no address): as before, the derived key where it
    # is accepted
    c.commitment = None
    r = rev.revoke(c, PATIENT, signature=signed(ids.guardian_account(PATIENT), typed), now=NOW, onchain_revoke=rev.NO_CHAIN,
                   vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_SIGNATURE_INVALID         # a chain is configured
    r = rev.revoke(c, PATIENT, signature=signed(ids.guardian_account(PATIENT), typed), now=NOW, onchain_revoke=rev.NO_CHAIN,
                   vault=vault, allow_demo_key=True)
    assert r["result"] == "REVOKED"


def test_reissue_of_a_record_without_an_opening_that_registers_an_address_is_refused(application, wallet_credentials):
    """The same record at the capacity transition: execute_transition refuses it with COMMITMENT-NOT-CURRENT and no
    field named (nothing binds the address, and the count of Algorithm 5.2 refuses a record without an opening the same
    way), whoever signs and whether the successor is given or prepared by the service; nothing is minted or retired. A
    record that registers no address and holds no opening is held to neither rule, as before."""
    calls = []
    mint, revoke = _onchain_stubs(calls)
    old = _minor()
    other = wallet("someone else")
    old.patient_address, old.commitment_opening = other.address, None
    assert commitment_service.patient_address_committed(old) is None
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    assert new.patient_address == other.address                              # carried over as the record stands
    sig = signed(other, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    assert ids.approval_verifier(new)(PATIENT, new.consent_id, sig) is True  # the prepared consent alone would accept it
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig, verify_sig=ids.approval_verifier(new))
    assert (r["status"], r["reason"]) == (cap.REFUSED, "COMMITMENT-NOT-CURRENT") and calls == [] and not old.revoked
    assert r["successor"] is None and r["mint"] is None and r["revoke"] is None
    row = rows(old.consent_id, "CAPACITY_TRANSITION")[-1]
    assert (row["result"], row["metadata"]["reason"], row["metadata"]["changed_fields"]) == ("REJECTED", "COMMITMENT-NOT-CURRENT", None)
    assert "no longer holds the opening of c" in cap.outcome_words(r)
    # the patient's own wallet and address do not open it either, nor does the service preparing the successor itself
    old.patient_address = PATIENT_WALLET.address
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    sig = signed(PATIENT_WALLET, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig, verify_sig=ids.approval_verifier(new))
    assert (r["status"], r["reason"]) == (cap.REFUSED, "COMMITMENT-NOT-CURRENT") and calls == []
    r = cap.execute_transition(old, mint, revoke, now=NOW, verify_sig=ids.approval_verifier(new, allow_demo_key=True))
    assert (r["status"], r["reason"]) == (cap.REFUSED, "COMMITMENT-NOT-CURRENT") and calls == [] and not old.revoked
    # a record that registers no address and holds no opening is held to neither address rule, and the count of
    # Algorithm 5.2, which the re-issue goes through (decision D11), refuses it all the same: without the opening its
    # approvals cannot be verified over the current c, so the record is not re-issued
    old = _minor(patient_address=None)
    old.commitment_opening = None
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    sig = signed(ids.guardian_account(PATIENT), ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig,
                               verify_sig=ids.approval_verifier(new, allow_demo_key=True))
    assert (r["status"], r["reason"]) == (cap.REFUSED, "COMMITMENT-NOT-CURRENT") and calls == [] and not old.revoked
    row = rows(old.consent_id, "CAPACITY_TRANSITION")[-1]
    assert row["metadata"]["changed_fields"] is None and row["metadata"]["approvals_not_counted"] == sorted([FATHER, MOTHER])
    # with its opening the same record is re-issued
    old = _minor(patient_address=None)
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    sig = signed(ids.guardian_account(PATIENT), ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=sig,
                               verify_sig=ids.approval_verifier(new, allow_demo_key=True))
    assert r["status"] == cap.COMPLETED and calls == [("mint", new.consent_id), ("revoke", "SBT-7")]


def test_guardian_that_is_not_a_did_key_is_refused_wherever_the_derived_keys_are(application, wallet_credentials):
    """Decisions D3 and SEC1 at the services: with a chain configured a guardian is bound by a did:key alone. The
    approval and the revocation request of a guardian named by a demonstration identifier are refused even when the
    record registers a wallet address for it and that wallet signs, because the address is a field the holder of the
    record can write. Where the derived keys are accepted (demo mode, the tests) the identifiers keep working, and the
    patient, who is not a did:key, keeps the address bound inside c."""
    vault = DataVault(KeyStore())
    assert ids.did_key_required("did:parent:B") is True and ids.did_key_required(FATHER) is False
    assert ids.did_key_required("did:parent:B", allow_demo_key=True) is False
    assert ids.did_key_required(FATHER, allow_demo_key=False) is False and ids.did_key_required(PATIENT) is True
    registered = wallet("a wallet registered for did:parent:B")
    c = consent(guardians=(FATHER, "did:parent:B"), token_id=None, token_address=None, state="PENDING_SIGNATURE",
                guardian_addresses={"did:parent:B": registered.address})
    sig = signed(registered, ids.approval_typed_data("did:parent:B", c.consent_id, c.commitment))
    assert ids.verify_signature_v2("did:parent:B", c.consent_id, c.commitment, sig, address=registered.address) is True
    assert ids.approval_check(c)("did:parent:B", c.consent_id, sig) is False             # no registered address binds a guardian
    assert ids.approval_check(c, allow_demo_key=True)("did:parent:B", c.consent_id, sig) is True    # where the derived keys are
    c.signatures.append("did:parent:B")
    c.signature_data["did:parent:B"] = {"scheme": "EIP-712", "version": 2, "signer": registered.address, "signature": sig}
    approve(c, FATHER, FATHER_WALLET)
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_not_counted"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", ["did:parent:B"])
    assert acc.threshold_check(c, allow_demo_key=True)["result"] == "THRESHOLD-MET"
    # the revocation request of the same guardian, signed by the registered wallet
    typed = rev.revocation_typed_data("did:parent:B", c.consent_id)
    assert rev.verify_revocation_signature("did:parent:B", c.consent_id, signed(registered, typed), address=registered.address) is True
    # with its approval in the record, the count refuses the record first: that approval does not verify where the
    # derived keys are refused
    r = rev.revoke(c, "did:parent:B", signature=signed(registered, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_APPROVAL_NOT_VERIFIED and not c.revoked
    assert r["count"]["approvals_not_counted"] == ["did:parent:B"]
    # without it (the father alone has approved), the request itself is refused: the guardian is not a did:key
    pending = copy.deepcopy(c)
    pending.signatures.remove("did:parent:B")
    del pending.signature_data["did:parent:B"]
    assert acc.threshold_check(pending)["result"] == "PENDING"
    r = rev.revoke(pending, "did:parent:B", signature=signed(registered, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "DENIED" and r["reason"] == rev.REFUSED_SIGNATURE_INVALID and not pending.revoked
    r = rev.revoke(c, "did:parent:B", signature=signed(registered, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault,
                   allow_demo_key=True)
    assert r["result"] == "REVOKED" and c.revoked
    # the patient is not a did:key: the address bound inside c is her key
    c = consent()
    typed = rev.revocation_typed_data(PATIENT, c.consent_id)
    r = rev.revoke(c, PATIENT, signature=signed(PATIENT_WALLET, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert r["result"] == "REVOKED"


def test_patient_wallet_address_is_registered_with_the_consent_in_its_checksum_form():
    """The address counts for the patient once the record is committed, which the Patient screen does at creation: a
    record that registers an address and holds no opening binds it to nothing (decision SEC1, fail closed)."""
    from services.consent_service import create_consent
    c = create_consent(PATIENT, DOCTOR, [FATHER, MOTHER], ["Observation"], "Treatment", NOW.isoformat(),
                       (NOW + timedelta(days=1)).isoformat(), patient_address=PATIENT_WALLET.address.lower())
    assert c.patient_address == PATIENT_WALLET.address and ids.party_address(c, PATIENT) is None
    commitment_service.commit_consent(c)
    assert ids.party_address(c, PATIENT) == PATIENT_WALLET.address
    assert ids.party_address(c, FATHER) is None                          # a did:key guardian is bound by its identifier
    assert create_consent(PATIENT, DOCTOR, [FATHER], ["Observation"], "Treatment", NOW.isoformat(),
                          (NOW + timedelta(days=1)).isoformat()).patient_address is None
    for bad in ("0x1234", "not an address", 42):
        with pytest.raises(ValueError):
            create_consent(PATIENT, DOCTOR, [FATHER], ["Observation"], "Treatment", NOW.isoformat(),
                           (NOW + timedelta(days=1)).isoformat(), patient_address=bad)


def test_credentials_are_issued_to_the_did_key_of_each_party_wallet(tmp_path, monkeypatch):
    """Decision D3: the credential of a party is issued to the did:key of its wallet, with the role and the claims of
    its demonstration credential (tools/issue_demo_credentials.py --wallets). The demonstration credentials stay."""
    from tools import issue_demo_credentials as tool
    issued = tool.wallet_credentials({"did:parent:A": FATHER, "did:hospital:001": DOCTOR})
    assert [(c["credentialSubject"]["id"], c["credentialSubject"]["role"]) for c in issued] == [(FATHER, "guardian"),
                                                                                              (DOCTOR, "doctor")]
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps({"credentials": tool.demo_credentials() + issued}), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    assert ids.verify_identity(FATHER, role="guardian", now=NOW, patient=tool.LAYAN).valid
    assert ids.verify_identity("did:parent:A", role="guardian", now=NOW, patient=tool.LAYAN).valid
    doctor = ids.verify_identity(DOCTOR, role="doctor", now=NOW, patient=tool.LAYAN)
    assert doctor.valid and doctor.claims["context"] == "AU" and tool.LAYAN in doctor.claims["treatingClinicianOf"]
    with pytest.raises(ValueError):
        tool.wallet_credentials({"did:parent:Z": FATHER})                       # no demonstration credential to follow
    for bad in ("did:parent:B", "did:key:z6MkiTBz1ymuepAQ4HEHYSF1H8quG5GLVVQR3djdX3mDooWp", None):
        with pytest.raises(ValueError):                                         # not a wallet's did:key (Ed25519 cannot sign)
            tool.wallet_credentials({"did:parent:A": bad})


# ---------------------------------------------------------------------------
# The three signatures of Chapter 6 point 13 on the application path
# ---------------------------------------------------------------------------
def test_each_of_the_three_actions_is_refused_without_a_wallet_signature_and_with_the_derived_key(application,
                                                                                                    wallet_credentials):
    """Chapter 6 point 13: the revocation request (Algorithm 6.4, line 1), the clinician's attestation and the patient's
    signature of the consent re-issued at majority (Algorithm 6.3) are each signed in the party's wallet. With a chain
    configured each is refused when it is not signed (no signature, or the empty field a screen passes when nothing was
    signed) and when it is signed with the key derived from the identifier; each refusal changes nothing and is
    recorded. The server signs none of them in the party's place."""
    vault = DataVault(KeyStore())
    for revoker in (FATHER, PATIENT):
        c = consent()
        derived = signed(ids.guardian_account(revoker), rev.revocation_typed_data(revoker, c.consent_id))
        for signature in (None, "", derived):
            r = rev.revoke(c, revoker, signature=signature, now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
            assert (r["result"], r["reason"]) == ("DENIED", rev.REFUSED_SIGNATURE_INVALID) and not c.revoked
            row = rows(c.consent_id, "REVOKE_CONSENT")[-1]
            assert (row["result"], row["actor_did"], row["metadata"]["reason"]) == ("DENIED", revoker, "SIGNATURE-INVALID")
        assert consent_db.get(c.consent_id).revoked is False and c.commitment_opening is not None

    c = consent()
    trigger = trg.add_trigger(c, EVENT, attester_role="doctor", now=NOW)
    prepared = trg.prepare_attestation(DOCTOR, c, EVENT, signed_at=NOW)
    typed = trg.attestation_typed_data(prepared, c.patient_did)
    for presented, reason in ((prepared, trg.ATTESTATION_MALFORMED),
                              (dict(prepared, signature=""), trg.ATTESTATION_MALFORMED),
                              (dict(prepared, signature=signed(ids.guardian_account(DOCTOR), typed)),
                               trg.ATTESTATION_SIGNATURE_INVALID),
                              (trg.sign_attestation("did:hospital:001", c, EVENT, signed_at=NOW),
                               trg.ATTESTATION_SIGNATURE_INVALID)):
        r = trg.present_attestation(c, presented, now=NOW)
        assert (r["VALID"], r["reason"]) == (False, reason) and trigger["satisfied"] is False and not c.attestations
        row = rows(c.consent_id, "PRESENT_ATTESTATION")[-1]
        assert (row["result"], row["metadata"]["reason"]) == ("REJECTED", reason)

    calls = []
    mint, revoke = _onchain_stubs(calls)
    for signature in (None, "", "derived"):
        old = _minor()
        new = cap.prepare_successor(old, NOW)
        commitment_service.commit_consent(new)
        if signature == "derived":
            signature = signed(ids.guardian_account(PATIENT), ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
        # with no signature the service asks the default signer, the derived key, which the check of the wallet refuses
        r = cap.execute_transition(old, mint, revoke, now=NOW, successor=new, signature=signature,
                                   verify_sig=ids.approval_verifier(new))
        assert (r["status"], r["reason"]) == (cap.REFUSED, cap.PATIENT_SIGNATURE_INVALID)
        assert calls == [] and not old.revoked and old.successor_id is None and new.signatures == []
        row = rows(old.consent_id, "CAPACITY_TRANSITION")[-1]
        assert (row["result"], row["metadata"]["reason"]) == ("REJECTED", cap.PATIENT_SIGNATURE_INVALID)
