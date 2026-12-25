"""Two clicks on a button of the application. Streamlit starts the script again for the second click, and the run of the
first click ends at its next use of the page or of the session: what it had not yet kept or drawn by then is lost.

The first tests make that end on purpose with Streamlit's test runner (no browser): the step of the first click is
followed by the request to stop that a second click gives to the run, and the button is then clicked again. The last
test serves the application with the settings of the repository, slows the submission of a request as a chain does, and
clicks twice in a browser. Every store is in memory or in a temporary folder. The take-over runs on the in-memory chain
of tests/test_revocation_wiring.py, and no public chain is contacted."""
import glob, json, os, re, socket, sqlite3, subprocess, sys, time, tomllib, urllib.request
from datetime import datetime, timedelta
import pytest
from request_signing import sign_on_screen, sign_steps

from test_revocation_wiring import (base, chain, onchain, patients,                        # fixtures
                                    _anchored, _click as _sign_and_click, _consent as _consent_of, _patient_screen, _stored)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMPTY = ("PRIVATE_KEY", "RPC_URL", "SEPOLIA_RPC_URL", "CONTRACT_ADDRESS", "CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS",
         "POSEIDON_ADDRESS", "GROTH16_VERIFIER_ADDRESS", "CONTRACT_V4_DEPLOY_BLOCK", "FINAL_RUN_REFUSALS_KEY")
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # this machine is asked directly
PATIENT = "did:patient:5f01f823-c8e8-9e40-c911-54b7b1ad843a"          # the scenario patient of the demonstration credentials
CLINICIAN, G = "did:hospital:001", ["did:parent:A", "did:parent:B"]
GRANTED = "Cryptographic Verification Successful — Access Granted."
ONCE = "This request was submitted once and answered: "


@pytest.fixture()
def app_test(monkeypatch):
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    monkeypatch.chdir(ROOT)
    return AppTest


def _second_click():
    """What a second click does to the run that is going on: the run ends at its next use of the page or the session."""
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    get_script_run_ctx().script_requests.request_stop()


def _consent(approvals=(), token=False):
    from database import consent_db
    from services import commitment_service, identity_service as ids
    from services.consent_service import create_consent
    c = create_consent(PATIENT, CLINICIAN, list(G), ["Observation"], "Treatment",
                       (datetime.now() - timedelta(days=1)).isoformat(), (datetime.now() + timedelta(days=30)).isoformat(),
                       threshold=len(G), context="AU")
    commitment_service.commit_consent(c)
    for g in approvals:
        signature, address = ids.sign_consent_v2(g, c.consent_id, c.commitment)
        c.signatures.append(g)
        c.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
    if token:
        c.token_id = f"SBT-LOCAL-{c.consent_id[:8]}"
    consent_db.save(c)
    return c


def _screen(AppTest, role, field, cid):
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    at.sidebar.selectbox[0].set_value(role).run()
    [t for t in at.text_input if t.label == field][0].set_value(cid).run()
    return at


def _click(at, label):
    [b for b in at.button if b.label.startswith(label)][0].click().run()
    assert not at.exception
    return at


def _rows(cid, action=None):
    from database import audit_db
    return [e for e in audit_db.get() if e["consent_id"] == cid and (action is None or e["action"] == action)]


def _declared_request(AppTest, cid):
    at = _screen(AppTest, "Clinician", "Enter Authorised Consent ID", cid)
    [t for t in at.text_input if t.label == "Your Clinician DID (requester)"][0].set_value(CLINICIAN).run()
    [m for m in at.multiselect if m.label == "Select Request Scope"][0].set_value(["Observation"]).run()
    return at


@pytest.fixture()
def submitted(monkeypatch):
    """Every request that the screen submits. A second click comes while it is being submitted."""
    from services import request_service
    submit, calls = request_service.submit_request, []

    def interrupted(*args, **kwargs):
        calls.append(kwargs["prepared"])
        answer = submit(*args, **kwargs)
        _second_click()
        return answer
    monkeypatch.setattr(request_service, "submit_request", interrupted)
    return calls


def test_second_click_shows_the_answer_of_the_first_and_submits_nothing(app_test, submitted):
    c = _consent(approvals=G, token=True)
    at = sign_on_screen(_declared_request(app_test, c.consent_id))
    at = _click(at, "Request Data Access")                             # the run of the first click ends without its answer
    assert not any(s.value == GRANTED for s in at.success)
    at = _click(at, "Request Data Access")                             # the run of the second click
    assert any(s.value == GRANTED for s in at.success) and not at.error and at.expander
    assert len(submitted) == 1 and submitted[0] is not None
    assert [e["result"] for e in _rows(c.consent_id, "DATA_ACCESS")] == ["GRANTED"]
    # a click after the answer was shown repeats its words without the records, and still submits nothing
    at = _click(at, "Request Data Access")
    (line,) = [i.value for i in at.info if i.value.startswith(ONCE)]
    assert line.startswith(ONCE + "Access Granted") and not at.error and not any(s.value == GRANTED for s in at.success)
    assert len(submitted) == 1 and len(_rows(c.consent_id, "DATA_ACCESS")) == 1
    assert "answer" not in at.session_state["submitted_request"]      # the records are not kept in the session


def test_answer_that_was_not_drawn_leaves_the_session_with_the_next_run(app_test, submitted):
    c = _consent(approvals=G, token=True)
    at = _click(sign_on_screen(_declared_request(app_test, c.consent_id)), "Request Data Access")
    assert at.session_state["submitted_request"]["answer"]["outcome"] == "GRANTED"
    at.run()                                                           # another step on the page, and no click on the button
    assert "answer" not in at.session_state["submitted_request"]
    at = _click(at, "Request Data Access")                             # no record is shown without a request of its own
    assert any(i.value.startswith(ONCE + "Access Granted") for i in at.info) and not any(s.value == GRANTED for s in at.success)
    assert len(submitted) == len(_rows(c.consent_id, "DATA_ACCESS")) == 1


@pytest.mark.parametrize("leaves", ["role", "consent"])
def test_answer_that_was_not_drawn_leaves_the_session_when_the_person_leaves_the_request(app_test, submitted, leaves):
    c = _consent(approvals=G, token=True)
    at = _click(sign_on_screen(_declared_request(app_test, c.consent_id)), "Request Data Access")
    assert at.session_state["submitted_request"]["answer"]["data"]
    if leaves == "role":
        at.sidebar.selectbox[0].set_value("Auditor").run()
    else:
        [t for t in at.text_input if t.label == "Enter Authorised Consent ID"][0].set_value("").run()
    assert "answer" not in at.session_state["submitted_request"]


def test_submission_that_stops_with_an_error_is_not_made_again_and_a_new_signed_request_is_submitted(app_test, monkeypatch):
    from services import request_service
    submit, calls = request_service.submit_request, []

    def failing(*args, **kwargs):
        calls.append(kwargs["prepared"])
        if len(calls) == 1:
            raise RuntimeError("the store does not answer")
        return submit(*args, **kwargs)
    monkeypatch.setattr(request_service, "submit_request", failing)
    c = _consent(approvals=G, token=True)
    at = sign_on_screen(_declared_request(app_test, c.consent_id))
    [b for b in at.button if b.label.startswith("Request Data Access")][0].click().run()
    assert at.exception and len(calls) == 1                            # the error of the first click is shown
    before = _rows(c.consent_id)
    at = _click(at, "Request Data Access")
    assert [i.value for i in at.info if i.value.startswith("This request")] == [
        "This request was submitted once and no answer was recorded. This click submitted nothing. To make another request, "
        "prepare it and sign it again."]
    assert not at.error and not any(s.value == GRANTED for s in at.success)
    assert len(calls) == 1 and _rows(c.consent_id) == before and not _rows(c.consent_id, "DATA_ACCESS")
    at = _click(sign_on_screen(at), "Request Data Access")             # prepared and signed again: a request of its own
    assert any(s.value == GRANTED for s in at.success) and len(calls) == 2
    assert [e["result"] for e in _rows(c.consent_id, "DATA_ACCESS")] == ["GRANTED"]


def test_refused_request_keeps_its_refusal_and_a_new_signed_request_is_submitted(app_test):
    c = _consent()                                                     # no approval yet: the request is refused
    at = _click(sign_on_screen(_declared_request(app_test, c.consent_id)), "Request Data Access")
    assert any("Deny code: APPROVAL-PENDING" in e.value for e in at.error)
    at = _click(at, "Request Data Access")
    assert any(i.value.startswith(ONCE + "Access Denied (deny code APPROVAL-PENDING)") for i in at.info)
    assert len(_rows(c.consent_id, "DATA_ACCESS")) == 1
    at = _click(sign_on_screen(at), "Request Data Access")             # prepared and signed again: a request of its own
    assert len(_rows(c.consent_id, "DATA_ACCESS")) == 2


def test_unsigned_request_is_refused_and_recorded_at_every_click(app_test):
    c = _consent(approvals=G, token=True)
    at = _declared_request(app_test, c.consent_id)
    for clicks in (1, 2):
        at = _click(at, "Request Data Access")
        assert any("Deny code: IDENTITY-INVALID" in e.value for e in at.error)
        assert [e["result"] for e in _rows(c.consent_id, "DATA_ACCESS")] == ["DENIED"] * clicks


@pytest.mark.parametrize("at_row", ["IDENTITY_VERIFICATION", "SIGN_CONSENT", "MINT_SBT"])
def test_approval_that_reaches_the_threshold_is_recorded_and_its_mint_submitted_when_a_second_click_comes(app_test, monkeypatch,
                                                                                                        at_row):
    from blockchain import onchain_ui
    from database import audit_db, consent_db
    mints, log, came = [], audit_db.log, []
    monkeypatch.setattr(onchain_ui, "render_onchain_anchor_async", lambda c, a, d: mints.append(c.consent_id))   # no chain is contacted
    c = _consent(approvals=G[:1])
    at = _screen(app_test, "Guardian", "Enter Target Consent ID", c.consent_id)
    [s for s in at.selectbox if s.label == "Select Your Guardian DID Identity"][0].set_value(G[1]).run()
    sign_steps(at)

    def interrupted(*args, **kwargs):
        entry = log(*args, **kwargs)
        if kwargs.get("action") == at_row and not came:
            came.append(at_row)
            _second_click()
        return entry
    monkeypatch.setattr(audit_db, "log", interrupted)
    at = _click(at, "Sign Consent via VC")
    assert came and not any("Multi-sig" in s.value for s in at.success)     # the run ended before it drew its answer
    at = _click(at, "Sign Consent via VC")
    assert any(w.value.startswith("This guardian has already signed this consent") for w in [*at.warning, *at.info, *at.error])
    stored = consent_db.get(c.consent_id)
    assert stored.signatures == G and stored.token_id and mints == [c.consent_id]
    assert [e["action"] for e in _rows(c.consent_id)] == ["IDENTITY_VERIFICATION", "SIGN_CONSENT", "MINT_SBT"]


def test_take_over_stores_the_version_of_the_approval_of_the_patient_when_a_second_click_comes(app_test, onchain, patients,
                                                                                                monkeypatch):
    from database import consent_db
    from services import capacity_service
    patient, transition = patients[22], capacity_service.execute_transition
    c = _consent_of(patient, majority_in=-1)
    _anchored(c)
    count = onchain.token.consent_count()

    def interrupted(*args, **kwargs):
        outcome = transition(*args, **kwargs)
        _second_click()
        return outcome
    monkeypatch.setattr(capacity_service, "execute_transition", interrupted)
    at = _sign_and_click(_patient_screen(app_test, patient), key=f"tr_{c.consent_id}")
    assert not any(s.value.startswith("Consent re-issued") for s in at.success)     # the run ended where the spinner closed
    at = _sign_and_click(at, key=f"tr_{c.consent_id}")                              # the run of the second click
    new = consent_db.get(consent_db.get(c.consent_id).successor_id)
    assert any(m.value == f"RE-ISSUED as `{new.consent_id[:8]}...`" for m in at.markdown)
    assert _stored(new.consent_id)["signature_data"][patient]["version"] == 2       # as one click stores it
    assert onchain.token.consent_count() == count + 1 and len(_rows(c.consent_id, "ONCHAIN_REVOKE")) == 1
    assert [e["result"] for e in _rows(c.consent_id, "CAPACITY_TRANSITION")] == ["SUCCESS"]


def test_one_form_creates_one_consent_and_a_changed_form_creates_another(app_test):
    from database import consent_db
    at = app_test.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    [s for s in at.selectbox if s.label == "Patient DID (Identity Pointer)"][0].set_value(PATIENT).run()
    [m for m in at.multiselect if m.label == "Data Access Scope (EMR Modules)"][0].set_value(["Observation"])
    expiry = [t for t in at.text_input if t.label.startswith("Expiry Time")][0]
    expiry.set_value((datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")).run()
    before = set(consent_db.CONSENTS)
    at = _click(at, "Initial Consent")
    (made,) = set(consent_db.CONSENTS) - before
    at = _click(at, "Initial Consent")
    assert set(consent_db.CONSENTS) - before == {made} and len(_rows(made, "CREATE_CONSENT")) == 1
    assert any(s.value.startswith(f"This form created the consent {made}. This click created nothing") for s in at.success)
    [t for t in at.text_input if t.label.startswith("Expiry Time")][0].set_value(
        (datetime.now() + timedelta(days=31)).strftime("%Y-%m-%d %H:%M:%S")).run()
    at = _click(at, "Initial Consent")
    assert len(set(consent_db.CONSENTS) - before) == 2


def test_the_server_runs_the_clicks_of_a_session_one_after_the_other():
    with open(os.path.join(ROOT, ".streamlit", "config.toml"), "rb") as f:
        assert tomllib.load(f)["runner"]["fastReruns"] is False


# ---- in a browser ------------------------------------------------------------------------------------------------------

# The application as it is served, with one difference: the answer of a submitted request comes two seconds later.
SLOW = '''import runpy, sys, time
from services import request_service
submit = request_service.submit_request


def slow(*args, **kwargs):
    answer = submit(*args, **kwargs)
    time.sleep(2)
    return answer


request_service.submit_request = slow
sys.argv = ["streamlit", *sys.argv[1:]]
runpy.run_module("streamlit", run_name="__main__")
'''


def _browser(playwright):
    """The Chromium of the environment, as tests/test_wallet_signing_page.py finds it."""
    found = sorted(glob.glob(os.path.join(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
                                          "chromium_headless_shell-*", "*", "chrome-headless-shell")))
    for path in ([os.environ["CHROMIUM"]] if os.environ.get("CHROMIUM") else []) + [None] + found[::-1]:
        try:
            return playwright.chromium.launch(**({"executable_path": path} if path else {}))
        except Exception:
            continue
    return None


@pytest.fixture()
def served(tmp_path):
    """app.py served from the repository in demo mode, offline and with stores of its own. Yields (url, database)."""
    pytest.importorskip("streamlit")
    env = {k: v for k, v in os.environ.items() if not k.startswith("STREAMLIT_")}
    env.update({name: "" for name in EMPTY})
    env.update(CHAIN_ID="11155111", HALAH_DB_PATH=str(tmp_path / "halah.db"), HALAH_VAULT_PATH=":memory:",
               HALAH_KEYSTORE_PATH=":memory:", HALAH_STATUS_LIST_PATH=str(tmp_path / "credential_status.json"),
               PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=ROOT)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env[name] = "http://127.0.0.1:9"                   # offline: an outside lookup fails at once
    for name in ("NO_PROXY", "no_proxy"):
        env.pop(name, None)
    (tmp_path / "slow.py").write_text(SLOW)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with open(tmp_path / "server.log", "w") as log:
        process = subprocess.Popen([sys.executable, str(tmp_path / "slow.py"), "run", "app.py", "--server.port", str(port),
                                    "--server.fileWatcherType", "none"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(240):
                try:
                    LOCAL.open(f"http://127.0.0.1:{port}/_stcore/health", timeout=1)
                    break
                except Exception:
                    if process.poll() is not None:
                        pytest.skip("streamlit run did not start here")
                    time.sleep(0.25)
            else:
                pytest.skip("the Streamlit server did not answer")
            yield f"http://127.0.0.1:{port}", str(tmp_path / "halah.db")
        finally:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()


def test_two_clicks_in_a_browser_make_one_request_and_the_page_shows_its_grant(served, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from services import identity_service as ids
    from tools.final_run_screens import Screens
    url, database = served

    def sign(typed):                                                  # stands for the wallets of the guardians and the requester
        party = {"Approval": "guardian", "AccessRequest": "requester"}[typed["primaryType"]]
        return ids.sign_typed_data(typed["message"][party], typed)[0]
    with sync_api.sync_playwright() as playwright:
        browser = _browser(playwright)
        if browser is None:
            pytest.skip("no Chromium can start in this environment")
        try:
            screens = Screens(browser.new_page(viewport={"width": 1440, "height": 900}), url, str(tmp_path), say=lambda line: None,
                              sign=sign)
            now = datetime.now()
            cid = screens.create({"patient": PATIENT, "patient_address": "0x" + "ab" * 20, "clinician": CLINICIAN, "guardians": G,
                                  "threshold": 2, "scope": ["Observation"], "context": "AU", "trigger": None,
                                  "start": (now - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S"),
                                  "expiry": (now + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")}, shot_done="created")
            for g in G:
                screens.approve(cid, g, "approved_" + g[-1])
            screens.clinician(cid, CLINICIAN, ["Observation"])
            screens.prepare_and_sign(cid, CLINICIAN)
            button = screens.p.get_by_role("button", name=re.compile("^Request Data Access")).first
            button.scroll_into_view_if_needed()
            box = button.bounding_box()
            spot = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            screens.p.mouse.click(*spot)
            time.sleep(0.7)                                             # the first request is still being submitted
            screens.p.mouse.click(*spot)
            screens.p.get_by_text(GRANTED).wait_for(timeout=60000)
            sync_api.expect(screens.p.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning", timeout=60000)
            assert GRANTED in screens.text() and "Access Denied" not in screens.text()
        finally:
            browser.close()
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        rows = [json.loads(r[0]) for r in connection.execute("SELECT body FROM audit ORDER BY ts")]
    finally:
        connection.close()
    assert [e["result"] for e in rows if e["consent_id"] == cid and e["action"] == "DATA_ACCESS"] == ["GRANTED"]
