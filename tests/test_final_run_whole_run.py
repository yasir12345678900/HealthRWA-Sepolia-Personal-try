"""A rehearsal of the whole final run (tools/final_run.py) on the in-memory chain: stages 1, 2 and 3 and the closing
evidence without the test suite (close(with_tests=False)), through the running application (app.py, with Streamlit's
test runner in place of the browser), in rehearsal mode (decision D4): test wallets of the tool sign in place of the
MetaMask accounts of Layan's case and of the Refusals account. ConsentDecisionVerifier is wired to the Groth16 verifier
generated from the key of zk/build (tests/generated_verifier.py), so the proofs that the application makes on that key
are verified on chain. The time of the chain is moved by the tool, as it moves the time of a local test chain: the
in-memory chain answers evm_increaseTime as such a chain does, by moving the time of its next block without mining one.

What it shows:
  - every scenario of the list ends with its expected outcome (PASS), but S6-24, which runs in the test suite and is
    NOT RUN at a closing without the suite; the request of S6-08 inside the window of KEXP is made, unless the time of
    the chain has come too near the end of the window, which the scenario then states;
  - the eleven refused transactions of the Refusals account are mined with status 0 (decision D20);
  - the closing writes the request path (chain/request_path.json and .csv) and the linkage (linkage_rate.json), and
    every check of the closing passes;
  - README.md of the folder names the build without 'with changes in the working tree' when the working tree of the
    build is clean: the build is read from a temporary repository, never from the repository the suite runs in.

The independent verification of CS-13 (tools/verify_poc.py) runs in a process of its own in the run, which cannot reach
the in-memory chain: here tools/verify_poc.main runs in this process, with read-only clients of the in-memory chain and
the database of the run, and writes its text and its JSON where the closing writes them. The test suite is not run.

The chain is an in-memory EVM (no network, no Sepolia). The owner key is derived from a label in this file: it is a test
key and holds nothing. Without the decision circuit of zk/build, Node, snarkjs or solc 0.8.24 in zk/node_modules,
eth-tester or Streamlit's test runner the test is skipped, with the reason."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import threading
from types import SimpleNamespace

import pytest

import test_final_run_chapter5 as chapter5
from test_final_run_chapter5 import base, chain, gate, rehearsal      # the fixtures of its run, which needs no circuit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_KEY_LABEL = "halah final run whole rehearsal owner"      # the owner key is derived from this label (not a secret)
NOT_REQUESTED_INSIDE = "not requested: the window was too near its end"     # what S6-08 notes when its time has passed


# ---- the screens, driven by Streamlit's test runner -------------------------------------------------------------------

class _Text:
    """The place of a text on the last page drawn, for tools/final_run.Run.cs_13: it must be on the page."""

    def __init__(self, screens, text):
        self.screens, self.text = screens, text

    def scroll_into_view_if_needed(self):
        if self.text not in self.screens.page_text():
            raise RuntimeError(f"the page shows no text '{self.text}'")


class _WholeRunScreens(chapter5._AppScreens):
    """The actions of tools/final_run_screens.Screens that the whole run makes, on the running application with
    Streamlit's test runner (those of the Chapter 5 rehearsal, and the revocations, the take-over, the attestation, the
    withdrawal notices and the Auditor screen). Each action opens a new session, as a newly loaded page does, and the
    signing steps of the action only are signed by the wallet that the run hands in `sign`."""

    def __init__(self, app_test, folder, sign, gate):
        super().__init__(app_test, folder, sign, gate)
        self.p = SimpleNamespace(screenshot=lambda **kw: None, get_by_text=lambda text, exact=True: _Text(self, text))

    def page_text(self):
        at = self.last
        return " ".join(str(e.value) for kind in ("header", "subheader", "markdown", "caption", "success", "info", "warning",
                                                   "error") for e in getattr(at, kind))

    def click(self, at, label=None, key=None):
        buttons = [b for b in at.button if (label is None or b.label == label) and (key is None or b.key == key)]
        if len(buttons) != 1:
            raise RuntimeError(f"{len(buttons)} buttons {label or key} on the page, one was expected")
        buttons[0].click().run()
        assert not at.exception, at.exception

    # ---- Patient screen
    def my_consents(self, patient, shot=None):
        at = self.page("Patient")
        self.field(at, "Patient DID (Identity Pointer)", "selectbox").set_value(patient).run()
        self.shot(shot)
        return at

    def patient_revoke(self, patient, consent_id, shot_before=None, shot_after=None):
        self.actions.append("patient revoke")
        at = self.my_consents(patient, shot_before)
        self.sign_steps(at, "Revocation", consentId=consent_id, revoker=patient)
        self.click(at, key=f"rv_{consent_id}")
        self.shot(shot_after)

    def take_over(self, patient, shot_before=None, shot_after=None):
        self.actions.append("take over")
        at = self.my_consents(patient, shot_before)
        self.sign_steps(at, "Approval", guardian=patient)            # the patient signs the re-issued consent over its c
        self.click(at, label="Take over this consent (age of majority)")
        self.shot(shot_after)

    # ---- Guardian screen
    def guardian_revoke(self, consent_id, guardian, shot=None):
        self.actions.append("guardian revoke")
        at = self.guardian(consent_id, guardian)
        self.sign_steps(at, "Revocation", consentId=consent_id, revoker=guardian)
        self.click(at, label="Revoke Consent (as guardian)")
        self.shot(shot)

    # ---- Clinician screen
    def attest(self, consent_id, clinician, shot=None):
        self.actions.append("attest")
        at = self.clinician(consent_id, clinician)
        self.sign_steps(at, "Attestation", consentId=consent_id, attester=clinician)
        self.click(at, label=f"Attest this event as {clinician}")
        self.shot(shot)

    def notices(self, consent_id, clinician, shot=None):
        at = self.clinician(consent_id, clinician)
        if not [e for e in at.expander if e.label.startswith("Withdrawal notices for this clinician")]:
            raise RuntimeError("the Clinician screen shows no withdrawal notices for " + clinician)
        self.shot(shot)

    # ---- Auditor screen
    def audit(self, consent_id, shot=None):
        at = self.page("Auditor")
        self.field(at, "Select Consent to Audit", "selectbox").set_value(consent_id).run()
        self.shot(shot)


# ---- the chain, the application and the run ---------------------------------------------------------------------------

def _clean_build_root(folder):
    """A repository of its own with one committed file and one untracked file (as the evidence folder of a run is): its
    working tree has no change to a tracked file."""
    if shutil.which("git") is None:
        pytest.skip("git is not installed: the build of the run is read with git")
    folder.mkdir()
    (folder / "app.py").write_text("# the build of the rehearsal\n")
    git = ["git", "-C", str(folder), "-c", "user.name=rehearsal", "-c", "user.email=rehearsal@example.invalid",
           "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["add", "app.py"], ["commit", "-q", "-m", "the build of the rehearsal"]):
        subprocess.run(git + args, check=True, capture_output=True)
    (folder / "evidence").mkdir()
    (folder / "evidence" / "README.md").write_text("untracked\n")
    return folder


@pytest.fixture()
def whole(tmp_path, monkeypatch):
    """The whole run of the tool in rehearsal mode on the in-memory chain: the Groth16 verifier generated from the key of
    zk/build, PoseidonT3, ConsentSBTv4 and ConsentDecisionVerifier wired to that verifier, deployed from a test key; the
    application in on-chain mode against them, with the stores of the run in its folder (the database, the vault, the
    key store, the credential store and the status list), holding in memory the consents and the ledger of that
    database only, as the application of the run starts; the mint of the background job held back while the request of
    S5-12 is prepared (the gate); and the build of the run read from a temporary repository."""
    import generated_verifier
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    try:
        from streamlit.testing.v1 import AppTest
    except Exception:
        pytest.skip("streamlit testing API not available")
    (tmp_path / "generated_verifier").mkdir()
    generated = generated_verifier.generate(tmp_path / "generated_verifier")
    from web3 import Web3, EthereumTesterProvider
    from blockchain import contract_v4 as v4, onchain_ui
    from database import audit_db, consent_db
    from services import blockchain_service as bc, data_vault, identity_service as ids, key_store
    from tools import final_run as tool

    # the chain: an in-memory EVM, the owner key funded, the four contracts deployed
    w3 = Web3(EthereumTesterProvider())
    tester = w3.provider.ethereum_tester
    key = Web3.keccak(text=TEST_KEY_LABEL)
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": w3.eth.account.from_key(key).address, "value": 10 ** 20,
                             "gas": 21000})
    groth16 = w3.eth.get_transaction_receipt(w3.eth.contract(abi=generated["abi"], bytecode=generated["bytecode"]).constructor()
                                             .transact({"from": w3.eth.accounts[0], "gas": 6_000_000})).contractAddress
    poseidon, _ = v4.deploy_contract(w3, key, "PoseidonT3")
    token, _ = v4.deploy_contract(w3, key, "ConsentSBTv4", poseidon)
    verifier, _ = v4.deploy_contract(w3, key, "ConsentDecisionVerifier", groth16, token)
    node = w3.provider.make_request

    def local_chain(method, params):
        """evm_increaseTime as a local test chain answers it: the time of the next block moves, and no block is mined."""
        if method == "evm_increaseTime":
            chain = tester.backend.chain
            chain.header = chain.header.copy(timestamp=chain.header.timestamp + int(params[0]))
            return {"jsonrpc": "2.0", "id": 0, "result": int(params[0])}
        return node(method, params)
    w3.provider.make_request = local_chain

    # the application in on-chain mode against the chain, with the stores of the run in its folder
    out = tmp_path / "rehearsal"
    (out / "app").mkdir(parents=True)
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("CHAIN_ID", str(w3.eth.chain_id))
    monkeypatch.setattr(ids, "CHAIN_ID", w3.eth.chain_id)
    monkeypatch.setattr(ids, "DEMO_KEYS_IN_TESTS", False)
    monkeypatch.setenv("CONTRACT_V4_ADDRESS", token)
    monkeypatch.setenv("VERIFIER_ADDRESS", verifier)
    monkeypatch.setenv("PRIVATE_KEY", Web3.to_hex(key))
    monkeypatch.setattr(bc, "token_client", lambda read_only=False: v4.ConsentContractV4(
        w3=w3, address=token, private_key=None if read_only else key, read_only=read_only))
    monkeypatch.setattr(bc, "verifier_client", lambda read_only=False: v4.DecisionVerifierContract(
        w3=w3, address=verifier, private_key=None if read_only else key, read_only=read_only))
    status = bc.chain_status()
    monkeypatch.setattr(onchain_ui, "_cached_status", lambda: status)
    monkeypatch.setenv("HALAH_DB_PATH", str(out / "app" / "halah_final.db"))
    monkeypatch.setenv("HALAH_STATUS_LIST_PATH", str(out / "app" / "credential_status.json"))
    for name in ("HALAH_VAULT_PATH", "HALAH_KEYSTORE_PATH"):        # the vault and the key store beside the database
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(data_vault, "_default", None)
    monkeypatch.setattr(key_store, "_default", None)
    # the consents and the audit ledger that the application holds in memory, as an application started on the new
    # database of the run holds them: none, and none of the earlier tests of this process
    monkeypatch.setattr(consent_db, "CONSENTS", {})
    monkeypatch.setattr(audit_db, "AUDIT", [])
    monkeypatch.setattr(ids, "CREDENTIALS_PATH", ids.CREDENTIALS_PATH)    # the run sets the store of its own: undone afterwards
    monkeypatch.setenv("HALAH_CREDENTIALS_PATH", ids.CREDENTIALS_PATH)

    # the gate: while it is closed, the mint of the background job waits (S5-12)
    gate, mint = threading.Event(), bc.mint_consent
    gate.set()

    def held(consent):
        gate.wait(120)
        return mint(consent)
    monkeypatch.setattr(bc, "mint_consent", held)

    # the build of the run, read from a temporary repository whose working tree is clean
    build_root, identity = _clean_build_root(tmp_path / "build_root"), tool.build_identity
    monkeypatch.setattr(tool, "build_identity", lambda root=None: identity(str(build_root)))

    about, scenarios = tool.load_scenarios()
    said = []

    def say(line):
        said.append(line)
        print(line)
    run = tool.Run(str(out), about, scenarios, say=say, rehearsal=True)
    run.parties.load()
    run.v4, run.w3 = v4, w3
    run.token = v4.ConsentContractV4(w3=w3, address=token, read_only=True)
    run.verifier = v4.DecisionVerifierContract(w3=w3, address=verifier, read_only=True)
    run.chain_id, run.sepolia, run.network, run.url = w3.eth.chain_id, False, f"chain{w3.eth.chain_id}", "the application of the test"
    run.refusals = run.parties.account("Refusals")
    run.fund(run.refusals.address)
    run.screens = _WholeRunScreens(AppTest, str(out / "screens"), run.sign_for, gate)

    def verify_poc():
        """Run.verify_poc in this process: tools/verify_poc.main on the database of the run (HALAH_DB_PATH) with
        read-only clients of the in-memory chain, its JSON in verification/verify_poc.json and its text, through
        safe_text.redact, in verification/verify_poc.txt."""
        from tools import verify_poc as checker
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            code = checker.main(["--json", run.path("verification", "verify_poc.json")],
                                token=v4.ConsentContractV4(w3=w3, address=token, read_only=True),
                                verifier=v4.DecisionVerifierContract(w3=w3, address=verifier, read_only=True))
        text = tool.redact(printed.getvalue()) + f"\nexit code {code}\n"
        with open(run.path("verification", "verify_poc.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        return code, text
    run.verify_poc = verify_poc
    yield SimpleNamespace(tool=tool, run=run, out=out, said=said, w3=w3, build_root=build_root)
    gate.set()
    for t in threading.enumerate():                                  # no mint of this test is left running
        if t.name.startswith("anchor-"):
            t.join(timeout=60)


def _json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def test_rehearsal_of_the_whole_run_on_the_in_memory_chain(whole):
    r, run, out, tool = whole, whole.run, whole.out, whole.tool
    run.check_build("start of stage 1")                               # as every start of the tool does
    for stage in (1, 2, 3):
        run.run_stage(stage)
    run.close(with_tests=False)
    results = run.state["results"]

    # every scenario passes, but S6-24, which is not run at a closing without the test suite
    other = {sid: (results.get(sid, {}).get("result"), results.get(sid, {}).get("message"), results.get(sid, {}).get("differences"))
             for sid in run.order if results.get(sid, {}).get("result") != tool.PASS}
    assert other == {"S6-24": (tool.NOT_RUN, "the test suite was not run at this closing", None)}, other
    assert all(run.state["stages"][str(n)].get("ended") for n in (1, 2, 3)) and run.state["closed"] is True
    # the request of S6-08 inside the window of KEXP is made, unless the time of the chain has come too near its end
    inside = results["S6-08"]["observed"]["inside_the_window"]
    assert inside in ("GRANTED", NOT_REQUESTED_INSIDE), inside

    # the eleven refused transactions of the Refusals account, mined with status 0 (decision D20)
    refusals = _json(out / "chain" / "refusals.json")
    assert len(refusals) == len(tool.REFUSALS_SENT) == 11
    assert sorted(x["gas_limit"] for x in refusals) == sorted(tool.REFUSALS_SENT)
    for x in refusals:
        receipt = r.w3.eth.get_transaction_receipt(x["tx_hash"])
        assert (receipt["status"], x["status"]) == (0, 0) and receipt["from"] == run.refusals.address
        assert x["reason_at_block"] == x["reason"] and x["gas_limit"] == r.w3.eth.get_transaction(x["tx_hash"])["gas"]

    # the request path and the linkage are written at the closing: one row of the request path for each granted request
    # with its proof, eight in the run (decision D22), seven when the request of S6-08 inside the window was not made
    path = _json(out / "chain" / "request_path.json")
    granted = [e for e in run.ledger() if e["action"] == "DATA_ACCESS" and e["result"] == "GRANTED"
               and ((e.get("metadata") or {}).get("proof_reference") or {}).get("tx_hash")]
    assert len(path["rows"]) == len(granted) == (8 if inside == "GRANTED" else 7) and path["largest_age_of_t_s"] is not None
    assert (out / "chain" / "request_path.csv").exists()
    linkage = _json(out / "linkage_rate.json")
    assert linkage["task_1"]["proofs"] == linkage["task_2"]["proofs"] == len(granted)

    # every check of the closing passed, and every decision was taken at the block timestamp
    checks = run.state["closing_checks"]
    assert set(checks) == {"every token was checked at its mint", "every mint has its submit and confirm times",
                           "submit-to-confirmation times", "linkage measured", "gas of the mints and revokes at depths 16 and 8"}
    assert all(c["passed"] for c in checks.values()), checks
    assert run.state["time_sources"]["other"] == [] and run.state["time_sources"]["rows"] > 0
    assert results["CS-13"]["observed"] == {"outcome": "ALL CHECKS PASSED", "exit_code": 0}

    # README.md names the build of the run, read from a repository whose working tree is clean, without changes in it
    text = (out / "README.md").read_text()
    build = tool.build_identity()
    assert build["working_tree_changed"] is False
    assert f"Build at the first start: {tool.build_words(build)} (the files and their checksums" in text
    assert "with changes in the working tree" not in text
    assert "The files of the build were the same at every start and at the closing." in text


def _at_majority(rehearsal, monkeypatch):
    """The run at S6-13: the consent KTR is issued and its patient has come of age."""
    from database import audit_db, consent_db
    from services import data_vault, key_store
    from streamlit.testing.v1 import AppTest
    r, run, w3 = rehearsal, rehearsal.run, rehearsal.chain.w3
    for name in ("HALAH_VAULT_PATH", "HALAH_KEYSTORE_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(data_vault, "_default", None)
    monkeypatch.setattr(key_store, "_default", None)
    monkeypatch.setattr(consent_db, "CONSENTS", {})
    monkeypatch.setattr(audit_db, "AUDIT", [])
    run.screens = _WholeRunScreens(AppTest, str(rehearsal.out / "screens"), run.sign_for, run.screens.gate)
    run.state["stages"]["1"], run.current = {"started": "rehearsal"}, "S6-11"
    run.issue_credentials()
    run.issue("KTR")
    majority = [t["due"] for t in run.record(run.cid("KTR"))["transitions"]][0]
    seconds = int((r.tool.datetime.fromisoformat(majority) - run.trusted()["time"]).total_seconds()) + 300
    r.chain.tester.time_travel(w3.eth.get_block("latest")["timestamp"] + seconds)
    r.chain.tester.mine_block()
    return r, run


def test_a_take_over_whose_revoke_failed_once_is_completed_by_the_second_click_of_the_application(rehearsal, monkeypatch):
    """S6-13 on the running application, without the circuit: the revoke of the old token meets an error of the node during
    the take-over (REVOKE-PENDING). The tool makes the second click that the Patient screen offers, which needs no signature;
    the old token is then revoked, both rows stay in the ledger, the scenario passes and its remark says what happened."""
    from services import blockchain_service as bc
    r, run = _at_majority(rehearsal, monkeypatch)
    monkeypatch.setattr(r.tool, "MINT_WAIT", 0)                       # the revoke was not sent: the chain will not show it
    revoke, asked = bc.revoke_onchain, []

    def once(consent):
        asked.append(consent.consent_id)
        if len(asked) == 1:
            raise ConnectionError("{'code': -32000, 'message': 'nonce too low: next nonce 9, tx nonce 8'}")
        return revoke(consent)
    monkeypatch.setattr(bc, "revoke_onchain", once)
    run.run_part(2, "S6-13", "", "s6_13")
    result = run.state["results"]["S6-13"]
    assert result["result"] == r.tool.PASS, (result.get("message"), result.get("differences"))
    old = run.cid("KTR")
    assert asked == [old, old] and run.screens.actions.count("take over") == 2
    assert [(e["result"], e["metadata"].get("reason")) for e in run.rows(old, "CAPACITY_TRANSITION")] == [
        ("REVOKE-PENDING", "REVOKE-FAILED"), ("SUCCESS", None)]
    assert [e["result"] for e in run.rows(old, "ONCHAIN_REVOKE")] == ["FAILED", "SUCCESS"]
    assert run.token.check_valid(run.token_of("KTR")) is False and run.token.consent_count() == 2       # no second re-issue
    assert any(note.startswith("the take-over of KTR was left at REVOKE-PENDING (REVOKE-FAILED: ") for note in result["notes"])


def _sent_by_the_owner(r):
    return r.chain.w3.eth.get_transaction_count(r.run.token.contract.functions.owner().call())


def test_a_revoke_that_was_mined_and_whose_receipt_was_lost_is_not_sent_a_second_time(rehearsal, monkeypatch):
    """S6-13 on the running application: the revoke of the old token is mined and its receipt does not come. The second click
    reads the chain first (decision D13), finds the token revoked and completes the transition with that transaction. One
    mint and one revoke were sent, and the scenario passes with its remark."""
    from services import blockchain_service as bc
    r, run = _at_majority(rehearsal, monkeypatch)
    revoke, sent, before = bc.revoke_onchain, [], _sent_by_the_owner(r)

    def lost(consent):
        sent.append(revoke(consent))
        raise RuntimeError(f"Transaction {sent[-1]['tx_hash']} is not in the chain after 240 seconds")
    monkeypatch.setattr(bc, "revoke_onchain", lost)
    run.run_part(2, "S6-13", "", "s6_13")
    result, old = run.state["results"]["S6-13"], run.cid("KTR")
    assert result["result"] == r.tool.PASS, (result.get("message"), result.get("differences"))
    assert len(sent) == 1 and _sent_by_the_owner(r) == before + 2
    assert [e["result"] for e in run.rows(old, "CAPACITY_TRANSITION")] == ["REVOKE-PENDING", "SUCCESS"]
    failed, found = run.rows(old, "ONCHAIN_REVOKE")
    assert (failed["result"], found["result"], found["tx_hash"]) == ("FAILED", "SUCCESS", sent[0]["tx_hash"])
    assert any("is not in the chain after 240 seconds" in n and "it was completed by the second click" in n for n in result["notes"])


def test_a_re_issue_whose_receipt_was_lost_is_found_on_chain_and_minted_once(rehearsal, monkeypatch):
    """S6-13 on the running application: the mint of the re-issue is mined and its receipt does not come. The application
    asks the chain for the token of the commitment (Algorithm 6.3) and completes the take-over with it. One mint and one
    revoke were sent, the token passes the check at its mint, and no token is without a row of the ledger."""
    from services import blockchain_service as bc
    r, run = _at_majority(rehearsal, monkeypatch)
    mint, sent, before = bc.mint_consent_v4, [], _sent_by_the_owner(r)

    def lost(consent):
        sent.append(mint(consent))
        raise RuntimeError("HTTPSConnectionPool: Read timed out.")
    monkeypatch.setattr(bc, "mint_consent_v4", lost)
    run.run_part(2, "S6-13", "", "s6_13")
    result, old = run.state["results"]["S6-13"], run.cid("KTR")
    assert result["result"] == r.tool.PASS, (result.get("message"), result.get("differences"))
    assert len(sent) == 1 and _sent_by_the_owner(r) == before + 2 and run.token.consent_count() == 2
    assert [e["result"] for e in run.rows(old, "CAPACITY_TRANSITION")] == ["SUCCESS"]
    assert [e["result"] for e in run.rows(old, "ONCHAIN_LOOKUP")] == ["FOUND"] and run.tokens_without_a_row(old) == []
    (minted,) = run.rows(run.cid("KTR2"), "ONCHAIN_MINT")
    assert minted["tx_hash"] == sent[0]["tx_hash"] and minted["metadata"]["reconciled_from_chain"] is True
    assert run.token.check_valid(sent[0]["token_id"]) and not run.token.check_valid(run.token_of("KTR"))
    assert not result.get("notes")                                    # nothing to remark: no second mint and no token left over
