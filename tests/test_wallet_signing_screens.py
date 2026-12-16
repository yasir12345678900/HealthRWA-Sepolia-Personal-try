"""The signing step on the screens, with Streamlit's test runner (no browser; decisions D3 and D4): the Patient form
with a chain configured, the wallet identifier of the sidebar, the button of the demonstration key, and the words of
the wallet. With a chain configured is the setting as identity_service reads it (chain_configured): it is not put in
the environment, so no other part of the page reads a chain. The wallets are keys made in the tests."""
import json, os
import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_keys import keys
from web3 import Web3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = "Sign with the demonstration key (demonstration only: no chain is configured)"

# One signing step on a page of its own, for the signer, the registered address and the error of the wallet given.
STEP = """import sys
sys.path.insert(0, {root!r})
import streamlit as st
from services import identity_service as ids, wallet_signing
typed = ids.approval_typed_data({signer!r}, "consent-of-the-page", 12345)
if {error!r}:
    st.session_state["wallet_sig:page:error"] = {error!r}
wallet_signing.signing_step(typed, {signer!r}, "wallet_sig:page", demo_label={demo!r}, address={address!r})
"""


@pytest.fixture()
def app_test(monkeypatch):
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    monkeypatch.chdir(ROOT)
    for k in ("CONTRACT_ADDRESS", "PRIVATE_KEY", "RPC_URL", "SEPOLIA_RPC_URL"):
        monkeypatch.delenv(k, raising=False)
    return AppTest


@pytest.fixture()
def chain_configured(monkeypatch):
    """The application with a chain configured, as identity_service sees it: the derived keys are refused and no
    button of the demonstration key is offered."""
    from services import identity_service as ids
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setattr(ids, "chain_configured", lambda: True)
    assert not ids.demo_key_allowed()


def wallet(name):
    return Account.from_key(Web3.keccak(text=f"test wallet: {name}"))


def did_key(account):
    from services import did_resolver
    return did_resolver.did_key(keys.PrivateKey(account.key).public_key.to_compressed_bytes())


def signed(account, typed_data):
    return "0x" + bytes(account.sign_message(encode_typed_data(full_message=typed_data)).signature).hex()


def _step(AppTest, signer, address=None, error=""):
    return AppTest.from_string(STEP.format(root=ROOT, signer=signer, address=address, error=error, demo=DEMO),
                               default_timeout=60).run()


def test_patient_form_with_a_chain_configured_requires_wallet_identifiers_and_the_patient_address(
        app_test, chain_configured, tmp_path, monkeypatch):
    """Decision D3 where the consent is made: with a chain configured the guardians and the clinician must be did:key
    identifiers of wallets, and the patient's wallet address is required. Nothing is created until both hold."""
    from database import consent_db
    from services import identity_service as ids
    from tools.issue_demo_credentials import BIRTH_DATES, LAYAN
    father, mother, doctor = (did_key(wallet(n)) for n in ("Mr Faisal", "Mrs Huda", "Dr Mitchell"))
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    path = tmp_path / "credentials.json"
    born = {LAYAN: BIRTH_DATES[LAYAN]}                    # her date of birth, carried beside her (Chapter 6 point 11(b))
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + [
        ids.issue_credential(father, "guardian", guardian_of=[LAYAN], ward_birth_dates=born),
        ids.issue_credential(mother, "guardian", guardian_of=[LAYAN], ward_birth_dates=born),
        ids.issue_credential(doctor, "doctor", "Hospital 001", context="AU")])), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    layan = wallet("Layan").address

    def create(clinician, guardians, address=""):
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(LAYAN).run()
        at.multiselect[0].set_value(["Observation"]).run()
        [t for t in at.text_input if t.label == "Authorised Clinician DID"][0].set_value(clinician).run()
        [t for t in at.text_input if t.label.startswith("Patient Wallet Address")][0].set_value(address).run()
        [t for t in at.text_area if t.label.startswith("Designated Guardian DIDs")][0].set_value(guardians).run()
        [b for b in at.button if b.label == "Initial Consent"][0].click().run()
        return at

    before = set(consent_db.CONSENTS)
    words = ("With a chain configured the guardians and the clinician sign with their wallets: each must be the "
             "did:key identifier of a wallet ({}).")
    at = create("did:hospital:001", "did:parent:A,did:parent:B", layan)
    assert [e.value for e in at.error] == [words.format("did:hospital:001, did:parent:A, did:parent:B")]
    at = create(doctor, f"{father},did:parent:B", layan)
    assert [e.value for e in at.error] == [words.format("did:parent:B")]
    at = create(doctor, f"{father},{mother}")
    assert [e.value for e in at.error] == ["With a chain configured the patient signs with her wallet: enter the "
                                           "patient's wallet address."]
    assert set(consent_db.CONSENTS) == before                                     # nothing was created
    at = create(doctor, f"{father},{mother}", layan.lower())
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (made,) = set(consent_db.CONSENTS) - before
    c = consent_db.get(made)
    assert (c.patient_did, c.requester_did, c.guardian_dids) == (LAYAN, doctor, [father, mother])
    assert c.patient_address == layan                                             # in its checksum form


def test_sidebar_shows_the_did_key_of_the_wallet_that_signs_the_identifier_statement(app_test):
    """Decision D3: a party learns the did:key of its wallet from one signature over a statement that approves
    nothing, and gives it to the issuer of its credential."""
    from services import identity_service as ids
    held = wallet("a clinician who signs once")
    typed = ids.identifier_typed_data()
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    assert json.dumps(typed, indent=2) in [c.value for c in at.sidebar.code]       # the statement the wallet signs
    (field,) = [t for t in at.sidebar.text_input if t.label == "Signature of the identifier statement (0x...)"]
    assert not any(b.label.startswith("Sign the") and "demonstration key" in b.label for b in at.sidebar.button)
    field.set_value(signed(held, typed)).run()
    assert did_key(held) in [c.value for c in at.sidebar.code]
    assert any(f"wallet identifier {did_key(held)}" in c.value for c in at.sidebar.caption)


def test_demonstration_key_is_offered_only_to_a_signer_whose_bound_key_it_is(app_test, monkeypatch):
    """Without a chain the button of the demonstration key is offered only where its signature can verify: the signer
    is not a did:key, and no other wallet address is registered for it. A patient whose wallet address is typed on the
    Patient form, or a guardian listed in guardian_addresses, signs in that wallet."""
    from services import identity_service as ids

    def offered(at):
        return [b.label for b in at.button if b.label == DEMO] == [DEMO]

    assert offered(_step(app_test, "did:parent:A"))
    assert not offered(_step(app_test, "did:parent:A", address=wallet("Mr Faisal").address))
    assert offered(_step(app_test, "did:parent:A", address=ids.guardian_address("did:parent:A")))
    assert not offered(_step(app_test, did_key(wallet("Mr Faisal"))))
    # the button signs with the key bound to the signer, and its signature verifies
    at = _step(app_test, "did:patient:x")
    [b for b in at.button if b.label == DEMO][0].click().run()
    typed = ids.approval_typed_data("did:patient:x", "consent-of-the-page", 12345)
    assert ids.recover_signer(typed, at.session_state["wallet_sig:page"]) == ids.guardian_address("did:patient:x")
    # with a chain configured it is offered to no one
    monkeypatch.setattr(ids, "chain_configured", lambda: True)
    assert not offered(_step(app_test, "did:parent:A"))


def test_the_words_of_the_wallet_are_shown_as_plain_text(app_test):
    """The error of the wallet comes from the browser: it is shown as it is, and no link or emphasis is made of it."""
    at = _step(app_test, "did:parent:A", error="[open this](https://example.org) *now*")
    assert [w.value for w in at.warning] == [r"The wallet gave no signature: \[open this\]\(https\:\/\/example\.org\) "
                                             r"\*now\*."]
    at = _step(app_test, "did:parent:A", error="no wallet was found in this browser")
    assert [w.value for w in at.warning] == ["The wallet gave no signature: no wallet was found in this browser."]
