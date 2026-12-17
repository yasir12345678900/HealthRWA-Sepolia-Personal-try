"""Who may attest the event of a conditional trigger, and what an adversary cannot make of an attestation (Algorithm
6.3; decision D23; Chapter 6 points 13 and 14).
An attestation is accepted only from a participant whose credential is valid, not revoked by its issuer, and carries
the role the trigger names (the clinician role here), signed in the wallet of the did:key identifier the credential is
issued to. The three scenarios of Chapter 6 point 14 are refused and recorded: an attestation that is forged, one
replayed from another consent, and one signed by a clinician with no authority to attest (a credential its issuer
revoked, or a credential of another role). The authority is as built: any clinician with a valid credential of that
role may attest, and no treating-clinician claim is asked. The address of the key that signed is stored with the
attestation, and the check made again at each request verifies it. The wallets of these tests are keys made in the
tests themselves. Offline: the chain setting is a name in the environment, and no chain is read."""
import copy, json, uuid
from datetime import datetime, timedelta
import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_keys import keys
from web3 import Web3
from models.consent import Consent
from database import audit_db, consent_db
from services import capacity_service as cap
from services import commitment_service, credential_status, did_resolver, request_service
from services import identity_service as ids
from services import trigger_service as trg
from services.data_vault import DataVault
from services.key_store import KeyStore

NOW = datetime(2026, 12, 12, 10, 0, 0)
LATER = NOW + timedelta(minutes=5)
PATIENT = "did:patient:fe621c76-a591-b7be-5668-b77f00240d82"
EVENT = "loss-of-capacity"


def wallet(name):
    """A wallet of the test: a key made here, which no identifier derives."""
    return Account.from_key(Web3.keccak(text=f"test wallet: {name}"))


def did_key(account):
    return did_resolver.did_key(keys.PrivateKey(account.key).public_key.to_compressed_bytes())


def signed(account, typed_data):
    """The signature a wallet gives for eth_signTypedData_v4 over this typed data."""
    return "0x" + bytes(account.sign_message(encode_typed_data(full_message=typed_data)).signature).hex()


FATHER_WALLET, MOTHER_WALLET, PATIENT_WALLET = wallet("Mr Faisal"), wallet("Mrs Huda"), wallet("Layan")
DOCTOR_WALLET, ATTESTER_WALLET = wallet("Dr Mitchell"), wallet("the attesting clinician")
STRUCK_WALLET, FORGER_WALLET = wallet("a clinician whose credential was revoked"), wallet("no credential")
FATHER, MOTHER, DOCTOR = did_key(FATHER_WALLET), did_key(MOTHER_WALLET), did_key(DOCTOR_WALLET)
ATTESTER, STRUCK, FORGER = did_key(ATTESTER_WALLET), did_key(STRUCK_WALLET), did_key(FORGER_WALLET)


@pytest.fixture(autouse=True)
def application(tmp_path, monkeypatch):
    """The application path with a chain configured (the derived keys refused), and the credentials of the parties
    issued by the demo issuer to their did:key identifiers, in a store of the test, with a status list of the test.
    Dr Mitchell treats the patient and is the clinician the consent names; the attesting clinician holds a valid
    clinician credential that names no patient; a third clinician holds one that its issuer will revoke; FORGER holds
    none."""
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", "0x" + "4c" * 20)
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(tmp_path / "credential_status.json"))
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    issued = [ids.issue_credential(FATHER, "guardian", guardian_of=[PATIENT], status_index=801),
              ids.issue_credential(MOTHER, "guardian", guardian_of=[PATIENT], status_index=802),
              ids.issue_credential(DOCTOR, "doctor", "Hospital 001", context="AU", treating_clinician_of=[PATIENT],
                                   status_index=803),
              ids.issue_credential(ATTESTER, "doctor", "Hospital 002", context="AU", status_index=804),
              ids.issue_credential(STRUCK, "doctor", "Hospital 003", context="AU", status_index=805)]
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + issued)), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    assert ids.chain_configured() and not ids.demo_key_allowed()


def consent(**kw):
    """Layan's consent, committed, approved by both guardians over c in their wallets, its token confirmed on chain,
    with a trigger that waits for a clinician to attest the loss of capacity."""
    c = Consent(consent_id="aa-" + str(uuid.uuid4()), patient_did=PATIENT, requester_did=DOCTOR,
                guardian_dids=[FATHER, MOTHER], purpose="Treatment", scope=["Observation", "Medication"], threshold=2,
                start_date=(NOW - timedelta(days=1)).isoformat(), expiry_date=(NOW + timedelta(days=30)).isoformat(),
                state="ACTIVE", patient_address=PATIENT_WALLET.address)
    for name, value in kw.items():
        setattr(c, name, value)
    commitment_service.commit_consent(c)
    for did, account in ((FATHER, FATHER_WALLET), (MOTHER, MOTHER_WALLET)):
        sig = signed(account, ids.approval_typed_data(did, c.consent_id, c.commitment))
        c.signatures.append(did)
        c.signature_data[did] = {"scheme": "EIP-712", "version": 2, "signer": account.address, "signature": sig}
    c.token_id, c.token_address = "SBT-7", "0x" + "5a" * 20
    trg.add_trigger(c, EVENT, attester_role="doctor", now=NOW - timedelta(hours=1))
    consent_db.save(c)
    return c


def attestation(c, did, account, event=EVENT, signed_at=NOW):
    """The attestation of `did` for consent `c`, prepared as the Clinician screen prepares it and signed by `account`."""
    prepared = trg.prepare_attestation(did, c, event, signed_at=signed_at)
    return dict(prepared, signature=signed(account, trg.attestation_typed_data(prepared, c.patient_did)))


def rows(consent_id, action):
    return [e for e in audit_db.get() if e["consent_id"] == consent_id and e["action"] == action]


def refused(c, presented, reason, **kw):
    """Present an attestation that must be refused: nothing in the consent changes, it still waits on its trigger, and
    the refusal is recorded in the ledger with its reason. Returns the answer and the ledger row."""
    before = (copy.deepcopy(c.triggers), copy.deepcopy(c.attestations))
    r = trg.present_attestation(c, presented, now=NOW, **kw)
    assert (r["VALID"], r["reason"]) == (False, reason), r
    assert (c.triggers, c.attestations) == before and trg.waiting_triggers(c)
    row = rows(c.consent_id, "PRESENT_ATTESTATION")[-1]
    assert (row["result"], row["metadata"]["reason"]) == ("REJECTED", reason)
    assert "signer" not in row["metadata"]                              # no key is recorded for a refusal
    assert row["metadata"]["attestation_id"] == presented["id"] and "attestation" not in row["metadata"]
    return r, row


def decision(c, now=LATER):
    """The next request of Dr Mitchell, as the request path takes it: the triggers evaluated again (Algorithm 6.3),
    then the decision matrix of the signed request (Algorithm 6.1)."""
    cap.evaluate_conditions(c, now)
    identity = ids.verify_identity(DOCTOR, role="doctor", now=now, patient=PATIENT)
    return request_service.decide(c, DOCTOR, ["Observation"], "Treatment", now=now, identity=identity, signed=True)


# ---------------------------------------------------------------------------
# Chapter 6 point 14: the three attestations of an adversary (decision D23)
# ---------------------------------------------------------------------------
def test_forged_attestation_is_refused_and_recorded():
    """An attestation that the attester did not sign, in any of its forms, is refused with ATTESTATION-SIGNATURE-INVALID
    and recorded; the consent keeps waiting and the next request is still refused with AWAITING-TRIGGER."""
    c = consent()
    genuine = attestation(c, ATTESTER, ATTESTER_WALLET)
    approval = c.signature_data[FATHER]["signature"]                   # a signature of another kind
    forged = [attestation(c, ATTESTER, FORGER_WALLET),                  # signed in another wallet in the attester's name
              attestation(c, ATTESTER, ids.guardian_account(ATTESTER)),  # the key rebuilt from the identifier string
              dict(genuine, attester_did=DOCTOR),                       # another clinician named as the signer
              dict(genuine, signed_at=(NOW - timedelta(hours=2)).isoformat()),
              dict(genuine, id="att-changed"),
              dict(genuine, signature=approval),
              dict(attestation(c, ATTESTER, FORGER_WALLET), signer=FORGER_WALLET.address),   # with the forger's key named
              dict(genuine, signer=FORGER_WALLET.address)]              # a genuine one carrying another key
    for presented in forged:
        r, row = refused(c, presented, trg.ATTESTATION_SIGNATURE_INVALID)
        assert r["checks"]["Sig_valid"] is False and row["metadata"]["checks"]["Sig_valid"] is False
    # the demonstration clinician holds a valid clinician credential, and its derived key is refused on this path: an
    # attester is bound by a did:key alone (decision D3)
    demo = trg.sign_attestation("did:hospital:002", c, EVENT, signed_at=NOW)
    r, _ = refused(c, demo, trg.ATTESTATION_SIGNATURE_INVALID)
    assert r["checks"]["Attester_valid"] is True and r["checks"]["Sig_valid"] is False
    assert trg.verify_attestation_signature(demo, c, address=ids.guardian_address("did:hospital:002")) is False
    m = decision(c)
    assert m["VL"] is False and m["ALLOW"] is False and "AWAITING-TRIGGER" in m["DENY"]
    # positive control: the attestation the attester signed, untouched
    assert trg.present_attestation(c, genuine, now=NOW)["VALID"] is True and decision(c)["ALLOW"] is True


def test_attestation_replayed_from_another_consent_is_refused_and_recorded():
    """An attestation accepted for one consent of the patient is refused for another, whether its consent identifier
    is kept, rewritten or removed. The consent a re-issue replaced is another consent too: an attestation signed for it
    and presented to the re-issued consent is refused, while the one it took over at the re-issue still satisfies its
    trigger at the next request."""
    c, other = consent(), consent()
    used = attestation(other, ATTESTER, ATTESTER_WALLET)
    assert trg.present_attestation(other, used, now=NOW)["VALID"] is True   # accepted where it was signed
    recorded = other.attestations[0]
    assert recorded["consent_id"] == other.consent_id and recorded["signer"] == ATTESTER_WALLET.address
    for replayed in (used, recorded, dict(used, consent_id=c.consent_id),
                     {k: v for k, v in used.items() if k != "consent_id"}):
        r, row = refused(c, replayed, trg.ATTESTATION_SIGNATURE_INVALID)
        assert r["checks"]["Attester_valid"] is True                     # the attester holds authority: only the
        assert row["actor_did"] == ATTESTER                              # binding to the consent fails
    assert trg.verify_attestation_signature(recorded, c) is False

    # the re-issue at majority: Layan is eighteen on the day of the test
    old = consent(patient_birth_date="2008-12-12")
    trg.add_trigger(old, "second-opinion", attester_role="doctor", now=NOW - timedelta(hours=1))
    assert trg.present_attestation(old, attestation(old, ATTESTER, ATTESTER_WALLET), now=NOW)["VALID"] is True
    kept = attestation(old, DOCTOR, DOCTOR_WALLET, event="second-opinion")   # signed for the old consent, kept back
    assert cap.schedule_majority_transition(old, now=NOW - timedelta(days=30)) is not None
    new = cap.prepare_successor(old, NOW)
    commitment_service.commit_consent(new)
    sig = signed(PATIENT_WALLET, ids.approval_typed_data(PATIENT, new.consent_id, new.commitment))
    receipts = iter([{"token_id": 8, "tx_hash": "0x" + "ab" * 32, "block_number": 9, "status": 1},
                     {"tx_hash": "0x" + "cd" * 32, "block_number": 10, "status": 1}])
    r = cap.execute_transition(old, lambda _new: next(receipts), lambda _old: next(receipts), now=NOW, successor=new,
                               signature=sig, verify_sig=ids.approval_verifier(new), vault=DataVault(KeyStore()))
    assert r["status"] == cap.COMPLETED and new.predecessor_id == old.consent_id
    new.signature_data[PATIENT]["version"] = 2                          # as the Patient screen records it
    new.token_address = old.token_address                               # the mint of the re-issue, confirmed on chain
    r, _ = refused(new, kept, trg.ATTESTATION_SIGNATURE_INVALID)
    assert trg.verify_attestation_signature(kept, new) is True           # the one rule that accepts the old identifier
    # the attestation taken over at the re-issue still satisfies its trigger; the other trigger still waits
    ev = cap.evaluate_conditions(new, LATER)
    assert [t["satisfied"] for t in ev["triggers"]] == [True, False] and ev["deny_codes"] == ["AWAITING-TRIGGER"]
    assert new.attestations[0]["consent_id"] == old.consent_id and new.attestations[0]["signer"] == ATTESTER_WALLET.address
    # the same event attested for the re-issued consent itself is accepted
    assert trg.present_attestation(new, attestation(new, DOCTOR, DOCTOR_WALLET, event="second-opinion"),
                                   now=NOW)["VALID"] is True
    assert cap.evaluate_conditions(new, LATER)["state"] == "ACTIVE"


@pytest.mark.parametrize("verify_did", [None, ids.verify_identity], ids=["default check", "check of the screen"])
def test_attestation_by_a_clinician_with_no_authority_is_refused_and_recorded(verify_did):
    """Decision D23, as built: the attester needs a valid credential with the role the trigger names. A clinician whose
    credential the issuer revoked, a guardian (a valid credential of another role) and a key with no credential each
    sign correctly in their own wallets and are refused with ATTESTER-NOT-AUTHORISED; the record keeps the exit of
    Algorithm 5.1 beside it. The authority is not narrowed further: a clinician the consent does not name, whose
    credential names no patient, attests."""
    c = consent()
    by_struck = attestation(c, STRUCK, STRUCK_WALLET)
    before = trg.check_attestation(c, c.triggers[0], by_struck, NOW, verify_did)
    assert before["VALID"] is True                                       # until the issuer revokes the credential
    credential_status.revoke_credential(ids.get_credential(STRUCK))
    assert ids.verify_identity(STRUCK, role="doctor", now=NOW).reason == "CREDENTIAL_REVOKED"
    for did, account, exit_ in ((STRUCK, STRUCK_WALLET, "CREDENTIAL_REVOKED"),
                                (FATHER, FATHER_WALLET, "AUTHORITY_MISMATCH"),
                                (FORGER, FORGER_WALLET, "CREDENTIAL_NOT_FOUND")):
        r, row = refused(c, attestation(c, did, account), trg.ATTESTER_NOT_AUTHORISED, verify_did=verify_did)
        assert r["checks"]["Sig_valid"] is True and r["checks"]["Attester_valid"] is False
        assert r["checks"]["identity_reason"] == exit_ and row["metadata"]["checks"]["identity_reason"] == exit_
        assert row["actor_did"] == did and row["result"] == "REJECTED"
    assert row["metadata"]["checks"]["credential_id"] is None            # FORGER holds no credential
    struck_row = [e for e in rows(c.consent_id, "PRESENT_ATTESTATION") if e["actor_did"] == STRUCK][-1]
    assert struck_row["metadata"]["checks"]["credential_id"] == ids.get_credential(STRUCK)["id"]
    assert trg.refusal_words(trg.ATTESTER_NOT_AUTHORISED) == "the attester holds no valid credential with the required role"
    assert decision(c)["ALLOW"] is False
    # any clinician with a valid clinician credential attests: the attesting clinician is not the clinician the
    # consent names and treats no patient (no treating-clinician check, decision D23)
    assert ATTESTER != c.requester_did and not ids.verify_identity(ATTESTER, role="doctor", now=NOW).claims["treatingClinicianOf"]
    r = trg.present_attestation(c, attestation(c, ATTESTER, ATTESTER_WALLET), now=NOW, verify_did=verify_did)
    assert r["VALID"] is True and r["checks"]["identity_reason"] is None
    assert decision(c)["ALLOW"] is True


# ---------------------------------------------------------------------------
# The key bound to the attester, stored with the attestation (Chapter 6 point 13)
# ---------------------------------------------------------------------------
def test_wallet_signed_attestation_keeps_its_trigger_satisfied_at_the_next_request():
    """The address of the wallet that signed is stored with the attestation and written to the ledger. At the next
    request the attestation is verified again against the key of the attester's did:key, which must be the stored key:
    the trigger stays satisfied and the request is allowed. A record whose stored key, attester or signature was
    written over sets the trigger back and the request is refused with AWAITING-TRIGGER."""
    c = consent()
    assert decision(c, NOW)["ALLOW"] is False                            # the trigger holds the consent back
    r = trg.present_attestation(c, attestation(c, ATTESTER, ATTESTER_WALLET), now=NOW)
    assert r["VALID"] is True
    (record,) = c.attestations
    assert record["signer"] == ATTESTER_WALLET.address == ids.bound_address(ATTESTER, allow_demo_key=False)
    assert consent_db.get(c.consent_id).attestations[0]["signer"] == ATTESTER_WALLET.address
    row = rows(c.consent_id, "PRESENT_ATTESTATION")[-1]
    assert (row["result"], row["actor_did"], row["metadata"]["signer"]) == ("SUCCESS", ATTESTER, ATTESTER_WALLET.address)
    assert row["metadata"]["attestation_id"] == record["id"] and "attestation" not in row["metadata"]
    for later in (LATER, LATER + timedelta(days=1)):                     # every next request
        m = decision(c, later)
        assert m["VL"] is True and m["ALLOW"] is True and "AWAITING-TRIGGER" not in m["DENY"]
    assert [t["satisfied"] for t in trg.evaluate_triggers(c)] == [True] and not rows(c.consent_id, "TRIGGER_CHECK")
    # the record written over: another stored key, another attester, or a signature of another wallet
    kept = copy.deepcopy(record)
    for name, value in (("signer", FORGER_WALLET.address), ("signer", "not an address"), ("attester_did", DOCTOR),
                        ("signature", signed(FORGER_WALLET, trg.attestation_typed_data(record, PATIENT)))):
        c.attestations[0] = dict(kept, **{name: value})
        c.triggers[0].update(satisfied=True, attestation_id=kept["id"])
        m = decision(c)
        assert m["ALLOW"] is False and "AWAITING-TRIGGER" in m["DENY"] and c.triggers[0]["satisfied"] is False
        assert rows(c.consent_id, "TRIGGER_CHECK")[-1]["metadata"]["set_back"][0]["reason"] == trg.ATTESTATION_SIGNATURE_INVALID
    # the record as it was stored satisfies the trigger again
    c.attestations[0] = kept
    c.triggers[0].update(satisfied=True, attestation_id=kept["id"])
    assert decision(c)["ALLOW"] is True
