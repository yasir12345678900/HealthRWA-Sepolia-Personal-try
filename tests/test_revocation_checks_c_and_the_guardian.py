"""Who may revoke, read from what the record cannot rewrite (Algorithm 6.4, line 1; decisions SEC1, D10 and D38;
Chapter 6 point 15(c)).
The record is held by the server, so revoke() reads the patient's wallet address, the guardian set G and the threshold
N against the commitment c first, with the count of Algorithm 5.2 as at issuance: a record that no longer holds the
consent its c commits to is refused (COMMITMENT-NOT-CURRENT), and so is a record whose c is not the c the guardians
approved (APPROVAL-NOT-VERIFIED). A consent that has ended keeps its c until the token is revoked on chain, and its
approvals are verified over that stored c (decision D38). A guardian who revokes passes Algorithm 5.1 first: a guardian
whose credential the issuer revoked, or whose credential names another child, cannot withdraw the consent, and any one
guardian whose credential is valid still revokes alone before majority. Every refusal is recorded. The wallets of these
tests are keys made in the tests themselves. Offline: the chain setting is a name in the environment, and no chain is
read."""
import copy, json
from datetime import datetime, timedelta
import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_keys import keys
from web3 import Web3
from database import audit_db, consent_db
from services import access_service as acc
from services import commitment_service, consent_service, credential_status, did_resolver, revocation_service as rev
from services import identity_service as ids
from services.data_vault import DataVault
from services.key_store import KeyStore

NOW = datetime(2026, 12, 12, 10, 0, 0)
PATIENT = "did:patient:fe621c76-a591-b7be-5668-b77f00240d82"
OTHER_CHILD = "did:patient:5f01f823-c8e8-9e40-c911-54b7b1ad843a"
BORN = "2010-03-14"                                                   # a minor: majority lies in 2028


def wallet(name):
    """A wallet of the test: a key made here, which no identifier derives."""
    return Account.from_key(Web3.keccak(text=f"test wallet: {name}"))


def did_key(account):
    return did_resolver.did_key(keys.PrivateKey(account.key).public_key.to_compressed_bytes())


def signed(account, typed_data):
    """The signature a wallet gives for eth_signTypedData_v4 over this typed data."""
    return "0x" + bytes(account.sign_message(encode_typed_data(full_message=typed_data)).signature).hex()


FATHER_WALLET, MOTHER_WALLET, PATIENT_WALLET, DOCTOR_WALLET = (wallet("Mr Faisal"), wallet("Mrs Huda"), wallet("Layan"),
                                                                wallet("Dr Mitchell"))
REWRITER, UNCLE_WALLET, NOBODY_WALLET = wallet("whoever writes the record"), wallet("the uncle"), wallet("no credential")
FATHER, MOTHER, DOCTOR = did_key(FATHER_WALLET), did_key(MOTHER_WALLET), did_key(DOCTOR_WALLET)
UNCLE, NOBODY, ADDED = did_key(UNCLE_WALLET), did_key(NOBODY_WALLET), did_key(REWRITER)


@pytest.fixture(autouse=True)
def application(tmp_path, monkeypatch):
    """The application path with a chain configured (the derived keys refused), and the credentials of the parties
    issued by the demo issuer into a store of the test, with a status list of the test: the parents name the patient
    as their ward, the uncle names another child, and NOBODY holds no credential."""
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", "0x" + "4c" * 20)
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(tmp_path / "credential_status.json"))
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    issued = [ids.issue_credential(FATHER, "guardian", guardian_of=[PATIENT], ward_birth_dates={PATIENT: BORN}, status_index=601),
              ids.issue_credential(MOTHER, "guardian", guardian_of=[PATIENT], ward_birth_dates={PATIENT: BORN}, status_index=602),
              ids.issue_credential(UNCLE, "guardian", guardian_of=[OTHER_CHILD], status_index=603),
              ids.issue_credential(DOCTOR, "doctor", "Hospital 001", context="AU", treating_clinician_of=[PATIENT])]
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + issued)), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    assert ids.chain_configured() and not ids.demo_key_allowed()


def issued(guardians=(FATHER, MOTHER), approvers=((FATHER, FATHER_WALLET), (MOTHER, MOTHER_WALLET)), threshold=None):
    """The patient's consent as the screens leave it: created with the patient's wallet address, committed, approved by
    its guardians over c in their wallets, its token confirmed on chain, stored."""
    c = consent_service.create_consent(PATIENT, DOCTOR, list(guardians), ["Observation", "Medication"], "Treatment",
                                       (NOW - timedelta(days=1)).isoformat(), (NOW + timedelta(days=30)).isoformat(),
                                       threshold=threshold, context="AU", patient_birth_date=BORN,
                                       patient_address=PATIENT_WALLET.address)
    commitment_service.commit_consent(c)
    for did, account in approvers:
        sig = signed(account, ids.approval_typed_data(did, c.consent_id, c.commitment))
        c.signatures.append(did)
        c.signature_data[did] = {"scheme": "EIP-712", "version": 2, "signer": account.address, "signature": sig}
    c.token_id, c.token_address, c.state = "SBT-7", "0x" + "5a" * 20, "ACTIVE"
    consent_db.save(c)
    return c


def request(c, did, account, ledger=None, onchain_revoke=rev.NO_CHAIN, vault=None, now=NOW, wait=None):
    """The revocation request of `did`, signed by `account` in its wallet. `wait` is the pause before a retry of the
    on-chain revoke (decision D13)."""
    typed = rev.revocation_typed_data(did, c.consent_id)
    return rev.revoke(c, did, signature=signed(account, typed), now=now, onchain_revoke=onchain_revoke,
                      vault=vault if vault is not None else DataVault(KeyStore()), audit=ledger, wait=wait)


def rows(consent_id, action):
    return [e for e in audit_db.get() if e["consent_id"] == consent_id and e["action"] == action]


# ---------------------------------------------------------------------------
# The record against c (decision SEC1)
# ---------------------------------------------------------------------------
def test_patient_address_rewritten_together_with_its_opening_revokes_nothing():
    """The probe of the review: whoever writes the record changes the patient's address and the patient field of the
    opening together, so that the record agrees with its own opening, and signs a revocation as the patient. The
    opening no longer opens the c the guardians approved: the count refuses the record, the request is refused with
    COMMITMENT-NOT-CURRENT and recorded, and nothing is withdrawn."""
    c = issued()
    assert acc.threshold_check(c)["result"] == "THRESHOLD-MET" and ids.party_address(c, PATIENT) == PATIENT_WALLET.address
    c.patient_address = REWRITER.address
    c.commitment_opening["patient"] = str(commitment_service.patient_field(PATIENT, REWRITER.address))
    assert commitment_service.patient_address_committed(c) is True                  # the record agrees with its opening
    assert ids.party_address(c, PATIENT) == REWRITER.address                        # which alone would bind the rewriter
    assert commitment_service.verify_opening(c.commitment, c.commitment_opening) is False
    for account in (REWRITER, PATIENT_WALLET):
        r = request(c, PATIENT, account)
        assert (r["result"], r["reason"], r["revoked"]) == ("DENIED", "COMMITMENT-NOT-CURRENT", False)
        assert r["count"]["result"] == "REJECTED" and r["count"]["changed_fields"] == []
        assert r["count"]["commitment"] != r["count"]["commitment_recorded"] == c.commitment
        row = rows(c.consent_id, "REVOKE_CONSENT")[-1]
        assert (row["result"], row["actor_did"], row["metadata"]["reason"]) == ("DENIED", PATIENT, "COMMITMENT-NOT-CURRENT")
        assert row["metadata"]["count"]["reason"] == "COMMITMENT-NOT-CURRENT"
    assert not c.revoked and consent_db.get(c.consent_id).revoked is False and c.commitment_opening is not None
    assert rev.refusal_words("COMMITMENT-NOT-CURRENT").startswith("the consent record no longer holds the consent")
    # the record as the guardians approved it: the patient's own wallet revokes
    c.patient_address = PATIENT_WALLET.address
    c.commitment_opening["patient"] = str(commitment_service.patient_field(PATIENT, PATIENT_WALLET.address))
    assert (request(c, PATIENT, REWRITER)["reason"]) == "SIGNATURE-INVALID"
    r = request(c, PATIENT, PATIENT_WALLET)
    assert (r["result"], r["revoker_role"]) == ("REVOKED", "Patient") and c.revoked


@pytest.mark.parametrize("rewrite", ["a guardian added to G", "N lowered", "a guardian removed from G"])
def test_guardian_set_or_threshold_rewritten_revokes_nothing(rewrite):
    """The authority of a guardian is read from G, and G and N are terms of c (the guardian digest): a record whose G
    or N was written over is refused before anyone is read from it as a guardian."""
    c = issued()
    revoker, account = ADDED, REWRITER
    if rewrite == "a guardian added to G":
        c.guardian_dids = c.guardian_dids + [ADDED]
    elif rewrite == "N lowered":
        c.threshold, revoker, account = 1, MOTHER, MOTHER_WALLET
    else:
        c.guardian_dids, c.threshold, revoker, account = [FATHER], 1, FATHER, FATHER_WALLET
    r = request(c, revoker, account)
    assert (r["result"], r["reason"]) == ("DENIED", "COMMITMENT-NOT-CURRENT") and not c.revoked
    assert r["count"]["changed_fields"] == ["guardiansDigest"]
    assert rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]["count"]["changed_fields"] == ["guardiansDigest"]


def test_record_committed_again_after_a_rewrite_is_not_the_consent_the_guardians_approved():
    """Whoever writes the record may also compute c and its opening again from the rewritten record, so that the record
    matches its c. The guardians approved the earlier c: their approvals no longer verify, and the request is refused
    with APPROVAL-NOT-VERIFIED."""
    c = issued()
    c.patient_address = REWRITER.address
    commitment_service.commit_consent(c)
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["changed_fields"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", [])
    r = request(c, PATIENT, REWRITER)
    assert (r["result"], r["reason"]) == ("DENIED", "APPROVAL-NOT-VERIFIED") and not c.revoked
    assert r["count"]["approvals_not_counted"] == sorted([FATHER, MOTHER])
    assert "not the consent the guardians approved" in rev.refusal_words("APPROVAL-NOT-VERIFIED")


def test_ended_consent_is_read_against_its_stored_c(monkeypatch):
    """Decision D38: the revocation deletes the opening at once, and the record keeps c and the link to the token until
    the token is revoked on chain. A second request for the consent is read against that stored c: the approvals are
    verified over it, and the request is answered ALREADY_REVOKED. A stored c written over after the revocation is not
    the c the guardians approved, and the request is refused."""
    def node_down(consent):
        raise RuntimeError("the node did not answer")

    def stops(attempt):                    # the process stops before the retry (decision D13): the revoke stays pending
        return False
    c = issued()
    r = request(c, PATIENT, PATIENT_WALLET, onchain_revoke=node_down, wait=stops)
    assert (r["result"], r["pending"]) == ("REVOKED", ["onchain_revoke", "link_deletion"])
    assert c.commitment_opening is None and c.commitment is not None               # the opening is gone, c stays
    check = acc.threshold_check(c)
    assert (check["result"], check["commitment"]) == ("THRESHOLD-MET", c.commitment)
    again = request(c, MOTHER, MOTHER_WALLET, onchain_revoke=rev.NO_CHAIN)
    assert (again["result"], again["revoker_role"]) == ("ALREADY_REVOKED", "Guardian") and again["complete"] is True
    # a revoked record whose stored c is written over
    d = issued()
    request(d, PATIENT, PATIENT_WALLET, onchain_revoke=node_down, wait=stops)
    d.commitment = commitment_service.commitment_hex(12345)
    r = request(d, MOTHER, MOTHER_WALLET, onchain_revoke=rev.NO_CHAIN)
    assert (r["result"], r["reason"]) == ("DENIED", "APPROVAL-NOT-VERIFIED")


# ---------------------------------------------------------------------------
# Algorithm 5.1 for a guardian who revokes (Chapter 6 point 15(c) kept)
# ---------------------------------------------------------------------------
def test_guardian_whose_credential_the_issuer_revoked_cannot_withdraw_and_the_other_guardian_still_can():
    c = issued()
    credential_status.revoke_credential(ids.get_credential(MOTHER))                 # the issuer withdraws Mrs Huda's credential
    assert ids.verify_identity(MOTHER, role="guardian", now=NOW, patient=PATIENT).reason == "CREDENTIAL_REVOKED"
    r = request(c, MOTHER, MOTHER_WALLET)
    assert (r["result"], r["reason"], r["revoker_role"]) == ("DENIED", "CREDENTIAL_REVOKED", "Guardian") and not c.revoked
    assert r["credential_checks"]["Status_valid"] is False and r["credential_checks"]["Time_valid"] is True
    row = rows(c.consent_id, "REVOKE_CONSENT")[-1]
    assert (row["result"], row["actor_did"], row["metadata"]["reason"]) == ("DENIED", MOTHER, "CREDENTIAL_REVOKED")
    assert row["metadata"]["credential_checks"]["Status_valid"] is False
    assert not [e for e in rows(c.consent_id, "IDENTITY_VERIFICATION") if e["actor_did"] == MOTHER]
    assert rev.refusal_words("CREDENTIAL_REVOKED") == "the guardian credential is not valid (the credential was revoked by its issuer)"
    assert consent_db.get(c.consent_id).revoked is False and c.commitment_opening is not None
    # any one guardian whose credential is valid still revokes alone before majority (Chapter 6 point 15(c))
    r = request(c, FATHER, FATHER_WALLET)
    assert (r["result"], r["revoker_role"], r["basis"]) == ("REVOKED", "Guardian", "one guardian before majority")
    (evidence,) = rows(c.consent_id, "IDENTITY_VERIFICATION")                        # line 21 of Algorithm 5.1
    assert (evidence["actor_did"], evidence["result"], evidence["metadata"]["claims"]["guardianOf"]) == (FATHER, "VALID", [PATIENT])


def test_guardian_whose_credential_names_another_child_or_who_holds_none_cannot_withdraw():
    c = issued(guardians=(FATHER, MOTHER, UNCLE, NOBODY), threshold=2)
    for did, account, reason in ((UNCLE, UNCLE_WALLET, "AUTHORITY_MISMATCH"), (NOBODY, NOBODY_WALLET, "CREDENTIAL_NOT_FOUND")):
        r = request(c, did, account)
        assert (r["result"], r["reason"], r["revoker_role"]) == ("DENIED", reason, "Guardian") and not c.revoked
        assert rows(c.consent_id, "REVOKE_CONSENT")[-1]["metadata"]["reason"] == reason
    assert r["credential_checks"]["VC_found"] is False
    assert rev.refusal_words("AUTHORITY_MISMATCH").endswith("(it does not name this guardian as a guardian of the patient)")
    # the patient is not a guardian: no credential is asked of her
    r = request(c, PATIENT, PATIENT_WALLET)
    assert (r["result"], r["revoker_role"]) == ("REVOKED", "Patient")
    assert not rows(c.consent_id, "IDENTITY_VERIFICATION")


def test_guardian_whose_verification_cannot_be_recorded_cannot_withdraw():
    """Line 21 of Algorithm 5.1: a verification whose evidence cannot be recorded is no verification, as at an
    approval. The ledger of the test refuses the evidence and keeps every other record."""
    class Ledger:
        def __init__(self):
            self.kept = []

        def log(self, **row):
            if row.get("action") == "IDENTITY_VERIFICATION":
                raise OSError("the ledger is not writable")
            row.setdefault("event_id", str(len(self.kept)))
            self.kept.append(row)
            return row

        def get(self):
            return list(self.kept)

    ledger = Ledger()
    c = issued()
    r = request(c, FATHER, FATHER_WALLET, ledger=ledger)
    assert (r["result"], r["reason"]) == ("DENIED", "EVIDENCE_NOT_RECORDED") and not c.revoked
    assert [(e["action"], e["result"], e["metadata"]["reason"]) for e in ledger.get()] == [
        ("REVOKE_CONSENT", "DENIED", "EVIDENCE_NOT_RECORDED")]


def test_guardian_with_a_valid_credential_and_another_wallet_is_still_refused_for_the_signature():
    c = issued()
    r = request(c, FATHER, REWRITER)
    assert (r["result"], r["reason"]) == ("DENIED", "SIGNATURE-INVALID") and not c.revoked
    assert not rows(c.consent_id, "IDENTITY_VERIFICATION")                          # recorded only once the request is signed
