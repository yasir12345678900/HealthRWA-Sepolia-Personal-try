"""One key, one party (decisions D3 and SEC1; Chapter 5 points 10 and 12).
A did:key binds its own key, so with a chain configured a guardian, a clinician or an attesting clinician named by a
did:key must be named by the did:key of a secp256k1 key, the key of a wallet, whose address follows from the
identifier. A did:key of an Ed25519 key, or of any other key, has no address of its own: it is refused, and an address
the record registers for it is never taken in its place. A did:key is also written in one form (did:key:<multibase>):
the form with the version written out (did:key:1:<multibase>) names the same key, so the guardian set G is built,
compared and counted in the one form, and one key is one member of G and one approval. The wallets of these tests are
keys made in the tests themselves. Offline: the chain setting is a name in the environment, and no chain is read."""
import copy, json, os, uuid
from datetime import datetime, timedelta
import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_keys import keys
from web3 import Web3
from database import consent_db
from services import access_service as acc
from services import commitment_service, consent_service, did_resolver, revocation_service as rev
from services import identity_service as ids
from services import trigger_service as trg
from services.data_vault import DataVault
from services.key_store import KeyStore

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = datetime(2026, 12, 12, 10, 0, 0)
PATIENT = "did:patient:fe621c76-a591-b7be-5668-b77f00240d82"
BORN = "2010-03-14"
ED25519_DID = "did:key:z6MkiTBz1ymuepAQ4HEHYSF1H8quG5GLVVQR3djdX3mDooWp"        # Ed25519 example of the did:key specification
ED25519_CLINICIAN = did_resolver.did_key(bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"),
                                         "Ed25519")                               # the public key of RFC 8032, test 1


def wallet(name):
    """A wallet of the test: a key made here, which no identifier derives."""
    return Account.from_key(Web3.keccak(text=f"test wallet: {name}"))


def did_key(account):
    return did_resolver.did_key(keys.PrivateKey(account.key).public_key.to_compressed_bytes())


def versioned(did):
    """The same did:key with its version written out: did:key:1:<multibase>."""
    return "did:key:1:" + did.split(":")[2]


def signed(account, typed_data):
    """The signature a wallet gives for eth_signTypedData_v4 over this typed data."""
    return "0x" + bytes(account.sign_message(encode_typed_data(full_message=typed_data)).signature).hex()


FATHER_WALLET, MOTHER_WALLET, PATIENT_WALLET, DOCTOR_WALLET, REGISTERED = (
    wallet("Mr Faisal"), wallet("Mrs Huda"), wallet("Layan"), wallet("Dr Mitchell"), wallet("an address the record registers"))
FATHER, MOTHER, DOCTOR = did_key(FATHER_WALLET), did_key(MOTHER_WALLET), did_key(DOCTOR_WALLET)


@pytest.fixture()
def credentials(tmp_path, monkeypatch):
    """The credentials of the parties, issued by the demo issuer, in a store of the test: the guardians (the Ed25519
    identifier and the second spelling of the father's identifier included) name the patient as their ward, and the
    clinician carries the context AU and treats the patient."""
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    born = {PATIENT: BORN}
    issued = [ids.issue_credential(g, "guardian", guardian_of=[PATIENT], ward_birth_dates=born)
              for g in (FATHER, MOTHER, ED25519_DID, versioned(FATHER))]
    issued.append(ids.issue_credential(DOCTOR, "doctor", "Hospital 001", context="AU", treating_clinician_of=[PATIENT]))
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + issued)), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(tmp_path / "credential_status.json"))
    return path


@pytest.fixture()
def application(monkeypatch):
    """The application path with a chain configured: the setting of the test harness that keeps the derived keys is
    off, as it is in the application."""
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", "0x" + "4c" * 20)
    assert ids.chain_configured() and not ids.demo_key_allowed()


def consent(guardians=(FATHER, MOTHER), threshold=None, **kw):
    """The patient's consent as the Patient screen makes it (create_consent), committed and stored."""
    c = consent_service.create_consent(PATIENT, DOCTOR, list(guardians), ["Observation", "Medication"], "Treatment",
                                       (NOW - timedelta(days=1)).isoformat(), (NOW + timedelta(days=30)).isoformat(),
                                       threshold=threshold, context="AU", patient_birth_date=BORN,
                                       patient_address=PATIENT_WALLET.address)
    for name, value in kw.items():
        setattr(c, name, value)
    commitment_service.commit_consent(c)
    consent_db.save(c)
    return c


def approve(c, did, account):
    """The approval of `did`, signed by `account` over the typed data of the consent, recorded as the screen does."""
    sig = signed(account, ids.approval_typed_data(did, c.consent_id, c.commitment))
    c.signatures.append(did)
    c.signature_data[did] = {"scheme": "EIP-712", "version": 2, "signer": account.address, "signature": sig}
    return sig


# ---------------------------------------------------------------------------
# A did:key of a key that is not secp256k1 is refused with a chain configured
# ---------------------------------------------------------------------------
def test_only_the_did_key_of_a_secp256k1_key_is_the_did_key_of_a_wallet(application):
    assert ids.wallet_did_key(FATHER) is True and ids.wallet_did_key(versioned(FATHER)) is True
    assert ids.wallet_did_key(ED25519_DID) is False                                      # no Ethereum address of its own
    assert ids.wallet_did_key("did:key:z0OIl") is False and ids.wallet_did_key("did:parent:A") is False
    assert ids.wallet_did_key(None) is False and ids.wallet_did_key(5) is False
    # with a chain configured a guardian, a clinician or an attester must be the did:key of a wallet
    assert ids.did_key_required(FATHER) is False and ids.did_key_required(versioned(FATHER)) is False
    for did in (ED25519_DID, "did:key:z0OIl", "did:parent:A", "did:hospital:001"):
        assert ids.did_key_required(did) is True
    # demo mode and the test harness keep the demonstration identifiers and the other keys
    assert all(ids.did_key_required(d, allow_demo_key=True) is False for d in (ED25519_DID, "did:parent:A"))


def test_an_address_the_record_registers_never_stands_for_an_ed25519_did_key(application):
    assert ids.bound_address(ED25519_DID, REGISTERED.address) is None
    assert ids.bound_address(ED25519_DID) is None
    assert ids.bound_address(ED25519_DID, REGISTERED.address, allow_demo_key=True) == REGISTERED.address   # demo mode, as before
    assert ids.bound_address(FATHER, FATHER_WALLET.address) == FATHER_WALLET.address
    assert ids.bound_address(FATHER, REGISTERED.address) is None                     # a secp256k1 did:key binds its own key
    # the revocation request and the attestation signed by the registered wallet verify for nothing
    typed = rev.revocation_typed_data(ED25519_DID, "c-1")
    assert rev.verify_revocation_signature(ED25519_DID, "c-1", signed(REGISTERED, typed), address=REGISTERED.address) is False
    assert rev.verify_revocation_signature(ED25519_DID, "c-1", signed(REGISTERED, typed), address=REGISTERED.address,
                                           allow_demo_key=True) is True
    c = consent()
    attestation = trg.prepare_attestation(ED25519_DID, c, "loss-of-capacity", signed_at=NOW)
    attestation["signature"] = signed(REGISTERED, trg.attestation_typed_data(attestation, c.patient_did))
    assert trg.verify_attestation_signature(attestation, c, address=REGISTERED.address) is False
    assert trg.verify_attestation_signature(attestation, c, address=REGISTERED.address, allow_demo_key=True) is True
    # a clinician named by it has no key that signs a request
    request = ids.request_typed_data(ED25519_DID, c.consent_id, ["Observation"], 7, [1, 1, 1, 16725, 1, 1, 1])
    assert ids.requester_address(ED25519_DID) is None
    assert ids.verify_request_signature(ED25519_DID, request, signed(REGISTERED, request)) is False


def test_an_ed25519_guardian_neither_approves_nor_revokes_through_a_registered_address(application, credentials):
    """The probe of the review: a guardian credential issued to an Ed25519 did:key passes Algorithm 5.1, and the record
    registers a wallet for that identifier. With a chain configured the wallet's approval is not counted, at the count
    of Algorithm 5.2 either, and its revocation request is refused."""
    vault = DataVault(KeyStore())
    assert ids.verify_identity(ED25519_DID, role="guardian", now=NOW, patient=PATIENT).valid
    c = consent(guardians=(FATHER, ED25519_DID), guardian_addresses={ED25519_DID: REGISTERED.address})
    approve(c, FATHER, FATHER_WALLET)
    sig = approve(c, ED25519_DID, REGISTERED)
    assert ids.approval_verifier(c)(ED25519_DID, c.consent_id, sig) is False
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_not_counted"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", [ED25519_DID])
    assert acc.threshold_check(c, allow_demo_key=True)["result"] == "THRESHOLD-MET"     # demo mode, as before
    # the revocation request of the same guardian, signed by the registered wallet
    typed = rev.revocation_typed_data(ED25519_DID, c.consent_id)
    r = rev.revoke(c, ED25519_DID, signature=signed(REGISTERED, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert (r["result"], r["reason"]) == ("DENIED", "APPROVAL-NOT-VERIFIED") and not c.revoked
    pending = copy.deepcopy(c)                                                      # the father alone has approved
    pending.signatures.remove(ED25519_DID)
    del pending.signature_data[ED25519_DID]
    assert acc.threshold_check(pending)["result"] == "PENDING"
    r = rev.revoke(pending, ED25519_DID, signature=signed(REGISTERED, typed), now=NOW, onchain_revoke=rev.NO_CHAIN, vault=vault)
    assert (r["result"], r["reason"]) == ("DENIED", "SIGNATURE-INVALID") and not pending.revoked


# ---------------------------------------------------------------------------
# One form of a did:key: one key is one member of G and one approval
# ---------------------------------------------------------------------------
def test_a_did_key_has_one_form():
    assert did_resolver.canonical_did(versioned(FATHER)) == FATHER and did_resolver.canonical_did(FATHER) == FATHER
    assert did_resolver.canonical_did(versioned(ED25519_DID)) == ED25519_DID
    # every other identifier, and a did:key that does not resolve, is left as it is (it is refused at its resolution)
    for did in ("did:parent:A", PATIENT, "did:key:z0OIl", "did:key:2:" + FATHER.split(":")[2], "did:key:", "", None, 5):
        assert did_resolver.canonical_did(did) == did
    # both forms resolve to the same key
    assert ids.bound_address(versioned(FATHER)) == ids.bound_address(FATHER) == FATHER_WALLET.address


def test_two_forms_of_one_did_key_are_one_guardian_at_creation():
    with pytest.raises(ValueError, match="only once"):
        consent(guardians=(FATHER, versioned(FATHER)))
    with pytest.raises(ValueError, match="listed twice"):
        commitment_service.guardians_digest([FATHER, versioned(FATHER)], 1)
    c = consent(guardians=(versioned(FATHER), MOTHER))                             # G is built in the one form
    assert c.guardian_dids == [FATHER, MOTHER]
    assert commitment_service.guardians_digest([versioned(FATHER), MOTHER], 2) == commitment_service.guardians_digest([FATHER, MOTHER], 2)


def test_two_forms_of_one_did_key_count_once(application, credentials):
    """The probe of the review: one wallet holds credentials for both forms of its identifier, and a record lists both
    in G with N = 2. The wallet signs once under each form: one key is one member of G and one approval, so N cannot
    be met by it alone."""
    assert all(ids.verify_identity(d, role="guardian", now=NOW, patient=PATIENT).valid for d in (FATHER, versioned(FATHER)))
    c = consent(guardians=(FATHER, MOTHER))
    c.guardian_dids = [FATHER, versioned(FATHER)]                                  # the record written with both forms
    assert acc.threshold_valid(c) is False                                         # |G| is one key: N = 2 is no threshold
    for d in (FATHER, versioned(FATHER)):
        approve(c, d, FATHER_WALLET)
    assert acc.guardian_approvals(c) == {FATHER}
    assert acc.threshold_met(c) is False and acc.threshold_check(c)["result"] != "THRESHOLD-MET"
    # with the mother in G, the father's two approvals are one approval and the mother's is still missing
    c = consent(guardians=(FATHER, MOTHER))
    for d in (FATHER, versioned(FATHER)):
        approve(c, d, FATHER_WALLET)
    assert acc.guardian_approvals(c) == {FATHER}
    check = acc.threshold_check(c)
    assert (check["result"], check["approvals_recorded"], check["approvals_counted"]) == ("PENDING", [FATHER], [FATHER])
    approve(c, MOTHER, MOTHER_WALLET)
    check = acc.threshold_check(c)
    assert (check["result"], check["approvals_counted"]) == ("THRESHOLD-MET", sorted([FATHER, MOTHER]))
    # an approval recorded under the other form that does not verify keeps the key from being counted
    c.signature_data[versioned(FATHER)]["signature"] = signed(wallet("another wallet"),
                                                               ids.approval_typed_data(versioned(FATHER), c.consent_id, c.commitment))
    check = acc.threshold_check(c)
    assert (check["result"], check["reason"], check["approvals_not_counted"]) == ("REJECTED", "APPROVAL-NOT-VERIFIED", [FATHER])


def test_the_other_form_of_a_guardian_revokes_as_that_guardian(application, credentials, monkeypatch):
    """The revoker is compared with G in the one form, and Algorithm 5.1 reads the credential of the member of G."""
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:                       # no credential for the other form
        data = json.load(f)
    data["credentials"] = [x for x in data["credentials"] if x["credentialSubject"]["id"] != versioned(FATHER)]
    with open(ids.CREDENTIALS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f)
    ids._store.update(path=None, mtime=None)                                       # the store is read again
    assert ids.get_credential(versioned(FATHER)) is None and ids.get_credential(FATHER) is not None
    c = consent(guardians=(FATHER, MOTHER))
    approve(c, FATHER, FATHER_WALLET)
    approve(c, MOTHER, MOTHER_WALLET)
    authority = rev.revocation_authority(c, versioned(FATHER), NOW)
    assert (authority["authorised"], authority["role"]) == (True, "Guardian")
    typed = rev.revocation_typed_data(versioned(FATHER), c.consent_id)
    r = rev.revoke(c, versioned(FATHER), signature=signed(FATHER_WALLET, typed), now=NOW, onchain_revoke=rev.NO_CHAIN,
                   vault=DataVault(KeyStore()))
    assert (r["result"], r["revoker_role"]) == ("REVOKED", "Guardian")


# ---------------------------------------------------------------------------
# The Patient screen
# ---------------------------------------------------------------------------
@pytest.fixture()
def app_test(monkeypatch):
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    monkeypatch.chdir(ROOT)
    return AppTest


def test_patient_form_refuses_an_ed25519_did_key_and_builds_g_in_one_form(app_test, monkeypatch, tmp_path):
    """With a chain configured: an Ed25519 did:key named as a guardian or as the clinician is refused, two forms of one
    guardian are one guardian named twice, and a guardian given in the form with the version written out enters G in
    the one form."""
    from tools.issue_demo_credentials import BIRTH_DATES, LAYAN
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setattr(ids, "chain_configured", lambda: True)
    born = {LAYAN: BIRTH_DATES[LAYAN]}
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + [
        ids.issue_credential(g, "guardian", guardian_of=[LAYAN], ward_birth_dates=born) for g in (FATHER, MOTHER, ED25519_DID)] + [
        ids.issue_credential(d, "doctor", "Hospital 001", context="AU") for d in (DOCTOR, ED25519_CLINICIAN)])),
        encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    layan = wallet("Layan").address

    def create(clinician, guardians):
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(LAYAN).run()
        at.multiselect[0].set_value(["Observation"]).run()
        [t for t in at.text_input if t.label == "Authorised Clinician DID"][0].set_value(clinician).run()
        [t for t in at.text_input if t.label.startswith("Patient Wallet Address")][0].set_value(layan).run()
        [t for t in at.text_area if t.label.startswith("Designated Guardian DIDs")][0].set_value(guardians).run()
        [b for b in at.button if b.label == "Initial Consent"][0].click().run()
        return at

    before = set(consent_db.CONSENTS)
    words = ("With a chain configured the guardians and the clinician sign with their wallets: each must be the "
             "did:key identifier of a wallet ({}).")
    at = create(DOCTOR, f"{FATHER},{ED25519_DID}")
    assert [e.value for e in at.error] == [words.format(ED25519_DID)]
    at = create(ED25519_CLINICIAN, f"{FATHER},{MOTHER}")
    assert [e.value for e in at.error] == [words.format(ED25519_CLINICIAN)]
    at = create(DOCTOR, f"{FATHER},{versioned(FATHER)}")
    assert [e.value for e in at.error] == ["Each guardian DID may appear only once."]
    assert set(consent_db.CONSENTS) == before                                     # nothing was created
    at = create(DOCTOR, f"{versioned(FATHER)},{MOTHER}")
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (made,) = set(consent_db.CONSENTS) - before
    assert consent_db.get(made).guardian_dids == [FATHER, MOTHER]
    # at the approval: a consent whose G names an Ed25519 did:key (made outside the form) offers it no signing step
    mixed = consent_service.create_consent(LAYAN, DOCTOR, [FATHER, ED25519_DID], ["Observation"], "Treatment",
                                           (NOW - timedelta(days=1)).isoformat(), (NOW + timedelta(days=30)).isoformat(),
                                           patient_birth_date=BIRTH_DATES[LAYAN], patient_address=layan)
    commitment_service.commit_consent(mixed)
    consent_db.save(mixed)
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Guardian").run()
    [t for t in at.text_input if t.label == "Enter Target Consent ID"][0].set_value(mixed.consent_id).run()
    [x for x in at.selectbox if x.label == "Select Your Guardian DID Identity"][0].set_value(ED25519_DID).run()
    assert [e.value for e in at.error] == [
        "With a chain configured a guardian signs with its wallet and must be the did:key identifier of that wallet: "
        f"{ED25519_DID} is not the did:key of a wallet (a secp256k1 key), so no key is bound to it and its approval is "
        "refused."]
    assert not [t for t in at.text_input if t.label.startswith("Signature of the approval")]
