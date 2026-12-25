"""A rehearsal of the Chapter 5 stages of the final run (tools/final_run.py) on the in-memory chain, through the running
application (app.py, with Streamlit's test runner in place of the browser), in rehearsal mode: test wallets of the tool
sign in place of the MetaMask accounts of Layan's case and of the Refusals account (decision D4).

What it shows, for the parts of stage 1 that Chapter 5 reports (S5-01 to S5-12, and the case study up to the
registrar, without the granted request of CS-05, which needs the built circuit):
  - every scenario of Chapter 5 ends with its expected outcome and deny code;
  - the parties are did:key identifiers of wallets that the tool holds outside the application (decision D3), with the
    credentials of the run issued to them at stage 1 and the date of birth that makes Layan eighteen on the next day;
  - a request in the interval between THRESHOLD-MET and the receipt of the mint is refused with TOKEN-PENDING (D9);
  - Stage 3 on Layan's consent: the uncle refused at Ward_match and Mrs Huda's real approval of K23 refused on Layan's
    consent, each with the count unchanged at 1 of 2 (D21);
  - S5-08, S5-09 and S5-10 are transactions of the Refusals account, mined with status 0, their hashes kept (D20);
  - every token is checked right after its mint with tools/verify_poc.verify_token (D25), every mint has its submit and
    confirm times (D27), and the gas of the run's own mints is measured from its sequence file at depths 16 and 8 (D28);
  - a token is never checked at its mint without its receipt compared with its ONCHAIN_MINT row: a receipt that cannot
    be read fails the token and the closing check of the mints;
  - a refused transaction is sent only after the contract reverted the same call, never when the call is refused for
    another reason than the one expected, and never twice; a kept one whose receipt comes late is never dropped.
And that the run itself (not a rehearsal) never lets a test wallet sign for a MetaMask account: such a step is made by
hand, and the tool waits for the application to record it.

The chain is an in-memory EVM with the real bytecode of blockchain/abi (no network, no Sepolia). The owner key is
derived from a label in this file: it is a test key and holds nothing."""
import json
import os
import re
import stat
import threading
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
TEST_KEY_LABEL = "halah final run chapter 5 rehearsal owner"      # the owner key is derived from this label (not a secret)
CHAPTER_5 = ("S5-01", "S5-02", "S5-03", "S5-04", "S5-05", "S5-06", "S5-07", "S5-08", "S5-09", "S5-10", "S5-11", "S5-12",
             "CS-01", "CS-02", "CS-04", "CS-03", "CS-06")


# ---- the chain and the application ------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def base():
    """One in-memory chain for the module, with a funded owner key and the four contracts deployed from it."""
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    from web3 import Web3, EthereumTesterProvider
    from blockchain import contract_v4 as v4, deploy_v4
    w3 = Web3(EthereumTesterProvider())
    key = Web3.keccak(text=TEST_KEY_LABEL)
    signer = w3.eth.account.from_key(key).address
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": signer, "value": 10 ** 20, "gas": 21000})
    stack = {}
    for name, k in deploy_v4.ORDER:
        args = {"token": ("poseidon",), "verifier": ("groth16", "token")}.get(k, ())
        stack[k], _ = v4.deploy_contract(w3, key, name, *[stack[x] for x in args])
    return SimpleNamespace(w3=w3, Web3=Web3, v4=v4, tester=w3.provider.ethereum_tester, key=key, key_hex=Web3.to_hex(key),
                           signer=signer, stack=stack, chain_id=w3.eth.chain_id)


@pytest.fixture()
def chain(base, monkeypatch):
    """The chain in its fresh state, the application in on-chain mode against it, the derived keys refused as the
    application refuses them with a chain configured, and the typed data of every signature for this chain."""
    from blockchain import onchain_ui
    from services import blockchain_service as bc, identity_service as ids
    snapshot = base.tester.take_snapshot()
    monkeypatch.setenv("CHAIN_ID", str(base.chain_id))
    monkeypatch.setattr(ids, "CHAIN_ID", base.chain_id)
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", base.stack["token"])
    monkeypatch.setenv("VERIFIER_ADDRESS", base.stack["verifier"])
    monkeypatch.setenv("PRIVATE_KEY", base.key_hex)
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: base.v4.ConsentContractV4(
        w3=base.w3, address=base.stack["token"], private_key=None if read_only else base.key, read_only=read_only))
    monkeypatch.setattr(bc, "verifier_client", lambda read_only=False: base.v4.DecisionVerifierContract(
        w3=base.w3, address=base.stack["verifier"], private_key=None if read_only else base.key, read_only=read_only))
    status = bc.chain_status()
    monkeypatch.setattr(onchain_ui, "_cached_status", lambda: status)
    yield base
    for t in threading.enumerate():                                  # no mint of this test is left running
        if t.name.startswith("anchor-"):
            t.join(timeout=60)
    base.tester.revert_to_snapshot(snapshot)


@pytest.fixture()
def gate(monkeypatch):
    """The receipt of a mint can be held back: while the gate is closed, the mint of the background job waits."""
    from services import blockchain_service as bc
    opened, mint = threading.Event(), bc.mint_consent
    opened.set()

    def held(consent):
        opened.wait(120)
        return mint(consent)
    monkeypatch.setattr(bc, "mint_consent", held)
    return opened


# ---- the screens, driven by Streamlit's test runner -------------------------------------------------------------------

class _Prepared:
    """A request prepared and signed on a page of its own, submitted later (S5-12)."""

    def __init__(self, screens, at):
        self.screens, self.at = screens, at

    def submit(self, shot=None):
        self.screens.actions.append("submit")
        [b for b in self.at.button if b.label.startswith("Request Data Access")][0].click().run()
        assert not self.at.exception
        self.screens.shot(shot)
        self.screens.gate.set()                                       # the receipt of the mint may come now

    def close(self):
        self.screens.gate.set()


class _AppScreens:
    """The actions of tools/final_run_screens.Screens, made on the running application with Streamlit's test runner:
    each action opens a new session, as a newly loaded page does. A signature is made by the wallet that the run hands
    in `sign` (tools/final_run.Run.sign_for), for the signing steps of the action only."""

    def __init__(self, app_test, folder, sign, gate):
        self.AppTest, self.folder, self.sign, self.gate = app_test, folder, sign, gate
        self.p = SimpleNamespace(screenshot=lambda **kw: None)
        self.last, self.actions = None, []
        os.makedirs(folder, exist_ok=True)

    def page(self, role="Patient"):
        at = self.AppTest.from_file(APP, default_timeout=120).run()
        if role != "Patient":
            at.sidebar.selectbox[0].set_value(role).run()
        self.last = at
        return at

    def shot(self, name):
        if name:
            self.actions.append(f"shot {name}")
            open(os.path.join(self.folder, f"{name}.png"), "w").close()

    def text(self):
        return " ".join(e.value for e in (self.last.error if self.last else []))

    @staticmethod
    def field(at, label, kind="text_input"):
        return [w for w in getattr(at, kind) if w.label == label][0]

    def sign_steps(self, at, primary, **fields):
        steps = at.session_state["signing_steps"] if "signing_steps" in at.session_state else {}
        signed = 0
        for field in at.text_input:
            step = steps.get(field.key) if field.key else None
            if not step or (field.value or "").strip():
                continue
            typed = step["typed_data"]
            if typed.get("primaryType") != primary or any(str(typed["message"].get(k)) != str(v) for k, v in fields.items()):
                continue
            signature = self.sign(typed)
            if signature:
                field.set_value(signature)
                signed += 1
        return signed

    # ---- Patient screen
    def create(self, spec, shot_form=None, shot_done=None):
        self.actions.append("create")
        at = self.page("Patient")
        self.field(at, "Patient DID (Identity Pointer)", "selectbox").set_value(spec["patient"]).run()
        self.field(at, "Patient Wallet Address (0x..., for the patient's own signatures)").set_value(spec.get("patient_address") or "").run()
        self.field(at, "Authorised Clinician DID").set_value(spec["clinician"]).run()
        if spec.get("context", "AU") != "AU":
            self.field(at, "Consent Context (jurisdiction code)", "selectbox").set_value(spec["context"]).run()
        self.field(at, "Data Access Scope (EMR Modules)", "multiselect").set_value(list(spec["scope"])).run()
        if spec.get("trigger"):
            self.field(at, "Conditional Trigger Event (optional)").set_value(spec["trigger"]).run()
        self.field(at, "Designated Guardian DIDs (Comma Separated)", "text_area").set_value(",".join(spec["guardians"])).run()
        self.field(at, "Approval Threshold N (guardians who must approve)", "number_input").set_value(int(spec["threshold"])).run()
        self.field(at, "Expiry Time (YYYY-MM-DD HH:MM:SS)").set_value(spec["expiry"]).run()
        self.field(at, "Start Time (YYYY-MM-DD HH:MM:SS)").set_value(spec["start"]).run()
        self.shot(shot_form)
        [b for b in at.button if b.label == "Initial Consent"][0].click().run()
        assert not at.exception
        found = None
        for m in at.markdown:
            match = re.search(r"Consent ID:</b>\s*([0-9a-f-]{36})", m.value)
            if match:
                found = match.group(1)
        self.shot(shot_done)
        return found

    # ---- Guardian screen
    def guardian(self, consent_id, guardian=None):
        at = self.page("Guardian")
        self.field(at, "Enter Target Consent ID").set_value(consent_id).run()
        if guardian:
            self.field(at, "Select Your Guardian DID Identity", "selectbox").set_value(guardian).run()
        return at

    def approve(self, consent_id, guardian, shot=None, signature=None, shot_request=None):
        self.actions.append("approve")
        at = self.guardian(consent_id, guardian)
        self.shot(shot_request)
        if signature:
            self.field(at, "Signature of the approval (0x...)").set_value(signature)
        else:
            self.sign_steps(at, "Approval", consentId=consent_id, guardian=guardian)
        [b for b in at.button if b.label == "Sign Consent via VC"][0].click().run()
        assert not at.exception
        self.shot(shot)

    def view_guardian(self, consent_id, guardian=None, shot=None):
        self.guardian(consent_id, guardian)
        self.shot(shot)

    def anchored(self, consent_id, shot=None):
        self.guardian(consent_id)
        self.shot(shot)

    def anchor_again(self, consent_id):
        at = self.guardian(consent_id)
        [b for b in at.button if b.label.startswith("Anchor on")][0].click().run()

    def guardian_options(self, consent_id, shot=None):
        at = self.guardian(consent_id)
        self.shot(shot)
        return list(self.field(at, "Select Your Guardian DID Identity", "selectbox").options)

    # ---- Clinician screen
    def clinician(self, consent_id, requester, scope=(), purpose="Treatment"):
        at = self.page("Clinician")
        self.field(at, "Enter Authorised Consent ID").set_value(consent_id).run()
        self.field(at, "Your Clinician DID (requester)").set_value(requester).run()
        if purpose != "Treatment":
            self.field(at, "Purpose of this request", "selectbox").set_value(purpose).run()
        if scope:
            self.field(at, "Select Request Scope", "multiselect").set_value(list(scope)).run()
        return at

    def prepare_and_sign(self, at, consent_id, requester):
        [b for b in at.button if b.label == "Prepare the request for signing"][0].click().run()
        return self.sign_steps(at, "AccessRequest", consentId=consent_id, requester=requester)

    def request(self, consent_id, requester, scope=(), purpose="Treatment", context="AU", shot_before=None, shot_after=None):
        self.actions.append("request")
        at = self.clinician(consent_id, requester, scope, purpose)
        assert self.prepare_and_sign(at, consent_id, requester) == 1
        self.shot(shot_before)
        [b for b in at.button if b.label.startswith("Request Data Access")][0].click().run()
        assert not at.exception
        self.shot(shot_after)

    def prepared(self, consent_id, requester, scope=(), purpose="Treatment", shot=None):
        self.actions.append("prepared")
        at = self.clinician(consent_id, requester, scope, purpose)
        assert self.prepare_and_sign(at, consent_id, requester) == 1
        self.shot(shot)
        self.gate.clear()                                             # the receipt of the next mint is held back
        return _Prepared(self, at)

    def view_clinician(self, consent_id, requester, scope=(), purpose="Treatment", shot=None):
        self.clinician(consent_id, requester, scope, purpose)
        self.shot(shot)


# ---- the run ---------------------------------------------------------------------------------------------------------

@pytest.fixture()
def rehearsal(chain, gate, tmp_path, monkeypatch):
    """A run of the tool in rehearsal mode on the in-memory chain, its stores in its own folder, the application of the
    test writing the database and the status list of the run."""
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    from services import identity_service as ids
    from tools import final_run as tool
    monkeypatch.chdir(ROOT)
    out = tmp_path / "rehearsal"
    (out / "app").mkdir(parents=True)
    monkeypatch.setenv("HALAH_DB_PATH", str(out / "app" / "halah_final.db"))
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(out / "app" / "credential_status.json"))
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", ids.CREDENTIALS_PATH)    # the run sets the store of its own: undone afterwards
    monkeypatch.setenv("HALAH_CREDENTIALS_PATH", ids.CREDENTIALS_PATH)
    about, scenarios = tool.load_scenarios()
    said = []
    run = tool.Run(str(out), about, scenarios, say=said.append, rehearsal=True)
    run.parties.load()
    run.v4, run.w3 = chain.v4, chain.w3
    run.token = chain.v4.ConsentContractV4(w3=chain.w3, address=chain.stack["token"], read_only=True)
    run.verifier = chain.v4.DecisionVerifierContract(w3=chain.w3, address=chain.stack["verifier"], read_only=True)
    run.chain_id, run.sepolia, run.network, run.url = chain.chain_id, False, f"chain{chain.chain_id}", "the application of the test"
    run.refusals = run.parties.account("Refusals")
    run.fund(run.refusals.address)
    run.screens = _AppScreens(AppTest, str(out / "screens"), run.sign_for, gate)
    return SimpleNamespace(tool=tool, run=run, out=out, said=said, chain=chain, about=about)


def _part(r, scenario_id, part=""):
    function = [f for sid, p, f in r.tool.Run.STAGES[1] if sid == scenario_id and p == part][0]
    r.run.run_part(1, scenario_id, part, function)


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def test_rehearsal_of_the_chapter_5_stages_on_the_in_memory_chain(rehearsal):
    r, run, out = rehearsal, rehearsal.run, rehearsal.out
    from services import identity_service as ids
    from tools import issue_demo_credentials as idc
    run.state["stages"]["1"] = {"started": "rehearsal"}
    run.issue_credentials()

    # the parties: did:key identifiers of wallets the tool holds outside the application, named in the evidence by address
    parties = _json(out / "parties.json")
    assert parties["rehearsal"] is True
    for label in ("did:parent:A", "did:hospital:001", "Faisal", "Huda", "Uncle", "Mitchell", "Registrar"):
        entry = parties["parties"][label]
        assert entry["did"].startswith("did:key:z") and entry["address"].startswith("0x")
    private = out / "private"
    assert stat.S_IMODE(os.stat(private).st_mode) == 0o700 and stat.S_IMODE(os.stat(private / "wallets.json").st_mode) == 0o600
    assert (private / ".gitignore").read_text() == "*\n"
    for key in _json(private / "wallets.json")["keys"].values():           # no key of a wallet in the evidence or the state
        for name in ("parties.json", "run_state.json"):
            assert key[2:] not in (out / name).read_text()
    # the credentials of the run: issued to the did:key identifiers at stage 1, Layan eighteen on the day after it
    store = _json(run.credentials_path)
    faisal = [c for c in store["credentials"] if c["credentialSubject"]["id"] == run.did("Faisal")][0]
    born = run.state["credentials"]["birth_date_of_layan_and_the_transition_patient"]
    assert born == r.tool.eighteen_tomorrow(run.trusted()["time"]).isoformat() != idc.BIRTH_DATES[idc.LAYAN]
    assert ids.credential_claims(faisal)["wardBirthDates"][idc.LAYAN] == born
    assert {c["credentialSubject"].get("guardianOf") and tuple(c["credentialSubject"]["guardianOf"]) for c in store["credentials"]} <= \
        {None, (idc.LAYAN, idc.SCENARIOS, idc.TRANSITION), (idc.SCENARIOS,)}       # decision ADD5: the three patients only
    with open(os.path.join(ROOT, "data", "credentials", "demo_credentials.json"), encoding="utf-8") as f:
        assert '"2010-03-14"' in f.read()                                  # the committed demonstration file keeps the case study date

    for scenario_id, part in (("S5-01", "creation and the first approval"), ("S5-12", ""), ("S5-01", "the mint and the token"),
                              ("S5-02", ""), ("S5-03", ""), ("S5-04", ""), ("S5-05", ""), ("S5-06", ""), ("S5-07", ""),
                              ("S5-08", ""), ("S5-09", ""), ("S5-10", ""), ("S5-11", ""), ("CS-01", ""), ("CS-02", ""),
                              ("CS-04", ""), ("CS-03", ""), ("CS-06", "")):
        _part(r, scenario_id, part)
    results = run.state["results"]
    # every scenario of Chapter 5: its expected outcome and its deny code
    assert {sid: results[sid]["result"] for sid in CHAPTER_5} == {sid: "PASS" for sid in CHAPTER_5}, \
        {sid: (results[sid].get("message"), results[sid].get("differences")) for sid in CHAPTER_5 if results[sid]["result"] != "PASS"}
    observed = {sid: results[sid]["observed"] for sid in CHAPTER_5}
    assert {sid: observed[sid].get("deny_code") for sid in ("S5-04", "S5-05", "S5-06", "S5-11", "S5-12", "CS-06")} == {
        "S5-04": "APPROVAL-PENDING", "S5-05": "APPROVAL-PENDING", "S5-06": "APPROVAL-PENDING", "S5-11": "IDENTITY-INVALID",
        "S5-12": "TOKEN-PENDING", "CS-06": "REQUESTER-NOT-NAMED"}
    assert observed["CS-06"]["deny_codes"] == ["REQUESTER-NOT-NAMED", "PURPOSE-MISMATCH"]

    # S5-11 kept the mark of its revocation, which a later start of stage 1 reads
    assert run.state["kept"][r.tool.S5_11_REVOKED] == run.did("did:parent:D")
    run.issue_credentials()

    # D9: the request in the interval between THRESHOLD-MET and the receipt of the mint
    k22 = run.cid("K22")
    actions = [e["action"] for e in run.rows(k22) if e["action"] in ("MINT_SBT", "DATA_ACCESS", "ONCHAIN_MINT")]
    # (the request of S5-11 on K22 comes later)
    assert actions[:3] == ["MINT_SBT", "DATA_ACCESS", "ONCHAIN_MINT"] and observed["S5-12"]["in_the_interval"] is True
    assert observed["S5-12"]["state"] == "PENDING_TOKEN" and observed["S5-12"]["failed_checks"] == ["VL"]
    assert "screens/S5-01_04_guardian_B_2of2_token.png" in results["S5-01"]["evidence"]    # the second approval is S5-01's step
    # the request is submitted right after the approval of guardian B, before any screenshot, and the screenshot of that
    # approval is taken after the request
    steps = run.screens.actions
    at = steps.index("shot S5-12_01_clinician_prepared_at_1of2")
    assert steps[at + 1:at + 5] == ["approve", "submit", "shot S5-12_02_clinician_denied_token_pending",
                                    "shot S5-01_04_guardian_B_2of2_token"]

    # D21: Stage 3 on Layan's consent, two rows, each with the count unchanged at 1 of 2
    rows = _json(out / "service" / "CS-04.json")["rows"]
    assert [(x["count_before"], x["count_after"]) for x in rows] == [("1/2", "1/2"), ("1/2", "1/2")]
    assert rows[0]["algorithm_5_1"]["reason"] == "AUTHORITY_MISMATCH" and rows[0]["algorithm_5_1"]["checks"]["Ward_match"] is False
    assert rows[0]["signature_verifies_for_his_did_key"] is True and rows[0]["refused_by"].startswith("Ward_match")
    k23 = run.consent(run.cid("K23"))
    assert rows[1]["signature"] == k23.signature_data[run.did("Huda")]["signature"]          # her real approval of K23
    assert (rows[1]["verifies_for_its_own_consent"], rows[1]["verifies_for_layan"], rows[1]["approval_recorded"]) == (True, False, False)
    layan = run.cid("L")
    assert [e["actor_did"] for e in run.rows(layan, "SIGN_CONSENT", "SUCCESS")] == [run.did("Faisal"), run.did("Huda")]
    assert not run.state["consents"].keys() - {"K22", "K23", "K35", "KPEND", "L"}          # no extra consent

    # D20: the refused transactions of the Refusals account, mined with status 0, their hashes kept
    refusals = _json(out / "chain" / "refusals.json")
    assert [(x["scenario"], x["status"], x["call_refused"]) for x in refusals] == [("S5-08", 0, True), ("S5-09", 0, True), ("S5-10", 0, True)]
    assert [x["reason"] for x in refusals] == ["Ownable: caller is not the owner", "Ownable: caller is not the owner",
                                               "ERC721: caller is not token owner or approved"]
    for x in refusals:
        receipt = r.chain.w3.eth.get_transaction_receipt(x["tx_hash"])
        assert receipt["status"] == 0 and receipt["from"] == run.refusals.address == x["from"] and x["reason_at_block"] == x["reason"]
        assert x["tx_hash"] in results[x["scenario"]]["transactions"]
    assert observed["S5-10"]["holder_reason"] == "Soulbound Token"      # the holder's refusal stays a call
    owner = run.token.contract.functions.owner().call()
    assert owner != run.refusals.address and run.token.consent_count() == 4

    # D25: every token checked right after its mint, the text and the JSON in the evidence
    mints = _json(out / "chain" / "mints.json")
    assert [m["key"] for m in mints] == ["K22", "K23", "K35", "L"] and all(m["verified"] is True for m in mints)
    for m in mints:
        text = (out / "verification" / "tokens" / f"{m['file']}.txt").read_text()
        summary = _json(out / "verification" / "tokens" / f"{m['file']}.json")
        assert text.rstrip().endswith("RESULT: ALL CHECKS PASSED") and summary["passed"] is True
        assert summary["token"]["recomputed"] is True and summary["token"]["mint"]["ok"] is True and "rpc" not in summary
        # D27: the submit and confirm times of every mint, those the client took when it sent the mint and read its
        # receipt (decision D22: one definition for every transaction), in ISO form (UTC)
        row = run.rows(m["consent_id"], "ONCHAIN_MINT", "SUCCESS")[-1]
        sent, receipt = row["metadata"]["times"]["submitted_at"], row["metadata"]["times"]["confirmed_at"]
        assert m["submitted_at"] < m["confirmed_at"] and m["submitted_at"].endswith("+00:00") and m["no_time"] is None
        assert m["seconds"] == round(receipt - sent, 3) >= 0

    # the closing parts that need no browser: the ledger, the receipts, the checks of the mints, the times and the gas
    ledger = run.export_ledger()
    receipts = run.export_chain(ledger)
    assert [x["action"] for x in receipts if x["action"].startswith("refused")] == ["refused mintConsent", "refused revoke",
                                                                                   "refused transferFrom"]
    run.state["closing_checks"] = {}
    run.check_mints(receipts)
    timed = run.measure_submit_confirmation()
    gas = run.measure_gas(receipts)
    run.write_timings_readme()
    assert all(c["passed"] for c in run.state["closing_checks"].values()), run.state["closing_checks"]
    assert timed["summary"]["mint"]["n"] == 4 and timed["ledger_transactions_without_event"] == []
    # chain/receipts.csv and timings/submit_confirmation.json give every mint the same times
    by_tx = {t["tx_hash"]: t for t in timed["transactions"]}
    assert [(x["submitted_at"], x["confirmed_at"], x["latency_s"]) for x in receipts if x["action"] == "mint"] == [
        (by_tx[x["tx_hash"]]["submitted_at"], by_tx[x["tx_hash"]]["confirmed_at"], by_tx[x["tx_hash"]]["seconds"])
        for x in receipts if x["action"] == "mint"] == [(m["submitted_at"], m["confirmed_at"], m["seconds"]) for m in mints]
    assert _json(out / "timings" / "submit_confirmation.json")["summary"]["mint"]["n"] == 4
    sequence = _json(out / "timings" / "gas_sequence.json")
    minted = [run.consent(run.cid(k)) for k in ("K22", "K23", "K35", "L")]
    assert sequence == [{"op": "mint", "commitment": str(int(c.commitment, 16)), "holder": c.token_address, "gas_used": m["gas_used"]}
                        for c, m in zip(minted, mints)]
    assert gas["not_measured"] == {} and gas["sequence"]["mints"] == 4
    # the same input data on two local chains gives the same gas. Their prices are not those of Sepolia, and the closing
    # names the difference of every step
    assert [o["16"]["gas"] for o in gas["operations"]] == [m["gas_used"] for m in mints]
    differences = ", ".join(f"step {n} (mint of token {n}) {o['16']['at_sepolia_prices']['total'] - m['gas_used']:+,}"
                            for n, (o, m) in enumerate(zip(gas["operations"], mints), 1))
    detail = run.state["closing_checks"]["gas of the mints and revokes at depths 16 and 8"]["detail"]
    assert detail.endswith("add up to the receipt at 0 of 4 steps. Total less receipt: " + differences)
    assert [g["gas_used"] for g in _json(out / "timings" / "gas_of_the_run.json")] == [m["gas_used"] for m in mints]
    readme = (out / "timings" / "README.md").read_text()
    assert "python3 tools/measure_local_timing.py --out " in readme and "python3 tools/submit_confirmation.py " in readme
    assert "python3 tools/measure_gas_depth.py --sequence " in readme
    run.write_readme()
    text = (out / "README.md").read_text()
    assert text.splitlines()[2].startswith("REHEARSAL. This folder is a rehearsal on a local test chain, not the final run")
    assert "verification/tokens/" in text and "chain/refusals.json" in text and "'What is checked'" in text
    for name in ("README.md", "run_state.json", "parties.json"):
        assert r.chain.key_hex[2:] not in (out / name).read_text()       # nor the key of the owner


def test_a_mint_receipt_that_arrives_before_the_interval_request_makes_S5_12_fail_with_that_reason(rehearsal, monkeypatch):
    """Decision D9: when the receipt of the mint of K22 is recorded before the request of S5-12 all the same (here the
    mint is let through as soon as the second approval is clicked, and its receipt is recorded before the tool goes on),
    the interval was not shown. The scenario is FAIL with the reason that the mint receipt arrived before the interval
    request, not an error, and the run goes on. No request is submitted, since the page drawn at 1 of 2 offers the
    button of a consent that is not ACTIVE, and the screenshot of the second approval is still taken for S5-01."""
    r, run = rehearsal, rehearsal.run
    run.state["stages"]["1"] = {"started": "rehearsal"}
    run.issue_credentials()
    _part(r, "S5-01", "creation and the first approval")
    screens, k22 = run.screens, run.cid("K22")
    approve = screens.approve

    def receipt_first(*args, **kw):
        approve(*args, **kw)
        screens.gate.set()                                            # the mint is not held back
        run.wait("the receipt of the mint of K22", lambda: run.rows(k22, "ONCHAIN_MINT", "SUCCESS"), 120)
    monkeypatch.setattr(screens, "approve", receipt_first)
    _part(r, "S5-12", "")
    result = run.state["results"]["S5-12"]
    assert result["result"] == "FAIL" and "the mint receipt arrived before the interval request" in result["notes"], result
    assert "in_the_interval: observed False, expected True" in result["differences"] and "message" not in result
    assert "S5-12:" in run.state["done"] and any(line.startswith("    -> FAIL: ") for line in r.said)
    assert run.rows(k22, "DATA_ACCESS") == [] and "submit" not in screens.actions
    assert "screens/S5-12_02_clinician_denied_token_pending.png" not in result["evidence"]
    assert "screens/S5-01_04_guardian_B_2of2_token.png" in run.state["results"]["S5-01"]["evidence"]
    assert screens.actions[-1] == "shot S5-01_04_guardian_B_2of2_token"


def test_a_mint_that_fails_before_the_interval_request_leaves_the_interval_open_and_S5_12_makes_its_request(rehearsal,
                                                                                                          monkeypatch):
    """Decision D9: the interval ends at the confirmed receipt of the mint. A mint that fails before the request (here its
    transaction cannot be sent, and the ONCHAIN_MINT FAILED row is recorded before the tool goes on) leaves K22
    PENDING_TOKEN (state_service.token_confirmed), so no receipt came: the request of S5-12 is still submitted and
    refused with TOKEN-PENDING in the interval, and the reason of a receipt that came first is not recorded."""
    from services import blockchain_service as bc
    r, run = rehearsal, rehearsal.run
    run.state["stages"]["1"] = {"started": "rehearsal"}
    run.issue_credentials()
    _part(r, "S5-01", "creation and the first approval")
    screens, k22 = run.screens, run.cid("K22")
    approve, mint, sent = screens.approve, bc.mint_consent, []

    def fails_once(consent):
        sent.append(consent.consent_id)
        if len(sent) == 1:
            raise RuntimeError("the transaction of the mint could not be sent")
        return mint(consent)
    monkeypatch.setattr(bc, "mint_consent", fails_once)

    def failure_first(*args, **kw):
        approve(*args, **kw)
        run.wait("the failed mint of K22", lambda: run.rows(k22, "ONCHAIN_MINT", "FAILED"), 120)
    monkeypatch.setattr(screens, "approve", failure_first)
    _part(r, "S5-12", "")
    result = run.state["results"]["S5-12"]
    assert result["result"] == "PASS" and "message" not in result, result
    assert "the mint receipt arrived before the interval request" not in result.get("notes", [])
    observed = result["observed"]
    assert observed["in_the_interval"] is True and observed["outcome"] == "DENIED" and observed["deny_code"] == "TOKEN-PENDING"
    assert observed["state"] == "PENDING_TOKEN" and observed["failed_checks"] == ["VL"]
    assert "submit" in screens.actions and len(run.rows(k22, "DATA_ACCESS", "DENIED")) == 1
    assert len(run.rows(k22, "ONCHAIN_MINT", "FAILED")) == 1 and run.rows(k22, "ONCHAIN_MINT", "SUCCESS") == []
    assert "screens/S5-12_02_clinician_denied_token_pending.png" in result["evidence"]
    assert "screens/S5-01_04_guardian_B_2of2_token.png" in run.state["results"]["S5-01"]["evidence"]


@pytest.mark.parametrize("failing", ["the wait for the answer", "the wait for the DATA_ACCESS record"])
def test_a_mint_receipt_that_arrives_after_the_read_and_before_the_click_makes_S5_12_fail_with_that_reason(rehearsal,
                                                                                                         monkeypatch,
                                                                                                         failing):
    """Decision D9: the receipt of the mint of K22 is recorded after the tool has read the ledger and before the click of
    the prepared request. The page drawn at 1 of 2 offers the button of a consent that is not ACTIVE, the application
    does not take its click once the consent is ACTIVE, and no answer comes: Screens.submit stops waiting for the answer
    (as tools/final_run_screens.Screens.submit does when the text never comes), or the wait for the DATA_ACCESS record
    runs out. The scenario is FAIL with the reason that the mint receipt arrived before the interval request, not an
    error; no screenshot of a denial is listed, and the screenshot of the second approval is taken for S5-01."""
    r, run = rehearsal, rehearsal.run
    run.state["stages"]["1"] = {"started": "rehearsal"}
    run.issue_credentials()
    _part(r, "S5-01", "creation and the first approval")
    screens, k22 = run.screens, run.cid("K22")
    wait, submit = run.wait, _Prepared.submit

    def receipt_before_the_click(page, shot=None):
        screens.gate.set()                                            # the mint is let through before the click
        wait("the receipt of the mint of K22", lambda: run.rows(k22, "ONCHAIN_MINT", "SUCCESS"), 120)
        if failing == "the wait for the DATA_ACCESS record":
            return submit(page, shot)
        screens.actions.append("submit")                              # as Screens.submit: the click, then the answer
        [b for b in page.at.button if b.label.startswith("Request Data Access")][0].click().run()
        if not [e for e in list(page.at.success) + list(page.at.error) if re.search("Access Granted|Access Denied", e.value)]:
            raise TimeoutError("waited for the text Access Granted|Access Denied")
        screens.shot(shot)
    monkeypatch.setattr(_Prepared, "submit", receipt_before_the_click)
    monkeypatch.setattr(run, "wait", lambda what, read, seconds=300: wait(what, read, min(seconds, 5)))
    _part(r, "S5-12", "")
    result = run.state["results"]["S5-12"]
    assert result["result"] == "FAIL" and "message" not in result, result
    assert "the mint receipt arrived before the interval request" in result["notes"]
    assert "in_the_interval: observed False, expected True" in result["differences"]
    assert "S5-12:" in run.state["done"] and any(line.startswith("    -> FAIL: ") for line in r.said)
    assert "submit" in screens.actions and run.rows(k22, "DATA_ACCESS") == []
    assert "screens/S5-12_02_clinician_denied_token_pending.png" not in result["evidence"]
    assert "screens/S5-01_04_guardian_B_2of2_token.png" in run.state["results"]["S5-01"]["evidence"]
    assert screens.actions[-1] == "shot S5-01_04_guardian_B_2of2_token"


def test_a_failed_request_of_S5_12_without_the_mint_receipt_is_an_error(rehearsal, monkeypatch):
    """A failure of the request of S5-12 while the ledger holds no confirmed receipt of the mint of K22 is not taken for a
    receipt that came first: it is an error of the part, with its message, and the screenshot of the second approval is
    taken for S5-01 all the same."""
    r, run = rehearsal, rehearsal.run
    run.state["stages"]["1"] = {"started": "rehearsal"}
    run.issue_credentials()
    _part(r, "S5-01", "creation and the first approval")

    def no_answer(page, shot=None):
        raise TimeoutError("waited for the text Access Granted|Access Denied")
    monkeypatch.setattr(_Prepared, "submit", no_answer)
    _part(r, "S5-12", "")
    result = run.state["results"]["S5-12"]
    assert result["result"] == "ERROR" and result["message"].startswith("TimeoutError: waited for the text"), result
    assert "the mint receipt arrived before the interval request" not in result.get("notes", [])
    assert "screens/S5-01_04_guardian_B_2of2_token.png" in run.state["results"]["S5-01"]["evidence"]


def test_the_rows_of_the_application_tell_a_request_refused_without_a_decision_from_a_refused_one(rehearsal, monkeypatch):
    """What refused_without_a_decision of the tool reads is what the application records: a click before the signature, and
    a node that does not answer while the proof is made or verified, are no answer of the decision rule; a signature of
    another account and an error that is not the node's are."""
    r, run = rehearsal, rehearsal.run
    from eth_account import Account
    from services import blockchain_service as bc
    run.state["stages"]["1"], run.current = {"started": "rehearsal"}, "S5-01"
    run.issue_credentials()
    run.issue("K22")
    consent_id, clinician = run.cid("K22"), run.did("did:hospital:001")

    def row():
        return run.rows(consent_id, "DATA_ACCESS")[-1]

    def click(sign=None):
        at = run.screens.clinician(consent_id, clinician, ["Observation"])
        if sign:
            monkeypatch.setattr(run.screens, "sign", sign)
            run.screens.prepare_and_sign(at, consent_id, clinician)
        [b for b in at.button if b.label.startswith("Request Data Access")][0].click().run()
        assert not at.exception
        return row()
    unsigned = click()
    assert unsigned["result"] == "DENIED" and unsigned["metadata"]["deny_codes"] == ["IDENTITY-INVALID"]
    assert r.tool.refused_without_a_decision(unsigned) == "the button was clicked before the request was signed"
    other = Account.create()
    foreign = click(lambda typed: other.sign_typed_data(full_message=typed).signature.to_0x_hex())
    assert foreign["result"] == "DENIED" and foreign["event_id"] != unsigned["event_id"]
    assert foreign["metadata"]["deny_codes"] == ["IDENTITY-INVALID"] and r.tool.refused_without_a_decision(foreign) is None

    def request_while(error):
        def broken(statement):
            raise error
        monkeypatch.setattr(bc, "prove_statement", broken)
        run.screens.request(consent_id, clinician, ["Observation"])
        return row()
    monkeypatch.setattr(run.screens, "sign", run.sign_for)
    outage = request_while(ConnectionError("HTTPSConnectionPool(host='node.example', port=443): Read timed out. (read timeout=10)"))
    assert outage["metadata"]["deny_codes"] == ["PROOF-FAILED"]
    assert r.tool.refused_without_a_decision(outage).startswith("the node did not answer or answered with an error (HTTPSConnectionPool")
    wrong = request_while(RuntimeError("the trees built from the events of the contract do not give its roots"))
    assert wrong["metadata"]["deny_codes"] == ["PROOF-FAILED"] and r.tool.refused_without_a_decision(wrong) is None


def test_a_mint_that_ended_with_the_application_is_anchored_from_the_guardian_screen(rehearsal, monkeypatch):
    """The application stopped after it recorded MINT_SBT and before the receipt: no ONCHAIN_MINT row ever comes. The tool
    clicks "Anchor on <network> now" on the Guardian screen once, the chain is asked for the token first, and it is minted."""
    r, run = rehearsal, rehearsal.run
    from services import anchor_service
    run.state["stages"]["1"], run.current = {"started": "rehearsal"}, "S5-01"
    run.issue_credentials()
    run.create("K22")
    run.approve("K22", "did:parent:A")
    submit = anchor_service.anchor_async
    monkeypatch.setattr(anchor_service, "anchor_async", lambda consent, audit_db, consent_db: {"status": "running"})     # its job ends with it
    run.approve("K22", "did:parent:B")
    monkeypatch.setattr(anchor_service, "anchor_async", submit)
    assert run.rows(run.cid("K22"), "MINT_SBT") and not run.rows(run.cid("K22"), "ONCHAIN_MINT")
    monkeypatch.setattr(r.tool, "MINT_WAIT", 0, raising=False)
    wait = run.wait
    monkeypatch.setattr(run, "wait", lambda what, read, seconds=300: wait(what, read, min(seconds, 60)))
    assert run.anchored("K22")["result"] == "SUCCESS"
    actions = [e["action"] for e in run.rows(run.cid("K22")) if e["action"] in ("MINT_SBT", "ONCHAIN_LOOKUP", "ONCHAIN_MINT")]
    assert actions == ["MINT_SBT", "ONCHAIN_LOOKUP", "ONCHAIN_MINT"] and run.token.consent_count() == 1
    assert "the anchoring was submitted again on the Guardian screen" in run.state["results"]["S5-01"]["notes"][0]


def test_the_run_never_lets_a_test_wallet_sign_for_a_metamask_account(rehearsal, tmp_path):
    """Decision D4: outside a rehearsal the parties of Layan's case sign by hand in MetaMask. The tool holds no wallet of
    theirs, its signing callback signs nothing for them, and an approval of Mr Faisal is a step by hand: the tool says
    which account to use and waits until the application has recorded the approval. A rehearsal and the run never
    share a folder."""
    tool, about = rehearsal.tool, rehearsal.about
    from eth_account import Account
    from services import identity_service as ids
    accounts = {name: Account.create() for name in ("Faisal", "Huda", "Uncle", "Mitchell", "Registrar")}
    listed = json.loads(json.dumps(about))
    for name, account in accounts.items():                             # MetaMask accounts of this test, by public address
        listed["identities"][name]["address"] = account.address
    said, real = [], tool.Run(str(tmp_path / "run"), listed, [], say=lambda line: said.append(line))
    real.parties.load()
    assert real.parties.rehearsal is False and real.parties.by_hand("Faisal") and real.parties.account("Faisal") is None
    assert "Refusals" not in real.parties.accounts and real.parties.refusals_address == about["accounts"]["Refusals"]["address"]
    assert real.parties.missing_did_keys() == ["Faisal", "Huda", "Uncle", "Mitchell", "Registrar"]
    with pytest.raises(ValueError):                                     # a did:key that is not of the account's key is refused
        real.parties.set_did_key("Faisal", tool.did_key_of(accounts["Huda"]))
    faisal = real.parties.set_did_key("Faisal", tool.did_key_of(accounts["Faisal"]))
    real.chain_id = ids.CHAIN_ID
    typed = ids.approval_typed_data(faisal, "c-1", 7)
    assert real.sign_for(typed) is None                                 # the tool signs nothing for a MetaMask account
    with pytest.raises(tool.Stop):                                      # a rehearsal is never continued as the run, or back
        tool.Run(str(tmp_path / "run"), listed, [], rehearsal=True).parties.load()
    with pytest.raises(tool.Stop):
        tool.Run(str(rehearsal.out), listed, []).parties.load()
    real.save()
    with pytest.raises(tool.Stop):                                      # the state of the run says so as well
        tool.Run(str(tmp_path / "run"), listed, [], rehearsal=True)
    # the approval of Mr Faisal is made by hand: the tool shows the screen, says which account to use, and waits
    ledger = []
    real.state["consents"]["L"] = "c-1"
    real.url, real.current = "http://127.0.0.1:8501", "CS-02"
    viewed = []
    real.screens = SimpleNamespace(view_guardian=lambda consent_id, did, shot=None: viewed.append((consent_id, did, shot)),
                                   approve=lambda *a, **kw: pytest.fail("the tool must not approve for a MetaMask account"))
    real.rows = lambda consent_id, action=None, result=None: [e for e in ledger if (action is None or e["action"] == action)
                                                             and (result is None or e["result"] == result)]

    def by_hand(what, done, seconds):                                   # Yasir approves in MetaMask: the application records it
        ledger.append({"action": "SIGN_CONSENT", "result": "SUCCESS", "actor_did": faisal, "consent_id": "c-1"})
        return done()
    real.wait = by_hand
    real.approve("L", "Faisal", "CS-02_01_guardian_faisal_1of2", shot_request="CS-02_00_guardian_faisal_signing_request")
    assert [v[2] for v in viewed] == ["CS-02_00_guardian_faisal_signing_request", "CS-02_01_guardian_faisal_1of2"]
    assert said[0].startswith(f"    BY HAND, with the MetaMask account Faisal ({accounts['Faisal'].address}): approve the consent L")
    assert any(faisal in line and "Sign the approval with wallet" in line for line in said)
    assert real.state["hand_steps"][0]["party"] == "Faisal" and real.state["hand_steps"][0]["recorded_at"]


def test_closing_runs_the_verification_with_its_json_in_the_evidence_and_no_key(rehearsal, monkeypatch):
    """The closing run of tools/verify_poc.py writes its JSON into verification/ (--json), in a process that holds no key
    and reads the database of the run with the run's CHAIN_ID; a failed check of the closing fails the start."""
    tool, run = rehearsal.tool, rehearsal.run
    monkeypatch.setenv(tool.REFUSALS_ENV, "0x" + "77" * 32)
    seen = {}

    def child(args, cwd=None, env=None, **options):
        seen.update(args=list(args), env=dict(env))
        return SimpleNamespace(returncode=0, stdout="RESULT: ALL CHECKS PASSED\n", stderr="")
    monkeypatch.setattr(tool.subprocess, "run", child)
    code, text = run.verify_poc()
    assert code == 0 and seen["args"][-2:] == ["--json", str(rehearsal.out / "verification" / "verify_poc.json")]
    assert seen["env"]["HALAH_DB_PATH"] == run.db and seen["env"]["CHAIN_ID"] == str(rehearsal.chain.chain_id)
    assert "PRIVATE_KEY" not in seen["env"] and tool.REFUSALS_ENV not in seen["env"]
    run.state["closing_checks"] = {"every token was checked at its mint": {"passed": False, "detail": "failed: K22"}}
    said = []
    counts = {"PASS": 1, "FAIL": 0, "ERROR": 0, "NOT RUN": 0}
    run.state["tests"] = "1 passed in 1.00s | 1 s"
    assert tool.end_of_run(run, counts, 1, closing=True, say=said.append) == 1
    assert "FAILED: every token was checked at its mint: failed: K22" in said
    assert any(line.startswith("This was a rehearsal on a local test chain") for line in said)


def test_a_token_is_never_checked_at_its_mint_without_its_receipt(rehearsal, monkeypatch):
    """Decision D25 and K_token_not_in_E: the check of a token at its mint compares the mint receipt with its
    ONCHAIN_MINT row. A receipt that the node gives after a few attempts is read and the check runs with it; a row that
    names no transaction (a row written from the chain after ONCHAIN_LOOKUP FOUND) or a receipt that cannot be read is a
    failed check of the token, never a check from the record alone, and the closing check of the mints then fails."""
    r, run, out = rehearsal, rehearsal.run, rehearsal.out
    monkeypatch.setattr(r.tool, "RECEIPT_WAITS", (0, 0, 0))
    run.state["stages"]["1"] = {"started": "rehearsal"}
    run.issue_credentials()
    _part(r, "S5-01", "creation and the first approval")
    _part(r, "S5-12", "")
    _part(r, "S5-01", "the mint and the token")
    cid = run.cid("K22")
    row = run.rows(cid, "ONCHAIN_MINT", "SUCCESS")[-1]
    assert run.state["mints"][cid]["verified"] is True and run.state["mints"][cid]["receipt_read"] is True
    eth = run.w3.eth
    real = eth.get_transaction_receipt
    asked = []

    def late(tx_hash):                                                 # a node that answers at the third attempt
        asked.append(tx_hash)
        if len(asked) < 3:
            raise RuntimeError("the node did not answer")
        return real(tx_hash)
    monkeypatch.setattr(eth, "get_transaction_receipt", late)
    del run.state["mints"][cid]
    known = run.mint_done("K22", cid, row)
    assert len(asked) == 3 and known["verified"] is True and known["receipt_read"] is True and known["gas_used"] > 0
    # a row that names no transaction: the mint is not compared with its row, and the token fails its check
    found = dict(row, tx_hash=None, block_number=row["block_number"] + 999, metadata=dict(row["metadata"], reconciled_from_chain=True))
    assert run.mint_receipt(found) == (None, "the ONCHAIN_MINT row names no transaction (a row written from the chain "
                                             "after ONCHAIN_LOOKUP FOUND)")
    known = run.mint_done("K22", cid, found)
    assert known["verified"] is False and known["receipt_read"] is False
    # a receipt that the node never gives: the same
    monkeypatch.setattr(eth, "get_transaction_receipt", lambda tx_hash: (_ for _ in ()).throw(RuntimeError("the node did not answer")))
    del run.state["mints"][cid]
    known = run.mint_done("K22", cid, row)
    assert known["verified"] is False and known["gas_used"] is None
    assert known["receipt_not_read_because"] == f"the receipt of {row['tx_hash']} could not be read in 3 attempts (the node did not answer)"
    text = (out / "verification" / "tokens" / f"{known['file']}.txt").read_text()
    summary = _json(out / "verification" / "tokens" / f"{known['file']}.json")
    assert f"  [XX] Consent {cid}: the receipt of the ONCHAIN_MINT row could not be read: " in text
    assert "c recomputed" not in text and "[OK]" not in text and text.rstrip().endswith("RESULT: SOME CHECKS FAILED")
    assert summary["passed"] is False and summary["token"]["status"] == "FAILED" and summary["token"]["recomputed"] is None
    assert summary["token"]["mint"] == {"tx_hash": row["tx_hash"], "found": False, "to": None, "block": None, "status": None,
                                        "ledger_block": row["block_number"], "ok": False}
    assert [m["verified"] for m in _json(out / "chain" / "mints.json")] == [False]
    assert run.state["observed"]["S5-01"]["checks"][
        "the token of K22 passes the check at its mint (c recomputed from the opening held in E)"] is False
    # the closing check of the mints fails, and names the token
    monkeypatch.setattr(eth, "get_transaction_receipt", real)
    receipts = run.export_chain(run.export_ledger())
    run.state["closing_checks"] = {}
    run.check_mints(receipts)
    check = run.state["closing_checks"]["every token was checked at its mint"]
    assert check["passed"] is False and "failed: K22 (the receipt of its mint was not read)" in check["detail"]


def test_a_refused_transaction_is_sent_after_a_revert_only_and_never_twice(rehearsal, monkeypatch):
    """Decision D20: a transaction of the Refusals account is sent only when the contract reverted the same call, and
    it is kept with its hash before it goes to the node, so that an attempt that breaks off between the send and the
    receipt never makes a second one: the next attempt sends the same signed transaction and reads its receipt."""
    run, w3 = rehearsal.run, rehearsal.chain.w3
    run.current = "S5-08"
    account = run.refusals
    function = run.token.contract.functions.mintConsent(account.address, 4242)
    first = w3.eth.get_transaction_count(account.address)

    class Unanswered:                                                  # a call that fails for another cause than a revert
        fn_name, address = "mintConsent", function.address

        def call(self, *args, **kwargs):
            raise ConnectionError("the node did not answer")
    with pytest.raises(RuntimeError, match="did not answer with a revert, and nothing was sent"):
        run.refused("mintConsent by the Refusals account", Unanswered())
    assert run.state["refusals"] == [] and w3.eth.get_transaction_count(account.address) == first
    # the connection is lost as the transaction goes to the node: it is kept with its hash all the same
    send = w3.eth.send_raw_transaction
    monkeypatch.setattr(w3.eth, "send_raw_transaction", lambda raw: (_ for _ in ()).throw(ConnectionError("the connection was lost")))
    with pytest.raises(ConnectionError):
        run.refused("mintConsent by the Refusals account", function)
    (kept,) = run.state["refusals"]
    assert (kept["sent"], kept["status"], kept["nonce"], kept["call_refused"]) == (True, None, first, True)
    assert kept["tx_hash"].startswith("0x") and run.refusal_outcome(kept) == "SENT, ITS RECEIPT NOT READ"
    signed = kept["signed_transaction"]
    assert w3.eth.get_transaction_count(account.address) == first
    # the next attempt sends the same signed transaction, not another one
    monkeypatch.setattr(w3.eth, "send_raw_transaction", send)
    entry = run.refused("mintConsent by the Refusals account", function)
    assert entry is kept and entry["status"] == 0 and "signed_transaction" not in entry and run.refusal_outcome(entry) == "REFUSED"
    assert w3.eth.get_transaction_count(account.address) == first + 1
    receipt = w3.eth.get_transaction_receipt(entry["tx_hash"])
    assert receipt["status"] == 0 and entry["reason"] == entry["reason_at_block"] == "Ownable: caller is not the owner"
    # an attempt that broke off after the node had taken it: the node holds it already, and nothing new is sent
    entry.update(status=None, signed_transaction=signed)
    again = run.refused("mintConsent by the Refusals account", function)
    assert again is kept and again["status"] == 0 and w3.eth.get_transaction_count(account.address) == first + 1
    assert len(run.state["refusals"]) == 1 and _json(rehearsal.out / "chain" / "refusals.json")[0]["tx_hash"] == entry["tx_hash"]
    assert "signed_transaction" not in _json(rehearsal.out / "chain" / "refusals.json")[0]


def test_a_refusal_whose_send_failed_never_shares_its_nonce_with_the_next_one(rehearsal, monkeypatch):
    """Decision D20, two refusals in one start: the send of S5-08 fails before the node takes it, and S5-09 follows.
    Nothing is signed for S5-09 while the transaction of S5-08 is kept without its receipt, so the two never hold the
    same nonce; S5-08 run again sends its kept transaction, and S5-09 then follows at the next nonce. Each scenario
    has exactly one mined transaction of status 0, and chain/refusals.json never holds a signed transaction."""
    r, run, w3 = rehearsal, rehearsal.run, rehearsal.chain.w3
    account, written = run.refusals, rehearsal.out / "chain" / "refusals.json"
    first = w3.eth.get_transaction_count(account.address)
    mint = run.token.contract.functions.mintConsent(account.address, 4242)
    other = run.token.contract.functions.mintConsent(account.address, 4343)
    send = w3.eth.send_raw_transaction
    monkeypatch.setattr(w3.eth, "send_raw_transaction", lambda raw: (_ for _ in ()).throw(ConnectionError("the connection was lost")))
    run.current = "S5-08"
    with pytest.raises(ConnectionError):
        run.refused("mintConsent by the Refusals account", mint)       # breaks off before the node took it
    monkeypatch.setattr(w3.eth, "send_raw_transaction", send)
    (pending,) = run.state["refusals"]
    run.current = "S5-09"                                              # the run goes on with the next scenario
    with pytest.raises(RuntimeError, match=f"was not signed, and nothing was sent: the transaction {pending['tx_hash']} of S5-08"):
        run.refused("another refused transaction", other)
    assert run.state["refusals"] == [pending] and w3.eth.get_transaction_count(account.address, "pending") == first
    # the next start: S5-08 first, with its kept transaction, then S5-09 at the next nonce
    run.current = "S5-08"
    one = run.refused("mintConsent by the Refusals account", mint)
    run.current = "S5-09"
    two = run.refused("another refused transaction", other)
    assert one is pending and [run.refusal_outcome(e) for e in (one, two)] == ["REFUSED", "REFUSED"]
    assert (one["nonce"], two["nonce"]) == (first, first + 1) and one["tx_hash"] != two["tx_hash"]
    assert w3.eth.get_transaction_count(account.address) == first + 2
    assert [w3.eth.get_transaction_receipt(e["tx_hash"])["status"] for e in (one, two)] == [0, 0]
    kept = _json(written)
    assert [(e["scenario"], e["status"], e["tx_hash"]) for e in kept] == [("S5-08", 0, one["tx_hash"]), ("S5-09", 0, two["tx_hash"])]
    assert "signed_transaction" not in written.read_text() and "dropped_tx_hash" not in written.read_text()


def test_a_kept_refusal_whose_nonce_was_used_is_dropped_and_signed_again(rehearsal, monkeypatch):
    """Decision D20, a state that an earlier build could leave: S5-08 kept a signed transaction that never reached the
    node, and S5-09 was mined with the same nonce. The kept transaction can never be mined. S5-08 run again finds no
    receipt, the nonce used and no block that holds the transaction, records it as dropped with its hash and the cause
    (no receipt found in DROPPED_WAIT seconds), and signs a new one at the nonce of the account, whose record then holds
    the values of the call signed then: one mined transaction of status 0 per scenario, distinct nonces, both REFUSED. An
    error of a send that is not the node saying it holds the transaction stops the attempt, also on a later one."""
    r, run, w3 = rehearsal, rehearsal.run, rehearsal.chain.w3
    monkeypatch.setattr(r.tool, "DROPPED_WAIT", 1)
    account, written = run.refusals, rehearsal.out / "chain" / "refusals.json"
    first = w3.eth.get_transaction_count(account.address)
    mint = run.token.contract.functions.mintConsent(account.address, 4242)
    other = run.token.contract.functions.mintConsent(account.address, 4343)
    send = w3.eth.send_raw_transaction
    lost = lambda raw: (_ for _ in ()).throw(ConnectionError("the connection was lost"))
    monkeypatch.setattr(w3.eth, "send_raw_transaction", lost)
    run.current = "S5-08"
    with pytest.raises(ConnectionError):
        run.refused("mintConsent by the Refusals account", mint, public_signals={"t": "1"})
    (pending,) = run.state["refusals"]
    with pytest.raises(ConnectionError):                               # a later attempt: the same error is not accepted
        run.refused("mintConsent by the Refusals account", mint, public_signals={"t": "2"})
    assert pending["public_signals"] == {"t": "1"}
    assert run.state["refusals"] == [pending] and pending["status"] is None and pending["signed_transaction"]
    monkeypatch.setattr(w3.eth, "send_raw_transaction", send)
    # the other refusal mined at the same nonce, as before the check of sign_refusal: its record is put aside for it
    lost_hash, lost_signed = pending["tx_hash"], pending.pop("signed_transaction")
    run.current = "S5-09"
    two = run.refused("another refused transaction", other)
    pending["signed_transaction"] = lost_signed
    assert two["status"] == 0 and two["nonce"] == pending["nonce"] == first
    run.write_refusals()                                               # the pending record is written without it
    assert "signed_transaction" not in written.read_text() and [e["status"] for e in _json(written)] == [None, 0]
    # S5-08 again: no receipt and the nonce used, so it is dropped and a new one is signed, once
    run.current = "S5-08"
    one = run.refused("mintConsent by the Refusals account", mint, public_signals={"t": "3"})
    assert one["public_signals"] == {"t": "3"}                        # the values of the call that was signed again
    assert one is pending and one["dropped_tx_hash"] == lost_hash and one["dropped_because"] == (
        f"the nonce {first} of the account is used, the node names no block that holds the transaction, and no receipt found in 1 s")
    assert one["tx_hash"] != lost_hash and (one["nonce"], one["status"], run.refusal_outcome(one)) == (first + 1, 0, "REFUSED")
    assert run.refusal_outcome(two) == "REFUSED" and w3.eth.get_transaction_count(account.address) == first + 2
    assert [w3.eth.get_transaction_receipt(e["tx_hash"])["status"] for e in (one, two)] == [0, 0]
    with pytest.raises(Exception):
        w3.eth.get_transaction_receipt(lost_hash)                      # the dropped one was never mined
    # and a further attempt sends nothing, and its record keeps the values of the transaction it holds
    again = run.refused("mintConsent by the Refusals account", mint, public_signals={"t": "4"})
    assert again is one and again["public_signals"] == {"t": "3"}
    assert w3.eth.get_transaction_count(account.address) == first + 2 and len(run.state["refusals"]) == 2
    kept = _json(written)
    assert sorted((e["scenario"], e["status"], e["nonce"]) for e in kept) == [("S5-08", 0, first + 1), ("S5-09", 0, first)]
    assert "signed_transaction" not in written.read_text()
    assert [remark for remark in run.state["results"]["S5-08"]["notes"] if "dropped" in remark] == [
        f"the transaction {lost_hash} of 'mintConsent by the Refusals account' was recorded as dropped ({one['dropped_because']}); "
        "a new one is signed"]


def test_a_kept_refusal_whose_receipt_comes_late_from_a_block_is_never_dropped(rehearsal, monkeypatch):
    """Decision D20: the node took the transaction of S5-08 and mined it, and the attempt broke off before its receipt
    was read. The next attempt finds no receipt at first, the nonce used, and no receipt within DROPPED_WAIT seconds,
    but the node names the block that holds the transaction: it is mined, so its receipt is waited for and read, and
    the transaction is never recorded as dropped. No second transaction is signed."""
    from web3.exceptions import TimeExhausted, TransactionNotFound
    r, run, w3 = rehearsal, rehearsal.run, rehearsal.chain.w3
    account = run.refusals
    first = w3.eth.get_transaction_count(account.address)
    mint = run.token.contract.functions.mintConsent(account.address, 4242)
    send = w3.eth.send_raw_transaction

    def taken_then_lost(raw):                                         # the node takes it, and the answer is lost
        send(raw)
        raise ConnectionError("the connection was lost")
    monkeypatch.setattr(w3.eth, "send_raw_transaction", taken_then_lost)
    run.current = "S5-08"
    with pytest.raises(ConnectionError):
        run.refused("mintConsent by the Refusals account", mint)
    monkeypatch.setattr(w3.eth, "send_raw_transaction", send)
    (kept,) = run.state["refusals"]
    assert kept["status"] is None and w3.eth.get_transaction_count(account.address) == first + 1      # mined already
    receipt, wait = w3.eth.get_transaction_receipt, w3.eth.wait_for_transaction_receipt
    late = {"lookups": 0, "waits": 0}

    def no_receipt_yet(tx_hash):                                      # the node does not give the receipt at first
        late["lookups"] += 1
        raise TransactionNotFound("not found")

    def wait_late(tx_hash, timeout=120, poll_latency=0.1):
        late["waits"] += 1
        if late["waits"] == 1:                                        # the first wait, DROPPED_WAIT seconds, finds none
            raise TimeExhausted("no receipt")
        return receipt(tx_hash)
    monkeypatch.setattr(w3.eth, "get_transaction_receipt", no_receipt_yet)
    monkeypatch.setattr(w3.eth, "wait_for_transaction_receipt", wait_late)
    again = run.refused("mintConsent by the Refusals account", mint)
    assert again is kept and late == {"lookups": 1, "waits": 2}
    assert (again["status"], run.refusal_outcome(again), again["nonce"]) == (0, "REFUSED", first)
    assert "dropped_tx_hash" not in again and "dropped_because" not in again and "signed_transaction" not in again
    assert w3.eth.get_transaction_count(account.address) == first + 1 and len(run.state["refusals"]) == 1
    assert receipt(again["tx_hash"])["status"] == 0


def test_a_call_refused_for_another_reason_than_the_one_expected_is_not_sent(rehearsal):
    """Decision D20: with the reason the scenario expects (`expect`), a call that the contract refuses for another reason
    is not signed and not sent, and the part fails with that reason: nothing is kept in the state of the run, the
    account sends nothing and chain/refusals.json holds nothing. The same call with the reason it gives is sent."""
    r, run, w3 = rehearsal, rehearsal.run, rehearsal.chain.w3
    account = run.refusals
    first = w3.eth.get_transaction_count(account.address)
    mint = run.token.contract.functions.mintConsent(account.address, 4242)
    run.current = "S5-08"
    with pytest.raises(RuntimeError) as failed:
        run.refused("mintConsent by the Refusals account", mint, expect="tag already seen")
    assert str(failed.value) == "refused for another reason: Ownable: caller is not the owner, not sent"
    assert run.state["refusals"] == [] and w3.eth.get_transaction_count(account.address, "pending") == first
    assert not (rehearsal.out / "chain" / "refusals.json").exists()
    entry = run.refused("mintConsent by the Refusals account", mint, gas=r.tool.VERIFY_REFUSAL_GAS,
                        expect="Ownable: caller is not the owner")
    assert (entry["status"], entry["reason"], entry["reason_at_block"]) == (0, "Ownable: caller is not the owner",
                                                                            "Ownable: caller is not the owner")
    assert entry["gas_limit"] == w3.eth.get_transaction(entry["tx_hash"])["gas"] == r.tool.VERIFY_REFUSAL_GAS


def test_stage_1_starts_again_after_s5_11_broke_off_past_its_revocation(rehearsal):
    """S5-11 marks the revocation of guardian D's credential in the state of the run before the issuer revokes it, so a
    later start of stage 1 accepts that one credential as not valid, also when S5-11 broke off before its end; without
    the mark a revoked credential of the run stops stage 1."""
    from services import credential_status
    r, run = rehearsal, rehearsal.run
    run.state["stages"]["1"] = {"started": "rehearsal"}
    run.issue_credentials()
    revoked = run.did("did:parent:D")
    credential_status.revoke_credential(revoked)
    with pytest.raises(r.tool.Stop, match="No valid credential of the run for did:parent:D"):
        run.issue_credentials()
    run.state["kept"][r.tool.S5_11_REVOKED] = revoked                  # what s5_11 keeps before it revokes
    run.issue_credentials()
    assert "S5-11:" not in run.state["done"]
