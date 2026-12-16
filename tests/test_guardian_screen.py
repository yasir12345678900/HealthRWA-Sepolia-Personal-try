"""App-level checks with Streamlit's test runner (no browser): the guardian screen, from approval to the threshold."""
import os
from datetime import datetime, timedelta
import pytest
from request_signing import sign_steps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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


@pytest.fixture(autouse=True)
def wards(guardian_of):
    """The demonstration guardians are also the guardians of the test patient (Algorithm 5.1, line 18)."""
    guardian_of("did:patient:x")


@pytest.fixture()
def anchor_calls(monkeypatch):
    from blockchain import onchain_ui
    calls = []
    monkeypatch.setattr(onchain_ui, "render_onchain_anchor_async", lambda c, a, d: calls.append(c.consent_id))   # no chain is contacted
    return calls


def _consent(guardians, threshold=2, patient="did:patient:x"):
    from database import consent_db
    from services.consent_service import create_consent
    c = create_consent(patient, "did:hospital:001", guardians, ["Observation"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat(),
                       threshold=threshold)
    consent_db.save(c)
    return c


def _guardian_screen(AppTest, cid):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Guardian").run()
    [t for t in at.text_input if t.label == "Enter Target Consent ID"][0].set_value(cid).run()
    return at


def _approve(at, did):
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value(did).run()
    sign_steps(at)                                                    # the guardian signs in the wallet first (D3)
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    return at


def _rows(cid, action):
    from database import audit_db
    return [e for e in audit_db.get() if e["consent_id"] == cid and e["action"] == action]


def _state_lines(at):
    """The line that names the consent with its state. The page holds it once."""
    return [i.value for i in at.info if i.value.startswith("Found consent for Patient")]


def _stored(cid):
    from database import db
    return [r for r in db.all_rows("consents") if r["consent_id"] == cid][0]                 # the row in SQLite, not the object in memory


def test_guardian_without_valid_credential_is_refused_and_recorded(app_test, anchor_calls):
    c = _consent(["did:parent:A", "did:parent:Z"])                    # did:parent:Z holds no credential
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:Z")
    assert any("Guardian credential is not valid" in e.value for e in at.error)
    rows = _rows(c.consent_id, "SIGN_CONSENT")
    assert len(rows) == 1 and rows[0]["result"] == "REJECTED" and rows[0]["actor_did"] == "did:parent:Z"
    assert rows[0]["metadata"]["credential_checks"]["VC_found"] is False
    stored = _stored(c.consent_id)
    assert stored["signatures"] == [] and "did:parent:Z" not in (stored["signature_data"] or {})
    assert not _rows(c.consent_id, "MINT_SBT") and not stored["token_id"] and not anchor_calls


def test_guardian_of_another_child_is_refused_on_layans_consent_and_recorded(app_test, anchor_calls):
    """Chapter 5, Algorithm 5.1, line 18 against I of C: the uncle holds a valid guardian credential, for another child.
    He names himself as Layan's only guardian with N = 1, and his approval is refused with its reason."""
    from services import identity_service as ids
    from tools.issue_demo_credentials import LAYAN, SCENARIOS
    uncle = "did:parent:C"
    assert ids.verify_identity(uncle, role="guardian").valid                                      # a valid guardian credential
    assert ids.verify_identity(uncle, role="guardian", patient=SCENARIOS).valid                   # for the child it names
    c = _consent([uncle], threshold=1, patient=LAYAN)
    at = _approve(_guardian_screen(app_test, c.consent_id), uncle)
    assert [e.value for e in at.error] == ["Guardian credential is not valid (Ward_match: the guardian credential does not "
                                           "name the patient of this consent) - approval rejected."]
    (row,) = _rows(c.consent_id, "SIGN_CONSENT")
    assert (row["result"], row["actor_did"], row["patient_did"]) == ("REJECTED", uncle, LAYAN)
    assert row["metadata"]["reason"] == "AUTHORITY_MISMATCH"
    checks = row["metadata"]["credential_checks"]
    assert checks["Role_match"] is True and checks["Ward_match"] is False and checks["Sig_VC"] is True
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")                # no evidence of a valid verification
    stored = _stored(c.consent_id)
    assert stored["signatures"] == [] and not stored["signature_data"]
    assert not _rows(c.consent_id, "MINT_SBT") and not stored["token_id"] and not anchor_calls
    # her parents' credentials name her: the approval of one of them on a consent of hers is accepted
    c = _consent(["did:parent:A", uncle], threshold=1, patient=LAYAN)
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert not at.error and any("Multi-sig: 1/1" in s.value for s in at.success)
    assert _rows(c.consent_id, "IDENTITY_VERIFICATION")[-1]["metadata"]["checks"]["Ward_match"] is True


def test_two_approvals_reach_the_threshold_and_start_anchoring_once(app_test, anchor_calls):
    c = _consent(["did:parent:A", "did:parent:B"])
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)
    last = _rows(c.consent_id, "SIGN_CONSENT")[-1]
    assert last["result"] == "SUCCESS" and last["actor_did"] == "did:parent:A"
    assert last["metadata"]["threshold"] == 2 and last["metadata"]["signature_count"] == 1
    assert last["metadata"]["time_source"] == "system-clock-fallback"     # demo mode: the server clock, and the row says so
    assert _stored(c.consent_id)["signatures"] == ["did:parent:A"]
    # the page of an approval below the threshold names the state that the approval left
    assert _state_lines(at) == ["Found consent for Patient: `did:patient:x` (state: PENDING_SIGNATURE)"]
    assert not _rows(c.consent_id, "MINT_SBT") and not _stored(c.consent_id)["token_id"]
    assert anchor_calls == []                                         # below the threshold nothing is anchored
    at = _approve(at, "did:parent:B")
    assert not at.error and any("Multi-sig: 2/2" in s.value for s in at.success)
    assert _rows(c.consent_id, "SIGN_CONSENT")[-1]["metadata"]["signature_count"] == 2
    assert len(_rows(c.consent_id, "MINT_SBT")) == 1
    stored = _stored(c.consent_id)
    assert stored["signatures"] == ["did:parent:A", "did:parent:B"] and stored["token_id"] == f"SBT-LOCAL-{c.consent_id[:8]}"
    assert anchor_calls == [c.consent_id]
    # the page of the approval that reaches the threshold shows the token and the state of the record at that moment.
    # This is demo mode, which keeps the rule of the build: the local identifier issues the consent. In on-chain mode
    # the consent stays PENDING_TOKEN until the receipt of the mint is confirmed (tests/test_issuance_wiring.py).
    assert any("[SBT MINTED - LOCAL LEDGER]" in m.value for m in at.markdown)
    assert _state_lines(at) == ["Found consent for Patient: `did:patient:x` (state: ACTIVE)"]


def test_repeated_approval_by_the_same_guardian_adds_nothing(app_test, anchor_calls):
    c = _consent(["did:parent:A", "did:parent:B"])
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    at = _approve(at, "did:parent:A")
    assert any("already signed" in w.value for w in at.warning)
    stored = _stored(c.consent_id)
    assert stored["signatures"] == ["did:parent:A"] and not stored["token_id"]
    ok = [e for e in _rows(c.consent_id, "SIGN_CONSENT") if e["actor_did"] == "did:parent:A" and e["result"] == "SUCCESS"]
    assert len(ok) == 1
    assert not _rows(c.consent_id, "MINT_SBT") and anchor_calls == []


def test_only_the_named_guardians_can_be_chosen(app_test):
    c = _consent(["did:parent:A", "did:parent:B"])
    at = _guardian_screen(app_test, c.consent_id)
    sel = [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0]
    assert list(sel.options) == c.guardian_dids and "did:parent:C" not in sel.options   # the selector offers no other DID


def test_guardian_signs_the_approval_in_the_wallet_of_its_did_key(app_test, anchor_calls, tmp_path, monkeypatch):
    """Decisions D3 and D4 on the Guardian screen: the typed data of the approval is shown with the wallet control and a
    field for the signature. An approval without a signature, or signed in another wallet, is refused, and the one
    signed in the wallet of the did:key guardian is accepted and recorded with its signer. The demonstration key is
    offered only without a chain, labelled as such, and never to a did:key guardian."""
    import json
    from eth_account import Account
    from eth_account.messages import encode_typed_data
    from eth_keys import keys
    from web3 import Web3
    from services import did_resolver, identity_service as ids
    held, other = (Account.from_key(Web3.keccak(text=f"test wallet: {n}")) for n in ("guardian", "someone else"))
    guardian = did_resolver.did_key(keys.PrivateKey(held.key).public_key.to_compressed_bytes())
    with open(ids.CREDENTIALS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(dict(data, credentials=data["credentials"] + [
        ids.issue_credential(guardian, "guardian", guardian_of=["did:patient:x"])])), encoding="utf-8")
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", str(path))
    c = _consent([guardian, "did:parent:B"])
    at = _guardian_screen(app_test, c.consent_id)
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value(guardian).run()
    typed = ids.approval_typed_data(guardian, c.consent_id, c.commitment)
    assert json.dumps(typed, indent=2) in [x.value for x in at.code]                  # the typed data the wallet signs
    assert not any("demonstration key" in b.label for b in at.button)                 # a did:key has no derived key

    def field():
        return [t for t in at.text_input if t.label == "Signature of the approval (0x...)"][0]

    def sign(account):
        return "0x" + bytes(account.sign_message(encode_typed_data(full_message=typed)).signature).hex()

    # Algorithm 5.1, line 21: the identity of the guardian is recorded as verified only once the wallet signature,
    # the proof that the guardian controls the identifier, has verified. A click without it, or with the signature of
    # another wallet, leaves no IDENTITY_VERIFICATION row.
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    assert any(e.value.startswith("The approval is not signed") for e in at.error)
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")
    field().set_value(sign(other))
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    assert any(e.value == "EIP-712 signature verification failed - approval rejected." for e in at.error)
    assert not [r for r in _rows(c.consent_id, "SIGN_CONSENT") if r["result"] == "SUCCESS"]
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION")
    field().set_value(sign(held))
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)
    row = _rows(c.consent_id, "SIGN_CONSENT")[-1]
    assert row["result"] == "SUCCESS" and row["metadata"]["guardian_address"] == held.address
    (verified,) = _rows(c.consent_id, "IDENTITY_VERIFICATION")
    assert (verified["actor_did"], verified["result"]) == (guardian, "VALID")
    assert verified["metadata"]["key_address"] == held.address
    # the other guardian has a demonstration identifier: without a chain the labelled demonstration key signs for it
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value("did:parent:B").run()
    (demo,) = [b for b in at.button if b.label.startswith("Sign the approval with the demonstration key")]
    assert demo.label == "Sign the approval with the demonstration key (demonstration only: no chain is configured)"
    demo.click().run()
    [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
    assert not at.error and any("Multi-sig: 2/2" in s.value for s in at.success)


def test_guardian_approval_whose_evidence_cannot_be_recorded_is_refused(app_test, anchor_calls, monkeypatch):
    """Algorithm 5.1, line 21, after the signature: the approval is signed and verified, and the evidence of the
    verification cannot be written. The approval is refused with its reason, and nothing of it is kept."""
    from services import identity_service as ids

    def unwritable(evidence, **kw):
        raise OSError("the ledger cannot be written")
    monkeypatch.setattr(ids, "record_identity_evidence", unwritable)
    c = _consent(["did:parent:A", "did:parent:B"])
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")
    assert [e.value for e in at.error] == ["Guardian credential is not valid (the verification could not be recorded) "
                                           "- approval rejected."]
    (row,) = _rows(c.consent_id, "SIGN_CONSENT")
    assert row["result"] == "REJECTED" and row["metadata"]["reason"] == "EVIDENCE_NOT_RECORDED"
    assert not _rows(c.consent_id, "IDENTITY_VERIFICATION") and _stored(c.consent_id)["signatures"] == []


def test_late_approval_is_refused_and_recorded_and_issues_nothing(app_test, anchor_calls, monkeypatch):
    """Decision D12 (Chapter 6, point 9): an approval made after the end te of the window is refused, and the refusal is
    recorded with its reason. As with consent cf9b259f, one guardian of two approves inside the window. The other
    guardian approves after te: the approval that would have reached the threshold adds no signature and issues nothing
    (no token, no copy and no mint), and the consent is EXPIRED."""
    from database import consent_db
    from services import data_vault, request_service, time_source
    from services.consent_service import create_consent
    from services.state_service import lifecycle_state
    now = datetime.now()
    c = create_consent("did:patient:x", "did:hospital:001", ["did:parent:A", "did:parent:B"], ["Observation"], "Treatment",
                       (now - timedelta(days=1)).isoformat(), (now + timedelta(hours=1)).isoformat(), threshold=2)
    consent_db.save(c)
    at = _approve(_guardian_screen(app_test, c.consent_id), "did:parent:A")          # inside the window: accepted
    assert not at.error and any("Multi-sig: 1/2" in s.value for s in at.success)
    late = datetime.fromisoformat(c.expiry_date) + timedelta(minutes=5)
    monkeypatch.setattr(request_service, "decision_time",                             # the time of the page is after te
                        lambda: (time_source.read_time(None, system_clock=lambda: late), None))
    at = _approve(at, "did:parent:B")
    assert [e.value for e in at.error] == [f"The validity window of this consent ended at {c.expiry_date}: an approval "
                                           "after the end of the window is refused and nothing is issued. The refusal is "
                                           "recorded in the audit ledger."]
    assert _state_lines(at) == ["Found consent for Patient: `did:patient:x` (state: EXPIRED)"]
    rows = _rows(c.consent_id, "SIGN_CONSENT")
    assert [(r["actor_did"], r["result"]) for r in rows] == [("did:parent:A", "SUCCESS"), ("did:parent:B", "REJECTED")]
    m = rows[-1]["metadata"]
    assert (m["reason"], m["state"], m["window_end"]) == ("APPROVAL-AFTER-WINDOW", "EXPIRED", c.expiry_date)
    assert (m["decision_time"], m["time_source"]) == (late.isoformat(), "system-clock-fallback")
    assert [r["actor_did"] for r in _rows(c.consent_id, "IDENTITY_VERIFICATION")] == ["did:parent:A"]
    stored = _stored(c.consent_id)
    assert stored["signatures"] == ["did:parent:A"] and "did:parent:B" not in (stored["signature_data"] or {})
    assert not stored["token_id"] and not _rows(c.consent_id, "MINT_SBT") and not _rows(c.consent_id, "THRESHOLD_CHECK")
    assert not data_vault.default_vault().has_copy(c.consent_id) and anchor_calls == []
    assert lifecycle_state(consent_db.get(c.consent_id), late) == "EXPIRED"
