"""The screens of tools/final_run_screens.py in a browser, on the real application: app.py served by `streamlit run` from
the repository in demo mode (every chain setting set and empty, so that a local .env file fills none of them), with
stores of its own in a temporary folder, and driven by the Chromium of the environment. The test wallets of the run
tool sign on the screens through the signing steps of the application (decisions D3, D4 and D5): the tool reads the
typed data that a step shows, signs it for the party it names, and puts the signature in its field; only the steps of
the action at hand are signed. In demo mode the derived demonstration keys stand for those wallets. The test is skipped
when Streamlit or the browser cannot start here."""
import glob, json, os, socket, sqlite3, subprocess, time, urllib.request
from datetime import datetime, timedelta
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMPTY = ("PRIVATE_KEY", "RPC_URL", "SEPOLIA_RPC_URL", "CONTRACT_ADDRESS", "CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS",
         "POSEIDON_ADDRESS", "GROTH16_VERIFIER_ADDRESS", "CONTRACT_V4_DEPLOY_BLOCK", "FINAL_RUN_REFUSALS_KEY")
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # this machine is asked directly
PATIENT = "did:patient:5f01f823-c8e8-9e40-c911-54b7b1ad843a"          # the scenario patient of the demonstration credentials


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


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    """app.py served in demo mode with stores of its own. Yields (url, database file, folder)."""
    pytest.importorskip("streamlit")
    folder = tmp_path_factory.mktemp("final_run_screens")
    env = {k: v for k, v in os.environ.items() if not k.startswith("STREAMLIT_")}
    env.update({name: "" for name in EMPTY})
    env.update(CHAIN_ID="11155111", HALAH_DB_PATH=str(folder / "halah.db"), HALAH_VAULT_PATH=":memory:",
               HALAH_KEYSTORE_PATH=":memory:", HALAH_STATUS_LIST_PATH=str(folder / "credential_status.json"),
               PYTHONDONTWRITEBYTECODE="1")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env[name] = "http://127.0.0.1:9"                   # offline: an outside lookup fails at once
    for name in ("NO_PROXY", "no_proxy"):
        env.pop(name, None)
    from tools.final_run import application_command
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = open(folder / "server.log", "w")
    process = subprocess.Popen(application_command(port), cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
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
        yield f"http://127.0.0.1:{port}", str(folder / "halah.db"), folder
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()


def _rows(database, consent_id, action):
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        rows = [json.loads(r[0]) for r in connection.execute("SELECT body FROM audit ORDER BY ts")]
    finally:
        connection.close()
    return [e for e in rows if e.get("consent_id") == consent_id and e.get("action") == action]


def test_screens_sign_the_steps_of_their_action_and_submit_a_prepared_request_later(served):
    sync_api = pytest.importorskip("playwright.sync_api")
    from services import identity_service as ids
    from tools.final_run_screens import Screens
    url, database, folder = served
    signed = []

    def sign(typed):                                                  # stands for the test wallets of the run tool
        party = {"Approval": "guardian", "AccessRequest": "requester"}[typed["primaryType"]]
        signed.append((typed["primaryType"], typed["message"][party], typed["message"]["consentId"]))
        return ids.sign_typed_data(typed["message"][party], typed)[0]
    with sync_api.sync_playwright() as playwright:
        browser = _browser(playwright)
        if browser is None:
            pytest.skip("no Chromium can start in this environment")
        try:
            screens = Screens(browser.new_page(viewport={"width": 1440, "height": 900}), url, str(folder / "screens"),
                              say=lambda line: None, sign=sign)
            os.makedirs(folder / "screens", exist_ok=True)
            assert screens.drives_multiselect() is True                # the Streamlit of requirements.txt draws it
            now = datetime.now()
            spec = {"patient": PATIENT, "patient_address": "0x" + "ab" * 20, "clinician": "did:hospital:001",
                    "guardians": ["did:parent:A", "did:parent:B"], "threshold": 2, "scope": ["Observation"], "context": "AU",
                    "trigger": None, "start": (now - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S"),
                    "expiry": (now + timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")}
            consent_id = screens.create(spec, shot_done="created")
            assert consent_id and (folder / "screens" / "created.png").exists()
            # the approval: the typed data over c that the screen shows is signed, for the guardian of the action only
            screens.approve(consent_id, "did:parent:A", "approved", shot_request="signing_request")
            assert [e["actor_did"] for e in _rows(database, consent_id, "SIGN_CONSENT") if e["result"] == "SUCCESS"] == ["did:parent:A"]
            assert signed == [("Approval", "did:parent:A", consent_id)]
            # the request: prepared, signed by the requester, submitted; refused before the threshold, its signature verified
            screens.request(consent_id, "did:hospital:001", ["Observation"], shot_before="before", shot_after="denied")
            (access,) = _rows(database, consent_id, "DATA_ACCESS")
            assert (access["result"], access["metadata"]["deny_code"]) == ("DENIED", "APPROVAL-PENDING")
            assert access["metadata"]["request_signature"]["verified"] is True
            # a request prepared and signed on a page of its own, and submitted later (S5-12)
            later = screens.prepared(consent_id, "did:hospital:001", ["Observation"], shot="prepared")
            assert len(_rows(database, consent_id, "DATA_ACCESS")) == 1     # nothing is submitted yet
            later.submit("submitted")
            later.close()
            accesses = _rows(database, consent_id, "DATA_ACCESS")
            assert len(accesses) == 2 and accesses[-1]["metadata"]["request_signature"]["verified"] is True
            # a signature given as it is (the replay of CS-04) is put in the field and refused, and nothing is recorded
            replayed = accesses[-1]["metadata"]["request_signature"]["signature"]
            screens.approve(consent_id, "did:parent:B", "replayed", signature=replayed)
            assert not [e for e in _rows(database, consent_id, "SIGN_CONSENT") if e["actor_did"] == "did:parent:B"]
            assert "EIP-712 signature verification failed - approval rejected." in screens.text()
            assert [s[0] for s in signed] == ["Approval", "AccessRequest", "AccessRequest"]       # B's step was not signed
            assert screens.guardian_options(consent_id) == ["did:parent:A", "did:parent:B"]
        finally:
            browser.close()
