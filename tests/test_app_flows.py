"""App-level checks with Streamlit's test runner (no browser): the patient form and the clinician screen."""
import os, shutil, tempfile
import pytest
from request_signing import sign_on_screen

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


def _patient(AppTest, doctor, guardians):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.multiselect[0].set_value(["Observation"]).run()
    [t for t in at.text_input if t.label == "Authorised Clinician DID"][0].set_value(doctor).run()
    [t for t in at.text_area if t.label.startswith("Designated Guardian DIDs")][0].set_value(guardians).run()
    [b for b in at.button if b.label == "Initial Consent"][0].click().run()
    return at


def test_patient_form_checks_the_doctor_and_the_guardians(app_test):
    at = _patient(app_test, "did:hospital:001did:hospital:002", "did:parent:A,did:parent:B")
    assert any("valid clinician credential" in e.value for e in at.error)
    at = _patient(app_test, "did:hospital:001", "did:parent:A,did:parent:Z")
    assert any("valid guardian credential" in e.value for e in at.error)
    at = _patient(app_test, "did:hospital:001", "did:parent:A,did:parent:A")
    assert any("only once" in e.value for e in at.error)
    at = _patient(app_test, "did:hospital:001", "did:parent:A,did:parent:B")
    assert not at.error and any("created and logged" in s.value for s in at.success)


def test_patient_form_refuses_a_guardian_of_another_child_for_layan(app_test):
    """Algorithm 5.1, line 18 against I of C, where G is entered: the uncle's valid guardian credential names another
    child, so he cannot name himself as Layan's only guardian with N = 1, nor be named beside her father."""
    from database import consent_db
    from tools.issue_demo_credentials import LAYAN
    def create(guardians):
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(LAYAN).run()
        at.multiselect[0].set_value(["Observation"]).run()
        [t for t in at.text_area if t.label.startswith("Designated Guardian DIDs")][0].set_value(guardians).run()
        [b for b in at.button if b.label == "Initial Consent"][0].click().run()
        return at

    before = set(consent_db.CONSENTS)
    for guardians in ("did:parent:C", "did:parent:A,did:parent:C"):
        at = create(guardians)
        assert [e.value for e in at.error] == [
            "Each guardian must be a valid DID that holds a valid guardian credential for this patient "
            "(did:parent:C: Ward_match: the guardian credential does not name the patient of this consent)."]
    assert set(consent_db.CONSENTS) == before                         # nothing was created
    at = create("did:parent:A,did:parent:B")                          # her parents' credentials name her
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (cid,) = set(consent_db.CONSENTS) - before
    assert consent_db.get(cid).patient_did == LAYAN


def test_patient_form_takes_the_date_of_birth_from_the_guardians_credentials(app_test, guardian_of):
    """Chapter 6 point 11(b) (decision D7) where the consent is made: the form has no date of birth to type. The date
    comes from the credentials of the guardians of G, which carry it beside the ward, and it is required whenever G is
    not the patient alone. A minor whose guardians' credentials give no date, or give different dates, gets no consent."""
    import database.repository as repository
    from database import audit_db, consent_db
    from tools.issue_demo_credentials import BIRTH_DATES, LAYAN, TRANSITION

    def create(patient, guardians="did:parent:A,did:parent:B"):
        at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
        assert not [t for t in at.text_input if "Date of Birth" in t.label]          # nothing to type
        [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(patient).run()
        at.multiselect[0].set_value(["Observation"]).run()
        [t for t in at.text_area if t.label.startswith("Designated Guardian DIDs")][0].set_value(guardians).run()
        [b for b in at.button if b.label == "Initial Consent"][0].click().run()
        return at

    missing = ("Consent specification rejected: no guardian credential gives the date of birth of this patient. A consent "
               "whose guardian set is not the patient alone needs it, from the guardian credential, for the transition "
               "at majority")
    before, rows = set(consent_db.CONSENTS), len(audit_db.get())
    # the patient of the transition scenario: her parents' demonstration credentials name her and give no date
    at = create(TRANSITION)
    assert [e.value for e in at.error] == [missing] and not any("created and logged" in s.value for s in at.success)
    # another child: the credentials of both parents name her, without a date, and then with two different dates
    child = repository.SyntheaRepository(os.path.join(ROOT, "data", "synthea")).get_patient_dids()["DID"].tolist()[5]
    guardian_of(child)
    assert [e.value for e in create(child).error] == [missing]
    guardian_of(child, guardians=("did:parent:A",), born="2012-01-01")
    guardian_of(child, guardians=("did:parent:B",), born="2012-01-02")
    assert [e.value for e in create(child).error] == [
        "Consent specification rejected: the guardians' credentials give different dates of birth for this patient "
        "(did:parent:A: 2012-01-01, did:parent:B: 2012-01-02)"]
    assert set(consent_db.CONSENTS) == before and len(audit_db.get()) == rows          # nothing created, nothing recorded
    # Layan: the date her parents' credentials carry is the date the consent keeps, and her transition falls due on it
    at = create(LAYAN)
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (cid,) = set(consent_db.CONSENTS) - before
    c = consent_db.get(cid)
    assert c.patient_birth_date == BIRTH_DATES[LAYAN] == "2010-03-14"
    from datetime import datetime                                     # demo mode: the server clock says she is a minor
    assert [t["due"] for t in c.transitions] == (["2028-03-14T00:00:00"] if datetime.now() < datetime(2028, 3, 14) else [])


def test_doctor_screen_refuses_another_doctor_and_records_it(app_test, treating_clinician_of):
    from database import consent_db, audit_db
    from services.consent_service import create_consent
    from services.identity_service import sign_consent
    from datetime import datetime, timedelta
    treating_clinician_of("did:patient:x")                            # Treatment needs the treating-clinician claim (D8)
    c = create_consent("did:patient:x", "did:hospital:001", ["did:parent:A", "did:parent:B"], ["Observation"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat())
    for g in c.guardian_dids:
        s, a = sign_consent(g, c.consent_id); c.signatures.append(g); c.signature_data[g] = {"signer": a, "signature": s}
    c.token_id = "SBT-LOCAL-test"; consent_db.save(c)
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value("Clinician").run()
    [t for t in at.text_input if t.label == "Enter Authorised Consent ID"][0].set_value(c.consent_id).run()
    [t for t in at.text_input if t.label == "Your Clinician DID (requester)"][0].set_value("did:hospital:002").run()
    assert any("(VI) failed" in e.value for e in at.error)
    assert not any(s.value == "Authorised Data Scope" for s in at.subheader)      # nothing about the consent is shown
    [b for b in at.button if b.label == "Request Data Access"][0].click().run()
    rows = [e for e in audit_db.get() if e["consent_id"] == c.consent_id and e["action"] == "DATA_ACCESS"]
    assert rows and rows[-1]["result"] == "DENIED" and rows[-1]["actor_did"] == "did:hospital:002"
    assert rows[-1]["metadata"]["decision_matrix"]["VI"] is False
    [t for t in at.text_input if t.label == "Your Clinician DID (requester)"][0].set_value("did:hospital:001").run()
    assert not any("(VI) failed" in e.value for e in at.error)
    assert any(s.value == "Authorised Data Scope" for s in at.subheader)
    sign_on_screen(at)                                                # the request is signed with her key (D5)
    [b for b in at.button if b.label.startswith("Request Data Access")][0].click().run()     # no module selected
    rows = [e for e in audit_db.get() if e["consent_id"] == c.consent_id and e["action"] == "DATA_ACCESS"]
    assert rows[-1]["result"] == "DENIED" and rows[-1]["metadata"]["deny_code"] == "OUT-OF-SCOPE"     # the empty scope
    assert rows[-1]["scope"] == [] and rows[-1]["metadata"]["failed_checks"] == ["VP"]


def test_patient_form_keeps_the_start_time_that_was_typed(app_test):
    import time
    from datetime import datetime, timedelta
    from database import consent_db
    from services.state_service import lifecycle_state
    start = (datetime.now() + timedelta(days=2)).replace(microsecond=0)
    before = set(consent_db.CONSENTS)
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.multiselect[0].set_value(["Observation"]).run()
    [t for t in at.text_input if t.label.startswith("Start Time")][0].set_value(start.strftime("%Y-%m-%d %H:%M:%S")).run()
    time.sleep(1.1)                                                   # the click comes in a later second than the typing
    [b for b in at.button if b.label == "Initial Consent"][0].click().run()
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (cid,) = set(consent_db.CONSENTS) - before
    c = consent_db.get(cid)
    assert c.start_date == start.isoformat()                          # the start that was typed, not the time of the click
    from services import identity_service as ids
    for g in c.guardian_dids:                                         # approved over the commitment, as the guardian screen records it
        sig, addr = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g); c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": sig}
    c.token_id = "SBT-LOCAL-x"
    assert lifecycle_state(c) == "NOT_STARTED" and lifecycle_state(c, start + timedelta(minutes=1)) == "ACTIVE"


def test_patient_form_opens_with_an_expiry_a_year_after_its_start(app_test):
    """The default expiry was the fixed date 2026-12-31. A form that opened after it could not be used as it stood."""
    from datetime import datetime, timedelta
    from database import consent_db
    before = set(consent_db.CONSENTS)
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    shown = {name: datetime.strptime([t.value for t in at.text_input if t.label.startswith(name)][0], "%Y-%m-%d %H:%M:%S")
             for name in ("Start Time", "Expiry Time")}
    assert shown["Expiry Time"] - shown["Start Time"] == timedelta(days=365)
    at.multiselect[0].set_value(["Observation"]).run()                # nothing is typed in the two fields
    [b for b in at.button if b.label == "Initial Consent"][0].click().run()
    assert not at.error and any("created and logged" in s.value for s in at.success)
    (cid,) = set(consent_db.CONSENTS) - before
    c = consent_db.get(cid)
    assert (c.start_date, c.expiry_date) == (shown["Start Time"].isoformat(), shown["Expiry Time"].isoformat())
