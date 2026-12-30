"""The scenarios of Chapter 8 (S8-01 to S8-06) on the finished final run, with one command and one evidence folder.

    python3 -m tools.chapter8_run --check                      makes the checks that need no key and ends. Nothing is sent or written
    python3 -m tools.chapter8_run                              makes what is left of the six scenarios, in their order
    python3 -m tools.chapter8_run --only S8-05,S8-06           makes these alone (they need no private data of the final run)
    python3 -m tools.chapter8_run --final-run <folder> --out <folder>      names the two folders

The scenario list is tools/chapter8_scenarios.json. The command must run on the machine of the final run: the database
(app/) and the test wallets (private/) of that run exist nowhere else.

What is sent. Three transactions: one refused verification from the Refusals account (S8-03), and two roots of the audit
ledger from the anchor account to itself (S8-06). A transaction of S8-03 that is mined only after the time of its proof is
refused for its time and tests nothing: it stays in the evidence, and the next start sends one with a new proof. S8-01,
S8-02 and S8-04 run on the functions of the application with copies of the data, S8-05 only reads the chain. The owner of
the contracts is not used and its key is not asked for.

What is an answer. PASS and FAIL are final. A node that does not answer, or answers too late, says nothing about the
contracts or the application: the scenario is then an ERROR, what was signed is kept, and the same command makes it again.
S8-05 needs a node that holds the old blocks (see tools/scan_chain.py). Without one it is left, and the others are made.

The keys. The key of the Refusals account and the key of the anchor account are asked for at a prompt that does not show
them, before the first scenario. They stay in the memory of the command: they are not taken from a settings file or from
the environment, not printed and not written. Before that, and before anything is sent, the command checks the final run,
the contracts, the key of the proofs and the balances, and stops with one plain sentence when something is not right.

An interruption. The same command goes on in the same folder. What passed is not made again, and a transaction that was
signed is kept with its hash before it is sent, so it is never sent as a second one. Two starts never run side by side.

The evidence of the final run is only read. Its database and its credentials are copied to a temporary folder, which is
deleted at the end, and the checksum of every file of the folder is compared before and after.

The evidence folder, evidence/chapter8_run_<date>_<network>: README.md, summary/ (in the form of the final run),
service/, chain/, scan/, ledger/, preflight.txt and run_state.json. The exit code is 0 when every scenario passed."""
import argparse
import contextlib
import getpass
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import warnings
from datetime import datetime, timedelta
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import safe_text
from services.safe_text import redact
from tools import final_run, scan_chain
from tools.final_run import FAIL, NOT_RUN, PASS, REPO, NotRun, Stop, WrongAnswer

SCENARIO_FILE = os.path.join(REPO, "tools", "chapter8_scenarios.json")
SCENARIOS = tuple(f"S8-0{i}" for i in range(1, 7))
TOOL_FILES = ("tools/chapter8_run.py", "tools/chapter8_scenarios.json", "tools/scan_chain.py", "tools/ledger_attack.py")
KEYS_NOT_USED = ("PRIVATE_KEY", final_run.REFUSALS_ENV, "LEDGER_ANCHOR_KEY")
NEED_THE_RECORDS = ("S8-01", "S8-02", "S8-03")         # app/halah_final.db of the final run
NEED_THE_WALLETS = ("S8-01", "S8-02", "S8-04")         # private/wallets.json of the final run
NEED_NO_WINDOW = ("S8-04", "S8-05", "S8-06")           # the others use a consent of the final run inside its window
ROOT_NOT_RECENT = "consent root is not recent"
OLD_ROOT_PROOF = "a proof against a consent root outside the recent list"
ROOTS = 2                                              # the roots of the ledger that S8-06 puts on the chain
TIME_FOR_THE_PROOF = timedelta(minutes=30)             # what must be left of the window of the consent of S8-03
# the reasons that speak of the time of a proof and say nothing about its root
OF_THE_TIME = (final_run.TIME_TOO_OLD, "time is in the future")
NOT_READABLE = "not readable any more"
STATE_KEPT = 128                                       # the blocks whose state a public node still serves
PROVER = os.path.join(REPO, "zk", "node_modules", "snarkjs")
WAIT, PAUSE = 60, 4                                    # seconds: for a node that is behind, and between two questions to it
LOCKS = tempfile.gettempdir()                          # the lock of a running command lies outside the evidence
AGAIN = "Start the same command again"


# ---- one start at a time, what is put in place for a while, and the finished run ------------------------------------------

@contextlib.contextmanager
def one_start(network):
    """Held from before the state is read to the end. A second start beside this one would send the transactions of the
    state that it has read once more. The system lets the lock go with the process, however that ends."""
    import fcntl
    with open(os.path.join(LOCKS, f"chapter8_run_{network}.lock"), "w", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop("The command is still running in another window. Wait for it.") from None
        yield


@contextlib.contextmanager
def swapped(objects=(), **environment):
    """Attributes, as (object, name, value), and environment variables (None takes one away) for the time of a block. What
    was there before is put back, also after an error."""
    kept, variables = [(o, name, getattr(o, name)) for o, name, _ in objects], {name: os.environ.get(name) for name in environment}
    try:
        for o, name, value in objects:
            setattr(o, name, value)
        for name, value in environment.items():
            os.environ.pop(name, None) if value is None else os.environ.update({name: value})
        yield
    finally:
        for o, name, value in kept:
            setattr(o, name, value)
        for name, value in variables.items():
            os.environ.pop(name, None) if value is None else os.environ.update({name: value})


def checksums(folder):
    """The SHA-256 of every file of a folder, by its path."""
    found = {}
    for at, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(at, name)
            with open(path, "rb") as f:
                found[os.path.relpath(path, folder).replace(os.sep, "/")] = hashlib.sha256(f.read()).hexdigest()
    return found


def final_run_of(network, named=None):
    """The folder of the finished final run: the one that is named, else the latest one of this network. A trial, a run that
    is not closed and, on Sepolia, a rehearsal are refused."""
    base = os.path.join(REPO, "evidence")
    folders = [os.path.abspath(named)] if named else [
        os.path.join(base, name) for name in sorted(os.listdir(base) if os.path.isdir(base) else [], reverse=True)
        if re.fullmatch(r"final_run_\d{4}-\d{2}-\d{2}_" + re.escape(network), name)]
    for folder in folders:
        try:
            state = scan_chain.load(folder, "run_state.json")
        except (OSError, ValueError):
            continue
        if state.get("closed") and not state.get("trial") and not (network == "sepolia" and state.get("rehearsal")):
            return folder, state
    raise Stop(f"No finished final run was found {'in ' + folders[0] if named else 'in ' + base + ' for ' + network}. Name its "
               "folder with --final-run.")


class PartiesOfTheFinalRun(final_run.Parties):
    """The parties of the finished run. Their test wallets are read from its private folder, and nothing is written there."""

    def load(self):
        from eth_account import Account
        with open(self.public, encoding="utf-8") as f:
            listed = json.load(f)
        self.refusals_address = listed["refusals_account"]
        for label, entry in self.entries.items():
            known = listed["parties"].get(label) or {}
            entry.update(address=known.get("address"), did=known.get("did"))
        if os.path.exists(self.private):
            with open(self.private, encoding="utf-8") as f:
                keys = json.load(f)["keys"]
            for label, key in keys.items():
                account = Account.from_key(key)
                expected = self.refusals_address if label == "Refusals" else self.address(label)
                if account.address != expected:
                    raise Stop(f"The test wallet of {label} in the private folder of the final run is not the one that its "
                               "parties.json names.")
                self.accounts[label] = account
        return self

    def save(self):
        """Nothing of the final run is written."""


# ---- the scenarios -------------------------------------------------------------------------------------------------------

class Chapter8(final_run.Run):
    """The six scenarios on the records of the finished run. What a run does with a scenario (its state, a refused
    transaction, the comparison with the list) is the code of tools/final_run.py."""
    STAGES = {1: [(scenario, "", scenario.lower().replace("-", "_")) for scenario in SCENARIOS]}

    def __init__(self, out, folder, state, work, w3, say=print):
        about, _ = final_run.load_scenarios()
        _, scenarios = final_run.load_scenarios(SCENARIO_FILE)
        rehearsal = bool(state.get("rehearsal"))
        super().__init__(out, about, scenarios, say=say, rehearsal=rehearsal,
                         parties=PartiesOfTheFinalRun(about, folder, rehearsal).load())
        from blockchain import contract_v4 as v4
        self.folder, self.final, self.work, self.v4, self.w3 = folder, state, work, v4, w3
        self.at = scan_chain.contracts_of(folder)
        self.chain_id = w3.eth.chain_id
        self.sepolia = self.chain_id == final_run.SEPOLIA
        self.token = v4.ConsentContractV4(w3=w3, address=self.at["ConsentSBTv4"], read_only=True)
        self.verifier = v4.DecisionVerifierContract(w3=w3, address=self.at["ConsentDecisionVerifier"], read_only=True)
        self.anchor = None                             # the anchor account, held in memory only
        self.history = None                            # the node of S8-05, which holds the old blocks
        # the copies of the stores of the final run that the scenarios read
        self.db = self.copied("halah_final.db")
        self.credentials_path = self.copied("credentials", "run_credentials.json")
        self.status_list = self.copied("credential_status.json")

    def copied(self, *parts):
        """A file of the application of the final run, copied to the temporary folder."""
        source, target = os.path.join(self.folder, "app", *parts), os.path.join(self.work, parts[-1])
        for ending in ("", "-wal", "-journal"):
            if os.path.exists(source + ending):
                shutil.copyfile(source + ending, target + ending)
        return target

    def cid(self, key):
        if key not in self.final["consents"]:
            raise NotRun(f"the final run holds no consent {key}")
        return self.final["consents"][key]

    def result(self, scenario):
        return self.state["results"].get(scenario, {}).get("result")

    def left(self, asked=SCENARIOS):
        """The scenarios that are still to be made. A PASS and a FAIL are answers and stay."""
        return [s for s in asked if self.result(s) not in (PASS, FAIL)]

    def make(self, asked):
        self.try_again = {f"{s}:" for s in asked if self.result(s) == NOT_RUN}
        for scenario, part, function in self.STAGES[1]:
            if scenario in self.left(asked):
                self.run_part(1, scenario, part, function)
                self.summary()

    def next_start(self, stage, key, why):
        return f"{why}. {AGAIN}."

    def summary(self):
        folder = os.path.join(self.out, "summary")
        counts = final_run.write_summary(folder, list(self.scenarios.values()), self.state["results"])
        with open(os.path.join(folder, "summary.md"), encoding="utf-8") as f:
            text = f.read()
        with open(os.path.join(folder, "summary.md"), "w", encoding="utf-8") as f:
            f.write(text.replace("# Summary of the final run", "# Summary of the scenarios of Chapter 8", 1))
        return counts

    @staticmethod
    def answer(got):
        """What a request was answered, without the rows of its ledger, and what the application found of its signature."""
        return {**{name: got.get(name) for name in ("outcome", "deny_code", "deny_codes", "failed_checks", "state", "modules_released")},
                "signature": {name: got["request_signature"].get(name) for name in ("signer", "verified", "reason")}}

    def on_copy(self, consent, requester, signed_by=None):
        """The request path as final_run.Run.on_copy calls it. That method submits a request without a signature when it could
        not be prepared or signed, and the application refuses it for that. Here such an error ends the scenario."""
        from services import identity_service, request_service
        ledger, did, now = final_run.ToolLedger(), self.did(requester), self.trusted()
        prepared = self.prepared_on_copy(consent, did, ["Observation"], "Treatment", now)
        signature, _ = identity_service.sign_typed_data(did, prepared["typed_data"], signer=self.parties.account(signed_by or requester))
        out = request_service.submit_request(consent, did, ["Observation"], "Treatment", time=now, audit=ledger,
                                             save=final_run.keep_nothing, prepared=prepared, signature=signature)
        return {**out, "modules_released": out["modules"]}

    def in_its_window(self, key):
        """The record of a consent that stands and is inside its window: every answer about another one is that it expired."""
        consent, now = self.unrevoked(key), self.trusted()["time"]
        if not datetime.fromisoformat(consent.start_date) <= now < datetime.fromisoformat(consent.expiry_date):
            raise NotRun(f"the consent {key} is outside its window, which ended at {consent.expiry_date[:16].replace('T', ' ')}, so "
                         "this scenario cannot be made any more")
        return consent

    def approve(self, consent, did, wallet):
        """The approval of `did` over the commitment of the record, signed by a test wallet and written into the record."""
        from services import identity_service
        signature, address = identity_service.sign_consent_v2(did, consent.consent_id, consent.commitment,
                                                              signer=self.parties.account(wallet))
        consent.signatures.append(did)
        consent.signature_data[did] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
        return consent

    # ---- S8-01: fewer than N guardians
    def s8_01(self):
        from services import access_service
        whole = self.in_its_window("K35")
        clinician, first, second = whole.requester_did, *whole.signatures[:2]
        absent = [g for g in whole.guardian_dids if g not in whole.signatures][-1]
        if whole.threshold != 3:
            raise NotRun("K35 is not the 3-of-5 consent that this scenario needs")

        def of_the_two():
            copy = self.unrevoked("K35")
            copy.signatures, copy.token_id = [first, second], None
            copy.signature_data = {g: copy.signature_data[g] for g in (first, second)}
            return copy

        def changed(copy, **fields):
            for name, value in fields.items():
                setattr(copy, name, value)
            return copy
        outside = self.did(final_run.FURTHER_CLINICIAN)
        attempts = {
            "the two approvals as they are": of_the_two(),
            "one of the two approvals recorded twice": changed(of_the_two(), signatures=[first, second, first]),
            "an approval in the name of a third guardian, signed by one of the two": self.approve(of_the_two(), absent, first),
            "an approval of a party outside G": self.approve(of_the_two(), outside, outside),
            "the threshold in the record lowered to 2": changed(of_the_two(), threshold=2),
            "the other guardians taken out of the record and the threshold lowered to 2":
                changed(of_the_two(), guardian_dids=[first, second], threshold=2),
            "the token identifier left in the record": changed(of_the_two(), token_id=whole.token_id)}
        found = {}
        for name, consent in attempts.items():
            count = access_service.threshold_check(consent)
            found[name] = {"count": count["result"], "reason": count["reason"], "approvals_counted": len(count["approvals_counted"]),
                           "request": self.answer(self.on_copy(consent, requester=clinician))}
        control = access_service.threshold_check(whole)
        self.service({"called": "threshold_check, submit_request (signed by the test wallet of the clinician that K35 names)",
                      "on": f"copies of the record of K35 ({whole.consent_id}), 3 of 5, with the approvals of two guardians only",
                      "colluding": [self.label(first), self.label(second)], "attempts": found,
                      "control": {"record": "as the final run left it", "count": control["result"],
                                  "approvals_counted": len(control["approvals_counted"])}})
        met = sum(f["count"] == access_service.APPROVAL_THRESHOLD_MET for f in found.values())
        codes = {f["request"]["deny_code"] for f in found.values()}
        refused = all(f["request"]["outcome"] == "DENIED" and not f["request"]["modules_released"] for f in found.values())
        self.track(consent_id=whole.consent_id)
        self.note(outcome="REFUSED" if refused and not met else "ACCEPTED", attempts=len(found), thresholds_met=met,
                  deny_code=codes.pop() if len(codes) == 1 else sorted(map(str, codes)),
                  checks={"the unchanged record with three approvals reaches the threshold":
                              control["result"] == access_service.APPROVAL_THRESHOLD_MET and len(control["approvals_counted"]) == 3,
                          "every request carries the valid signature of the clinician":
                              all(f["request"]["signature"]["verified"] for f in found.values())})

    # ---- S8-02: a former guardian after the take-over
    def s8_02(self):
        from services import access_service, commitment_service, request_service
        old, new = self.consent(self.cid("KTR")), self.in_its_window("KTR2")
        former, clinician = old.guardian_dids[0], new.requester_did
        asked = {"her own request on the re-issued consent": self.on_copy(self.unrevoked("KTR2"), requester=former),
                 "a request in the name of the clinician, signed by her, on the re-issued consent":
                     self.on_copy(self.unrevoked("KTR2"), requester=clinician, signed_by=former),
                 "her own request on the consent that was replaced": self.on_copy(old, requester=former)}
        found = {name: self.answer(got) for name, got in asked.items()}
        control = request_service.decide(new, clinician, ["Observation"], "Treatment", now=self.trusted()["time"], signed=None)

        # A guardian is refused as a requester before a take-over too. What the take-over ended is the weight of her approval,
        # so she approves each of the two consents, on a copy without another approval. The record of KTR has lost its
        # commitment with its token, which still holds it on the chain.
        mints = scan_chain.load(self.folder, "chain", "mints.json")
        token = next(int(str(m["token"]).split("-")[-1]) for m in mints if m["key"] == "KTR")
        committed = commitment_service.commitment_hex(self.token.consent_of(token)["commitment"])

        def her_approval(consent, commitment):
            consent.signatures, consent.signature_data, consent.commitment = [], {}, commitment
            count = access_service.threshold_check(self.approve(consent, former, former))
            return {"commitment": commitment, "guardian_of_this_consent": former in consent.guardian_dids, "count": count["result"],
                    "threshold": count["threshold"], "approvals_counted": [self.label(g) for g in count["approvals_counted"]]}
        approvals = {"of the re-issued consent": her_approval(self.unrevoked("KTR2"), new.commitment),
                     "of the consent that was replaced": her_approval(self.consent(old.consent_id), committed)}
        by_her = self.parties.account(former).address
        own, in_the_name, on_the_old = (f["signature"] for f in found.values())
        self.service({"called": "submit_request (signed by the test wallet of the former guardian), decide, threshold_check",
                      "on": f"copies of the records of KTR2 ({new.consent_id}) and of KTR ({old.consent_id}), which it replaced",
                      "former_guardian": self.label(former), "guardians_of_the_re_issue": [self.label(g) for g in new.guardian_dids],
                      "requests": found, "control": {"requester": self.label(clinician), "decision": control},
                      "her_approval": approvals})
        codes = {f["deny_code"] for f in found.values()}
        self.track(consent_id=new.consent_id)
        self.note(outcome="DENIED" if all(f["outcome"] == "DENIED" for f in found.values()) else "GRANTED", requests=len(found),
                  modules_released=sorted({m for f in found.values() for m in f["modules_released"] or []}),
                  deny_code=codes.pop() if len(codes) == 1 else sorted(map(str, codes)),
                  checks={"the patient is the only guardian of the re-issued consent": new.guardian_dids == [new.patient_did],
                          "the same request of the named clinician meets every condition": control["ALLOW"] is True,
                          "her own requests carry her valid signature": own["verified"] is True and on_the_old["verified"] is True,
                          "the request in the name of the clinician is refused for her signature": (
                              in_the_name["signer"], in_the_name["reason"]) == (by_her, request_service.SIGNATURE_INVALID),
                          "her approval of the re-issued consent is not counted":
                              approvals["of the re-issued consent"]["approvals_counted"] == [],
                          "the same approval of the consent that was replaced is counted":
                              approvals["of the consent that was replaced"]["approvals_counted"] == [self.label(former)]})

    # ---- S8-03: a proof against an old consent root
    def consent_with_an_old_root(self):
        """An active consent of the final run and the consent tree after an earlier mint that already held it, whose root the
        contract no longer accepts: (key, record, tokens in that tree, tree, current consent tree, revocation tree)."""
        from services import commitment_service, merkle_service, state_service
        consent_tree, revocation_tree = self.trees()
        if consent_tree.root != int(self.token.consent_root()):
            raise NotRun("the tree of the tokens does not give the consent root of the contract")
        leaves, now = consent_tree.commitments(), self.trusted()["time"]
        old, first = None, len(leaves) - 1
        while first > 0 and self.token.is_known_consent_root(merkle_service.ConsentTree(leaves[:first]).root):
            first -= 1
        if first > 0:
            old = merkle_service.ConsentTree(leaves[:first])
        keys = ["K23"] + [key for key in self.final["consents"] if key != "K23"]
        for key in keys if old is not None else ():
            record = self.record(self.final["consents"].get(key)) if key in self.final["consents"] else None
            if not record or record.get("revoked") or not record.get("commitment_opening") or not record.get("token_id"):
                continue
            consent = self.consent(record["consent_id"])
            if commitment_service.field_element(consent.commitment) in leaves[:first] and \
                    state_service.lifecycle_state(consent, now) == "ACTIVE" and \
                    datetime.fromisoformat(consent.expiry_date) - now > TIME_FOR_THE_PROOF:
                return key, consent, first, old, consent_tree, revocation_tree
        raise NotRun("S8-03 needs a consent of the final run that is active, inside its window and older than the recent roots "
                     "of the contract, and the final run holds none now")

    def held_by_the_node(self, tx_hash):
        from web3.exceptions import TransactionNotFound
        try:
            return self.w3.eth.get_transaction(tx_hash) is not None
        except TransactionNotFound:
            return False

    def let_an_old_one_go(self):
        """A transaction that an earlier attempt signed, that the node does not hold and whose proof has grown too old would
        be refused for its time. It is recorded as dropped and signed anew with the same nonce, so only one of the two can
        ever be mined. When it was mined after all, it is taken back."""
        for entry in self.state.get("refusals", []):
            if entry["scenario"] != "S8-03" or entry.get("status") is not None:
                continue
            first = entry.get("replaced")
            if first and self.held_by_the_node(first["tx_hash"]):
                entry.update(first, sent=True, replaced=None)
            elif entry.get("tx_hash") and not self.held_by_the_node(entry["tx_hash"]):
                age = self.trusted()["unix"] - int(entry["public_signals"]["t"])
                if age <= self.tolerance() - 60 or self.w3.eth.get_transaction_count(entry["from"], "pending") != entry["nonce"]:
                    continue
                entry.update(replaced={name: entry[name] for name in ("tx_hash", "public_signals", "signed_transaction")}, sent=False,
                             tx_hash=None, dropped_tx_hash=entry["tx_hash"], dropped_at=datetime.now().isoformat(),
                             dropped_because="the node does not hold it, its nonce is not used, and its proof is too old")
                entry.pop("signed_transaction")
            self.save()

    def proof_is_sent(self):
        """True when a transaction with the kept proof was signed. One that was mined too late for its time does not count."""
        return any(e["transaction"] == OLD_ROOT_PROOF and e.get("tx_hash") for e in self.state.get("refusals", []))

    def call(self, label, function, sender, **more):
        """As in a run, but only a revert is an answer of the contract. Any other error of the node ends the scenario, and is not
        written into chain/calls.json as a refusal."""
        entry = {"scenario": self.current, "call": label, "function": function.fn_name, "from": sender,
                 "block": self.w3.eth.block_number, "refused": False, "reason": None, "answer": None, **more}
        try:
            entry["answer"] = function.call({"from": sender})
        except Exception as error:
            if not final_run.is_revert(error):
                raise RuntimeError(f"the contract did not answer the call '{label}', and nothing was sent: "
                                   f"{scan_chain.words_of(error)}") from None
            entry.update(refused=True, reason=self.v4.revert_reason(error))
        self.calls.append(entry)
        final_run.write_json(self.path("chain", "calls.json"), self.calls)
        self.evidence("chain/calls.json")
        return entry

    def refused(self, label, function, **more):
        """As in a run, where only a time that is too old breaks the scenario off. A node that is one block behind says that
        the time is in the future, which is no wrong answer of the contract either."""
        try:
            return super().refused(label, function, **more)
        except WrongAnswer as wrong:
            if any(reason in str(wrong) for reason in OF_THE_TIME):
                raise RuntimeError(str(wrong)) from None
            raise

    def read_the_reason(self, entry):
        """Why the contract refused the mined transaction `entry`, read by the same call at its block. A run writes the text of
        any error in the place of the reason, so it is read here until the contract answers, once. When the node no longer
        serves the state of that block, the reason follows from what the block still shows, in the order of the checks of
        the contract: the time was right, the revocation root is still that of the proof, and gas was left, so the root
        that the contract had dropped before is the first thing it could refuse. An answer about the time says nothing
        about the root: that transaction stays in the evidence under another name, and the next start makes a new proof."""
        if entry.get("reason_read"):
            return
        entry["reason_at_block"] = None                # until the contract has answered
        self.save()
        self.write_refusals()
        held, end = self.w3.eth.get_transaction(entry["tx_hash"]), time.time() + WAIT
        while True:
            try:
                self.w3.eth.call({"from": entry["from"], "to": held["to"], "data": held["input"]}, entry["block_number"])
                reason = "the call was not refused at the block that holds the transaction"
                break
            except Exception as error:
                if final_run.is_revert(error):
                    reason = self.v4.revert_reason(error)
                    break
                why = scan_chain.words_of(error)
            if time.time() >= end:
                if self.w3.eth.block_number - entry["block_number"] < STATE_KEPT:
                    raise RuntimeError(f"the reason of the mined transaction {entry['tx_hash']} could not be read ({why}). It is "
                                       "kept with its receipt, and the next start only reads the reason")
                signals, reason = entry["public_signals"], NOT_READABLE
                age = int(self.w3.eth.get_block(entry["block_number"])["timestamp"]) - int(signals["t"])
                if entry["status"] == 0 and not 0 <= age <= self.tolerance():
                    reason = final_run.TIME_TOO_OLD
                elif entry["status"] == 0 and not (entry["gas_used"] < entry["gas_limit"] and
                                                   int(self.token.revocation_root()) == int(signals["revocationRoot"])):
                    raise RuntimeError(f"the node no longer serves the state of block {entry['block_number']}, and the reason of the "
                                       "transaction does not follow from its receipt. Name a node that keeps old states as RPC_URL")
                entry["age_of_the_proof_at_the_block_s"] = age
                break
            time.sleep(PAUSE)
        entry.update(reason_at_block=reason, reason_read=True)
        late = reason in OF_THE_TIME
        if late:
            entry["transaction"] = OLD_ROOT_PROOF + ", mined after the time of the proof"
        self.save()
        self.write_refusals()
        if late:
            raise RuntimeError(f"the transaction {entry['tx_hash']} was mined after the time of its proof and refused for that "
                               f"('{reason}'). It is kept in chain/refusals.json, and the next start sends one with a new proof")

    def s8_03(self):
        from services import zk_decision_service as zd
        self.let_an_old_one_go()
        kept = self.state["kept"].get("S8-03")
        if not kept or not self.proof_is_sent():
            key, consent, first, old, consent_tree, revocation_tree = self.consent_with_an_old_root()

            def proof(tree):
                return zd.prove_decision(zd.build_statement(
                    consent, lambda: {"consent_root": tree.root, "revocation_root": revocation_tree.root},
                    scope=list(consent.scope)[:1], now_ts=self.trusted()["unix"]), tree, revocation_tree)
            current = proof(consent_tree)
            a, b, c = self.v4.proof_to_calldata(current)
            control = self.call("the same request with the current consent root", self.verifier.contract.functions.verifyDecision(
                a, b, c, [int(s) for s in current["publicSignals"]]), self.parties.refusals_address)
            if control["refused"]:
                raise (RuntimeError if control["reason"] in OF_THE_TIME else WrongAnswer)(
                    f"the same request with the current consent root was refused: {control['reason']}. Nothing was sent")
            built = proof(old)
            kept = self.state["kept"]["S8-03"] = {
                "consent": key, "consent_id": consent.consent_id, "tokens_in_the_old_tree": first,
                "tokens_now": consent_tree.count, "old_root": str(old.root), "current_root": str(consent_tree.root),
                "old_root_known_to_the_contract": self.token.is_known_consent_root(old.root),
                "proof_verifies_on_the_groth16_verifier": self.verifier.reverify(built),
                "call_with_the_current_root_accepted": not control["refused"],
                "proof": {name: value for name, value in built.items() if name != "audit"}}
            self.save()
        sent = self.refused_proof(OLD_ROOT_PROOF, kept["proof"], ROOT_NOT_RECENT)
        if sent.pop("replaced", None):
            self.write_refusals()
        if sent.get("tx_hash"):
            self.read_the_reason(sent)
        self.service({"called": "prove_decision against the consent tree after the first mints (nothing was submitted by the "
                                "application), then verifyDecision from the Refusals account",
                      **{name: value for name, value in kept.items() if name != "proof"},
                      "public_signals": sent.get("public_signals"), "transaction": sent["tx_hash"]})
        outcome, refused = self.rejected(sent)
        self.track(consent_id=kept["consent_id"])
        seen = sent["reason_at_block"] != NOT_READABLE
        self.note(outcome=outcome, reason_text=sent["reason"], transactions_refused=refused, transaction=sent["tx_hash"],
                  reason_at_block=sent["reason_at_block"],
                  checks={"the contract does not know the old root": kept["old_root_known_to_the_contract"] is False,
                          "the proof verifies on the deployed Groth16 verifier": kept["proof_verifies_on_the_groth16_verifier"] is True,
                          "the same request with the current root is accepted by a call": kept["call_with_the_current_root_accepted"] is True,
                          "the mined transaction reverts for the reason of the call" if seen else
                          "the mined transaction reverts, and its receipt leaves the reason of the call as the only one":
                              not seen or sent["reason_at_block"] == sent["reason"]})
        if "S8-05:" in self.state["done"]:             # a search made before this transaction does not cover it
            self.state["done"].remove("S8-05:")
            self.state["results"].pop("S8-05", None)

    # ---- S8-04: a revocation during the mint of the take-over
    @contextlib.contextmanager
    def in_memory_chain(self):
        """The contracts of the build on a chain in the memory of the tool, at the time of the chain of the run, and the
        services of the application on them with stores of their own."""
        from web3 import EthereumTesterProvider, Web3
        from blockchain import deploy_v4
        from database import audit_db, consent_db
        from services import blockchain_service as bc, data_vault, key_store
        w3, v4, stack = Web3(EthereumTesterProvider()), self.v4, {}
        owner = w3.eth.account.create()                # a key for this chain, which is gone with it
        w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": owner.address, "value": 10 ** 20, "gas": 21000})
        for name, place in deploy_v4.ORDER:
            wired = {"token": ("poseidon",), "verifier": ("groth16", "token")}.get(place, ())
            stack[place], _ = v4.deploy_contract(w3, owner.key, name, *[stack[x] for x in wired])
        if self.trusted()["unix"] > w3.eth.get_block("latest")["timestamp"]:
            w3.provider.ethereum_tester.time_travel(self.trusted()["unix"])
            w3.provider.ethereum_tester.mine_block()

        def client(kind, place):
            return lambda read_only=False: kind(w3=w3, address=stack[place], private_key=None if read_only else owner.key, read_only=read_only)
        keys = key_store.KeyStore()
        vault = data_vault.DataVault(keys)
        with swapped([(bc, "token_client", client(v4.ConsentContractV4, "token")), (consent_db, "CONSENTS", {}), (audit_db, "AUDIT", []),
                      (bc, "verifier_client", client(v4.DecisionVerifierContract, "verifier")),
                      (key_store, "_default", keys), (data_vault, "_default", vault)],
                     HALAH_DB_PATH=os.path.join(self.work, f"in_memory_{owner.address}.db"), CONTRACT_V4_ADDRESS=stack["token"],
                     VERIFIER_ADDRESS=stack["verifier"], PRIVATE_KEY=w3.to_hex(owner.key)):
            yield SimpleNamespace(token=bc.token_client(read_only=True), vault=vault, keys=keys)

    def s8_04(self):
        from database import audit_db, consent_db
        from database.repository import SyntheaRepository
        from services import (blockchain_service as bc, capacity_service, commitment_service, consent_service, identity_service,
                              request_service, revocation_service, state_service)
        terms, wallets = self.final["specs"]["KTR"], self.parties.account
        born = self.final["credentials"]["birth_date_of_layan_and_the_transition_patient"]
        eighteen, patient = capacity_service.majority_date(born), terms["patient"]

        def approve(consent, guardian):
            signature, address = identity_service.sign_consent_v2(guardian, consent.consent_id, consent.commitment, signer=wallets(guardian))
            consent.signatures.append(guardian)
            consent.signature_data[guardian] = {"scheme": "EIP-712", "version": 2, "signer": address, "signature": signature}
            return signature
        with self.in_memory_chain() as chain, contextlib.redirect_stdout(io.StringIO()):       # what the services print
            source = SyntheaRepository(os.path.join(REPO, "data", "synthea")).query_patient
            now = bc.chain_time()["time"]
            if now <= eighteen:
                raise NotRun(f"the patient of KTR is not eighteen before {eighteen:%Y-%m-%d}")
            consent = consent_service.create_consent(
                patient, terms["clinician"], list(terms["guardians"]), list(terms["scope"]), "Treatment",
                (eighteen - timedelta(days=1)).isoformat(), (now + timedelta(days=30)).isoformat(), threshold=terms["threshold"],
                context=terms["context"], patient_birth_date=born, patient_address=terms["patient_address"])
            commitment_service.commit_consent(consent)
            for guardian in consent.guardian_dids:
                approve(consent, guardian)
            first = bc.mint_consent_v4(consent)
            consent.token_id = f"SBT-{first['token_id']}"
            consent_db.save(consent)
            capacity_service.schedule_majority_transition(consent, eighteen - timedelta(hours=12))
            chain.vault.seal_from_source(consent, source)
            sealed = chain.vault.has_copy(consent.consent_id)
            new = capacity_service.prepare_successor(consent, now)
            commitment_service.commit_consent(new)
            signature, _ = identity_service.sign_consent_v2(patient, new.consent_id, new.commitment, signer=wallets(patient))
            during = {}

            def mint_while_the_patient_revokes(successor):
                receipt = bc.mint_consent_v4(successor)
                during["re_issue_minted"] = receipt["status"] == 1 and chain.token.check_valid(receipt["token_id"])
                said = revocation_service.revoke(
                    consent, patient, signature=revocation_service.sign_revocation(patient, consent.consent_id, signer=wallets(patient))[0],
                    onchain_revoke=bc.revoke_onchain, onchain_read=bc.revocation_on_chain)
                during["answer_to_the_patient"] = said["result"]
                return receipt
            out = capacity_service.execute_transition(consent, mint_while_the_patient_revokes, bc.revoke_onchain, now=now, successor=new,
                                                      signature=signature, verify_sig=identity_service.approval_verifier(new), source=source)
            if patient in new.signature_data:
                new.signature_data[patient]["version"] = 2      # signed over the commitment, as the Patient screen records it
            tokens = [first["token_id"], (out["mint"] or {}).get("token_id")]
            valid = [t for t in tokens if t is not None and chain.token.check_valid(t)]
            requests = {}
            for name, record in (("the consent that was revoked", consent), ("its re-issue", new)):
                prepared = request_service.prepare_request(record, terms["clinician"], ["Observation"], "Treatment")
                got = request_service.submit_request(record, terms["clinician"], ["Observation"], "Treatment", source=source,
                                                     prepared=prepared, signature=self.parties.sign(terms["clinician"], prepared["typed_data"]))
                requests[name] = self.answer({**got, "modules_released": got["modules"]})
            closed = {name: {"state": state_service.lifecycle_state(record, now), "revoked": record.revoked,
                             "has_a_key": chain.keys.has_key(record.consent_id), "has_a_copy": chain.vault.has_copy(record.consent_id)}
                      for name, record in (("the consent that was revoked", consent), ("its re-issue", new))}
            rows = [{"action": e["action"], "result": e["result"], "of": "re-issue" if e["consent_id"] == new.consent_id else "consent",
                     "reason": (e["metadata"] or {}).get("reason") if isinstance(e["metadata"], dict) else None} for e in audit_db.get()]
        self.service({"called": "create_consent, commit_consent, sign_consent_v2, mint_consent_v4, execute_transition, revoke, submit_request",
                      "on": "a consent made again with the parties and the terms of KTR, whose own record lost its opening and its keys "
                            "at its take-over, and the contracts of the build on a chain in the memory of the tool",
                      "during_the_mint": during, "take_over": {name: out.get(name) for name in ("status", "reason", "pending")},
                      "tokens": tokens, "tokens_still_valid": valid, "requests_afterwards": requests, "records_afterwards": closed,
                      "ledger": rows})
        codes = {r["deny_code"] for r in requests.values()}
        self.note(outcome=out["status"], reason=out["reason"], valid_tokens=len(valid), pending_steps=out.get("pending"),
                  deny_code=codes.pop() if len(codes) == 1 else sorted(map(str, codes)),
                  checks={"the consent had an encrypted copy before the take-over": sealed is True,
                          "the re-issue was minted when the patient revoked": during.get("re_issue_minted") is True,
                          "the revocation of the patient was carried out": during.get("answer_to_the_patient") == "REVOKED",
                          "both requests are denied": all(r["outcome"] == "DENIED" for r in requests.values()),
                          "both consents are revoked and hold no key and no copy": all(
                              c == {"state": "REVOKED", "revoked": True, "has_a_key": False, "has_a_copy": False} for c in closed.values())})

    # ---- S8-05: the search of the chain
    def s8_05(self):
        sent = [e["tx_hash"] for e in self.state.get("refusals", []) if e.get("tx_hash")]
        try:
            node = self.history or scan_chain.node_of_the_search(self.w3, self.folder, say=lambda line: self.say(f"    {line}"))
        except scan_chain.ScanError as why:
            raise NotRun(str(why)) from None
        for tx_hash in sent:                           # it can be a little behind the node that S8-03 was sent to
            node.eth.wait_for_transaction_receipt(tx_hash, timeout=WAIT)
        raw = scan_chain.read_chain(node, self.folder, sent)
        scan_chain.write_raw(self.path("scan", "raw"), raw)
        found = scan_chain.scan_to(self.path("scan"), self.folder, raw, say=lambda *_: None)
        for name in ("scan/scan_output.txt", "scan/scan_output.json", "scan/raw/transactions.json", "scan/raw/logs.json"):
            self.evidence(name)
        searched = {name: found[name] for name in ("transactions", "logs", "long_values", "transactions_after_the_run")}
        self.service({"called": "scan_chain.read_chain, scan_chain.scan", "read_from": raw["read_from"], **searched,
                      "values_found": found["long_matches"], "failed_checks": found["failed"],
                      "limit": "a search over listed values, not a proof"})
        self.note(outcome="FOUND" if found["long_matches"] else "NOTHING FOUND", values_found=len(found["long_matches"]),
                  failed_checks_of_the_search=len(found["failed"]), read_from=raw["read_from"], transactions_of_s8_03=len(sent), **searched)
        # a later search with the transaction takes the place of one without it, and so does its check
        self.state["observed"][self.current]["checks"] = {
            "the transaction of S8-03 was searched too" if sent else "S8-03 was not made, so its transaction was not searched":
                set(sent) <= set(found["transactions_after_the_run"])}

    # ---- S8-06: the rewriting of an audit event
    def ledger_file(self):
        return self.path("ledger", "ledger_attack.db")

    def own_ledger(self):
        """The database of S8-06 in place of every other one, and no contract configured: its requests are refused because
        nobody signed them, and need no chain."""
        from database import audit_db
        return swapped([(audit_db, "AUDIT", [])], HALAH_DB_PATH=self.ledger_file(), CONTRACT_V4_ADDRESS=None, CONTRACT_ADDRESS=None,
                       VERIFIER_ADDRESS=None, LEDGER_ANCHOR_ADDRESS=None)

    def roots_of(self, address):
        """What the account `address` has sent (ledger_anchor.read_anchors), against the ledger of this folder, and the
        account that signed the first root of this ledger, if an earlier start did."""
        from blockchain import ledger_anchor
        from database import db
        with self.own_ledger():
            rows = db.all_rows("audit", "ts") if os.path.exists(self.ledger_file()) else []
            signed = [r["metadata"]["account"] for r in rows if r["action"] == ledger_anchor.SUBMITTED]
            return dict(ledger_anchor.read_anchors(self.w3, address, rows), signed_by=signed[0] if signed else None)

    def s8_06(self):
        from tools import ledger_attack
        if self.anchor is None:
            raise NotRun("the key of the anchor account was not given to this start")
        before = os.path.join(self.folder, "ledger", "audit_ledger.json")
        with open(before, encoding="utf-8") as f:
            if any("sequence" in row for row in json.load(f)):
                raise NotRun("the ledger of the final run is chained already, and the attack needs one from before the chain")
        with self.own_ledger(), contextlib.redirect_stdout(io.StringIO()):       # its answers are in ledger/summary.json
            ledger_attack.run(self.w3, self.anchor.key, before, self.path("ledger"))
        summary, values = scan_chain.load(self.out, "ledger", "summary.json"), scan_chain.Values(self.folder)
        # a check that broke off exits as a refusal does, and it is none
        if any("could not be completed" in line for o in summary["outcomes"].values() for line in o["found"]):
            raise RuntimeError("the node did not answer a check of the ledger, so its copies are not judged. No root is sent again")
        for name in ("ledger/summary.json", "ledger/ledger.json"):
            self.evidence(name)
        for root in summary["roots"]:
            self.track(tx=root["tx_hash"], block=root["block_number"])
        inputs = [bytes(self.w3.eth.get_transaction(root["tx_hash"])["input"]) for root in summary["roots"]]
        ledger, copies = summary["outcomes"]["ledger"], {k: v for k, v in summary["outcomes"].items() if k != "ledger"}
        accepted = sorted(name for name, o in copies.items() if o["observed"] == "accepted")
        aimed_at = next(r["sequence"] for r in scan_chain.load(self.out, "ledger", "ledger.json")
                        if "sequence" in r and r["action"] == "DATA_ACCESS")

        def shows_the_change(name):
            """A finding names the changed row, or the root that no longer fits (see the expected result in the list)."""
            words = {"attack_cut_at_the_end": "no row of the ledger opens it", "attack_access_hidden": "are not those that row 0 "}.get(
                name, "is not the root of" if name.endswith("_with_new_digests") else f"row {aimed_at} ")
            return any(words in line for line in copies[name]["found"])
        self.service({"called": "ledger_attack.run", "ledger_before": "ledger/audit_ledger.json of the final run", **summary})
        self.note(outcome="CHANGE DETECTED" if len(accepted) < len(copies) else "NOT DETECTED", roots=len(summary["roots"]),
                  copies_refused=len(copies) - len(accepted), copies_accepted=accepted,
                  checks={"the unchanged ledger is accepted": ledger["observed"] == "accepted",
                          "a finding names the changed row or the root for every refused copy": all(
                              shows_the_change(name) for name in copies if name not in accepted),
                          "each root is 32 bytes and holds no listed value": all(len(i) == 32 and not values.search(i) for i in inputs)})


# ---- the checks before anything is sent ------------------------------------------------------------------------------------

def cost(w3, gas):
    """The most that `gas` can cost: the fee limit of the client is twice the base fee of the block and the tip."""
    return gas * (2 * int(w3.eth.get_block("latest").get("baseFeePerGas") or 0) + int(w3.eth.max_priority_fee))


def leave_out_machine_in(path):
    """A file of the repository is named by its place in it, as in a run (final_run.leave_out_machine_in), and a file of an
    installed package, which a traceback names, by its place among the packages."""
    final_run.leave_out_machine_in(path)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for folder in (r"(?:site|dist)-packages/", r"python3\.\d+/"):
            text = re.sub(rf'File "/[^"\n]*/(?={folder})', 'File "', text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


def ether(w3, amount):
    return f"{w3.from_wei(amount, 'ether'):.6f} ETH"


def enough(w3, name, address, gas, sending):
    held, need = w3.eth.get_balance(address), cost(w3, gas)
    if held < need:
        raise Stop(f"The {name} account {address} holds {ether(w3, held)}, and {sending} may cost {ether(w3, need)}. Send test ether "
                   f"to this address, then start the same command again. Nothing was sent.")
    return f"{address}, {ether(w3, held)} ({sending}: at most {ether(w3, need)})"


def in_the_time_zone_of(folder):
    """The time zone of the final run, as its check of the tokens recorded it. Its records hold local times without a zone,
    and its commitments are made again from them: in another zone a sound consent would be refused, and that answer stays."""
    recorded, here = None, datetime.now().astimezone().strftime("%z")
    path = os.path.join(folder, "verification", "verify_poc.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            recorded = re.search(r"UTC([+-]\d{4})$", str(json.load(f).get("time_zone") or ""))
    if recorded and recorded[1] != here:
        how = "Type TZ=UTC and a space in front of the same command. " if recorded[1] == "+0000" else ""
        raise Stop(f"This machine runs in the time zone UTC{here}, and the final run was made in UTC{recorded[1]}. The command reads the "
                   f"times of the final run in the time zone of the machine, so the two must be the same. {how}Nothing was sent.")
    return f"UTC{here}" + (", as in the final run" if recorded else "")


def preflight(run, scenarios):
    """The checks that need no key, each shown when it is passed. Returns the lines, and stops at the first thing that is
    not right."""
    from blockchain import deploy_v4
    from services import identity_service, zk_decision_service
    w3, lines = run.w3, []

    def say(name, value):
        lines.append(final_run.preflight_line(name, value))
        run.say(lines[-1])
    say("Chain", f"{run.chain_id} ({'Sepolia' if run.sepolia else 'not Sepolia'}), block {w3.eth.block_number}")
    if run.at["chain_id"] != run.chain_id or identity_service.CHAIN_ID != run.chain_id:
        raise Stop(f"The node answers for chain {run.chain_id}, the final run was made on chain {run.at['chain_id']}, and signatures "
                   f"are made for chain {identity_service.CHAIN_ID} (CHAIN_ID). The three must be the same.")
    say("Final run", run.folder)
    say("Time zone", in_the_time_zone_of(run.folder))
    without = [s for s in SCENARIOS if s not in NEED_THE_RECORDS + NEED_THE_WALLETS]
    for needing, there, what in ((NEED_THE_RECORDS, os.path.exists(run.db), "app/halah_final.db"),
                                 (NEED_THE_WALLETS, os.path.exists(run.parties.private), "private/wallets.json"),
                                 (NEED_THE_WALLETS, os.path.exists(run.credentials_path), "app/credentials/run_credentials.json")):
        asking = [s for s in scenarios if s in needing]
        if asking and not there:
            raise Stop(f"{what} is not in the folder of the final run, and {', '.join(asking)} need it. It exists only on the machine "
                       f"on which the final run was made: start the command there. Without it, {' and '.join(without)} can be made "
                       f"alone: --only {','.join(without)}.")
    if set(scenarios) & set(NEED_THE_RECORDS + NEED_THE_WALLETS):
        say("Records and test wallets", "in the folder of the final run")
    if "S8-05" in scenarios:
        try:
            run.history = scan_chain.node_of_the_search(w3, run.folder, say=lambda line: say("Node of the search (S8-05)", line))
        except scan_chain.ScanError:
            say("Node of the search (S8-05)", "none was found now, and S8-05 is left for a later start if it stays so. The others do not "
                                             "need one")
    if "S8-03" in scenarios:
        if not zk_decision_service.decision_available():
            raise Stop("The decision circuit is not built on this machine (zk/build, and node), so S8-03 cannot make its proof.")
        if not os.path.isdir(PROVER):
            raise Stop("The packages of the prover are not installed on this machine (zk/node_modules/snarkjs), so S8-03 cannot make "
                       "its proof.")
        try:
            read = deploy_v4.check_deployment(w3, {"token": run.at["ConsentSBTv4"], "verifier": run.at["ConsentDecisionVerifier"],
                                                   "poseidon": run.at["PoseidonT3"], "groth16": run.at["Groth16Verifier"]},
                                              key_constants=deploy_v4.verification_key_constants())
        except deploy_v4.DeployError as error:
            raise Stop(f"The contracts of the final run are not the ones this build expects: {error}.") from None
        say("Contracts", f"the four contracts of the final run, {read['consent_count']} tokens")
        say("Key of the proofs", final_run.key_of_the_run(run.chain_id, False))
        if not run.proof_is_sent():
            try:
                key, consent, first, _, tree, _ = run.consent_with_an_old_root()
            except NotRun as why:
                rest = [s for s in scenarios if s in NEED_NO_WINDOW]
                raise Stop(f"{why}." + (f" The others can be made without it: --only {','.join(rest)}." if rest else "")) from None
            say("Consent of S8-03", f"{key}, until {consent.expiry_date[:16].replace('T', ' ')}, against the root after {first} of "
                                    f"{tree.count} mints")
            say("Refusals account", enough(w3, "Refusals", run.parties.refusals_address, final_run.VERIFY_REFUSAL_GAS, "one transaction"))
    if "S8-04" in scenarios:
        try:
            __import__("eth_tester")
        except ImportError:
            raise Stop("S8-04 needs the package eth-tester: python3 -m pip install -r requirements.txt") from None
        say("Chain in memory (S8-04)", "eth-tester is installed")
    return lines


def hidden(prompt):
    """What is typed at a prompt that does not show it. Never asked where it would be shown."""
    if not sys.stdin.isatty():
        raise Stop("The keys are typed at a prompt that does not show them: start the command in a terminal.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except getpass.GetPassWarning:
            raise Stop("This terminal cannot hide what is typed, so no key is asked for. Use another terminal.") from None


def account_of(name, wrong, ask_key, say):
    """The account whose key is typed. wrong(address) says why an address is not the right one, or returns None."""
    from eth_account import Account
    for left in (2, 1, 0):
        typed = (ask_key(f"Paste the key of the {name} account and press Enter (nothing is shown): ") or "").strip()
        try:
            account = Account.from_key(typed)
        except Exception:                              # its text could name a part of what was typed
            account, why = None, "This is not the key of an account."
        typed = None
        why = why if account is None else wrong(account.address)
        if why is None:
            return account
        say(f"{why} " + (f"Try again ({left} left)." if left else ""))
    raise Stop("The right key was not given. Nothing was sent. " + AGAIN + " when you have it.")


def ask_for_the_keys(run, scenarios, ask_key, say):
    """The two accounts that sign, each checked before anything is sent. Returns the lines to show."""
    w3, lines = run.w3, []
    if "S8-03" in scenarios:
        right = run.parties.refusals_address
        run.refusals = account_of("Refusals", lambda a: None if a == right else
                                  f"This is the key of {a}. The Refusals account of the final run is {right}.", ask_key, say)
    if "S8-06" in scenarios:
        used = {str(a).lower() for a in [run.at["owner"], run.parties.refusals_address] + [run.parties.address(p) for p in run.parties.entries]}

        def wrong(address):
            if address.lower() in used:
                return f"This is the key of {address}, an account of the final run. The anchor account must be used for nothing else."
            sent = run.roots_of(address)
            if sent["signed_by"] not in (None, address):
                return f"This is the key of {address}. The first root of this ledger was signed by {sent['signed_by']}: use that account again."
            strange = len(sent["missing"])
            return f"The account {address} has sent {strange} other transaction(s). The anchor account must be a new account." if strange else None
        run.anchor = account_of("anchor", wrong, ask_key, say)
        to_send = ROOTS - len(run.roots_of(run.anchor.address)["anchors"])
        if to_send > 0:
            from blockchain import ledger_anchor
            lines.append(final_run.preflight_line("Anchor account", enough(
                w3, "anchor", run.anchor.address, ledger_anchor.GAS * to_send, f"{to_send} transaction{'s' if to_send > 1 else ''}")))
    return lines


# ---- the evidence folder and the command ------------------------------------------------------------------------------------

def evidence_folder(network, named=None):
    """The folder of this run: the one that is named, else the latest one of this network, else a new one. A finished one is
    taken too, so that a second start makes nothing again."""
    if named:
        return os.path.abspath(named)
    base = os.path.join(REPO, "evidence")
    for name in sorted(os.listdir(base) if os.path.isdir(base) else [], reverse=True):
        if re.fullmatch(r"chapter8_run_\d{4}-\d{2}-\d{2}_" + re.escape(network), name) and os.path.exists(os.path.join(base, name, "run_state.json")):
            return os.path.join(base, name)
    return os.path.join(base, f"chapter8_run_{datetime.now():%Y-%m-%d}_{network}")


def write_readme(run, counts, unchanged):
    changed = final_run.build_difference(run.final.get("build") or {}, run.state["build"])
    lines = ["# The scenarios of Chapter 8", "",
             f"Made with python3 -m tools.chapter8_run on {'Sepolia' if run.sepolia else 'chain ' + str(run.chain_id)}, on the records of "
             f"{os.path.basename(run.folder)}." + (" The final run is a REHEARSAL on a local test chain." if run.rehearsal else ""), "",
             "Results: " + ", ".join(f"{n} {name}" for name, n in counts.items()) + ".", "",
             f"Build: {final_run.build_words(run.state['build'])}. Files that differ from the build of the final run: "
             f"{', '.join(changed) or 'none'}.", "",
             "The evidence of the final run: " + ("every file has the same checksum before and after." if unchanged else
                                                  "A FILE CHANGED WHILE THE COMMAND RAN."), "",
             "| File | Content |", "|---|---|",
             "| summary/ | the results in the form of the final run (summary.json, summary.csv, summary.md) |",
             "| service/ | what the functions of the application answered, one file for each scenario |",
             "| chain/refusals.json, chain/calls.json | the refused transaction of S8-03 and the calls beside it |",
             "| scan/ | the search of S8-05 and the raw transactions and logs it read |",
             "| ledger/ | the ledger of S8-06, its changed copies, the answer of the check to each, and the two roots |", "",
             "| Transaction | Block | Scenario |", "|---|---|---|"]
    for scenario in ("S8-03", "S8-06"):
        r = run.state["results"].get(scenario) or {}
        for tx_hash, block in zip(r.get("transactions", []), r.get("blocks", [])):
            link = run.explorer("tx", tx_hash)
            lines.append(f"| {f'[{tx_hash}]({link})' if link else tx_hash} | {block} | {scenario} |")
    roots = os.path.join(run.out, "ledger", "summary.json")
    read_from = (run.state["observed"].get("S8-05") or {}).get("read_from")
    lines += ["", *([f"The search of S8-05 read the chain from {read_from}.", ""] if read_from else []),
              "Anyone can make the two checks of the chain again, without a key. They need a node that holds the old blocks, and many",
              f"public nodes do not. {scan_chain.SCAN_RPC}=<node> names one for the search, which otherwise looks for one itself, and",
              f"RPC_URL=<node> names one for the check of the ledger, for example {scan_chain.PUBLIC_NODES[0]}.", "",
              "    python3 -m tools.scan_chain --evidence <folder of the final run> --out <a new folder> --also <transaction of S8-03>"]
    if os.path.exists(roots):
        lines.append(f"    RPC_URL=<node> LEDGER_ANCHOR_ADDRESS={scan_chain.load(roots)['anchor_account']} python3 -m tools.verify_poc "
                     "ledger <this folder>/ledger/ledger.json")
    with open(run.path("README.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def what_next(run, asked, counts, say):
    """The last lines: what the person at the keyboard does now."""
    left, others, folder = run.left(asked), [s for s in run.left() if s not in asked], os.path.relpath(run.out, REPO)
    folder = run.out if folder.startswith("..") else folder
    say("")
    if left:
        say(f"Not finished: {', '.join(left)}. What is finished is kept, and no transaction is sent a second time.")
        say(f"Next: {AGAIN.lower()}. If the same message comes back, preflight.txt and run_state.json in {folder} name the step that "
            "stopped.")
        if "S8-05" in left and run.result("S8-05") == NOT_RUN:
            say(f"S8-05 waits for a node that holds the old blocks. {scan_chain.SCAN_RPC} in the settings file can name one.")
    elif others:
        say(f"{', '.join(asked)}: finished. Still to make: {', '.join(others)}.")
        say("Next: start the command again without --only, or with the scenarios that are left.")
    else:
        say("All six scenarios passed." if counts[PASS] == len(SCENARIOS) else
            f"Finished, and {counts[FAIL]} of six did not give the expected answer. Do not start the command again.")
    if len(run.left()) < len(SCENARIOS):
        say("Save the evidence with these two lines" + (", now and once more when the rest is made" if run.left() else "") +
            ". No key is in it.")
        say(f"    git add {folder} && git commit -m \"Evidence of the Chapter 8 scenarios\"")
        say("    git push")
    if run.result("S8-06") in (PASS, FAIL):
        say("Never use the anchor account again: one more transaction of it would make the check of the ledger fail.")


def work(args, w3, ask_key, say):
    asked = [s.strip() for s in args.only.split(",") if s.strip()] if args.only else list(SCENARIOS)
    if set(asked) - set(SCENARIOS):
        raise Stop(f"No scenario is called {', '.join(sorted(set(asked) - set(SCENARIOS)))}. The scenarios are {', '.join(SCENARIOS)}.")
    chain_id = w3.eth.chain_id
    if chain_id != final_run.SEPOLIA and chain_id not in final_run.LOCAL_CHAINS:
        raise Stop(f"The node answers for chain {chain_id}. The scenarios are made on Sepolia, or on a local test chain for a rehearsal.")
    network = "sepolia" if chain_id == final_run.SEPOLIA else f"chain{chain_id}"
    with one_start(network):
        return start(args, asked, network, w3, ask_key, say)


def start(args, asked, network, w3, ask_key, say):
    """One start, under the lock of its network."""
    folder, state = final_run_of(network, args.final_run)
    out = evidence_folder(network, args.out)
    if out == folder or out.startswith(folder + os.sep):
        raise Stop("The evidence of Chapter 8 is not written into the folder of the final run. Name another folder with --out.")
    from services import blockchain_service, identity_service
    with tempfile.TemporaryDirectory(prefix="chapter8_") as temporary:
        run = Chapter8(out, folder, state, temporary, w3, say)
        scenarios = run.left(asked)
        if not scenarios:
            say(f"{', '.join(asked)}: made already, in {out}. Nothing was sent and nothing was changed.")
            return 0 if all(run.result(s) == PASS for s in asked) else 1
        # the services read the chain through the clients of the run, which hold no key
        with swapped([(identity_service, "CREDENTIALS_PATH", run.credentials_path),
                      (blockchain_service, "token_client", lambda read_only=True: run.token),
                      (blockchain_service, "verifier_client", lambda read_only=True: run.verifier)], HALAH_CREDENTIALS_PATH=run.credentials_path,
                     HALAH_STATUS_LIST_PATH=run.status_list, CONTRACT_V4_ADDRESS=run.at["ConsentSBTv4"], CONTRACT_ADDRESS=None,
                     VERIFIER_ADDRESS=run.at["ConsentDecisionVerifier"]):
            say(f"Scenarios to make: {', '.join(scenarios)}. First the checks, which send nothing. Do not paste anything yet.")
            lines = preflight(run, scenarios)
            if args.check:
                ready = run.history or "S8-05" not in scenarios
                say(("Every check that needs no key is passed." if ready else "S8-05 has no node that holds the old blocks. Every other "
                     "check that needs no key is passed.") + " Nothing was sent, and nothing was written.")
                return 0 if ready else 1
            more = ask_for_the_keys(run, scenarios, ask_key or hidden, say)
            say("\n".join(more + ["Every check is passed. The scenarios start now and take a few minutes. Leave this window open."]))
            before = checksums(folder)
            with swapped([(final_run, "BUILD_FILES", final_run.BUILD_FILES + TOOL_FILES)]):
                build = final_run.build_identity()
            if build["checksum"] != run.state.setdefault("build", build)["checksum"]:
                run.state.setdefault("later_builds", []).append(final_run.build_words(build))
            run.save()
            with open(run.path("preflight.txt"), "a", encoding="utf-8") as f:
                f.write(f"--- {datetime.now().isoformat(timespec='seconds')} {', '.join(scenarios)}\n" + "\n".join(lines + more) + "\n")
            try:
                run.make(asked)
            finally:
                run.refusals = run.anchor = None
                after = checksums(folder)
                changed = sorted(name for name in {**before, **after} if before.get(name) != after.get(name))
                unchanged = not changed
                run.state["closed"] = not run.left()
                run.state["final_run_unchanged"] = unchanged and run.state.get("final_run_unchanged", True)
                run.save()
                counts = run.summary()
                write_readme(run, counts, run.state["final_run_unchanged"])
                for name in ("preflight.txt", "errors.log"):
                    leave_out_machine_in(run.path(name))
            if not unchanged:
                say(f"A file of {folder} changed while the command ran: {', '.join(changed)}. The command only reads this folder.")
            what_next(run, asked, counts, say)
            return 0 if unchanged and all(run.result(s) == PASS for s in asked) else 1


def main(argv=None, w3=None, ask_key=None, say=print):
    """`w3` and `ask_key` are given by the tests only: a chain in memory, and the answers at the prompt."""
    parser = argparse.ArgumentParser(prog="python3 -m tools.chapter8_run", description="The scenarios of Chapter 8 on the finished final run.")
    parser.add_argument("--check", action="store_true", help="only the checks that need no key: nothing is sent or written")
    parser.add_argument("--only", help="these scenarios alone, for example S8-05,S8-06")
    parser.add_argument("--final-run", help="the evidence folder of the final run (default: the latest finished one)")
    parser.add_argument("--out", help="the evidence folder (default: evidence/chapter8_run_<date>_<network>)")
    args = parser.parse_args(argv)
    rpc, here = None, os.getcwd()
    # no store of the application is opened: the services that keep one find an empty one in memory
    with swapped([(safe_text, "RPC_SETTINGS", safe_text.RPC_SETTINGS + (scan_chain.SCAN_RPC,))],         # its key is hidden as well
                 **dict.fromkeys(KEYS_NOT_USED), HALAH_DB_PATH=":memory:", HALAH_VAULT_PATH=":memory:", HALAH_KEYSTORE_PATH=":memory:"):
        try:
            os.chdir(REPO)
            from blockchain.contract import DEFAULT_RPC          # reads the settings file, as the application does
            for name in KEYS_NOT_USED:                           # no key is taken from it
                os.environ.pop(name, None)
            if w3 is None:
                from web3 import Web3
                rpc = os.environ.get("RPC_URL") or DEFAULT_RPC
                w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
                try:
                    w3.eth.chain_id
                except Exception as error:
                    raise Stop(f"The chain could not be reached ({(redact(error, rpc).splitlines() or [''])[0][:200]}). Nothing was "
                               f"sent. {AGAIN} in a few minutes.") from None
            return work(args, w3, ask_key, say)
        except Stop as stop:
            say(f"STOPPED: {stop}")
        except KeyboardInterrupt:
            say(f"\nStopped by hand. What was made is kept, and no transaction is sent a second time. {AGAIN} to go on.")
        except Exception as error:
            say(f"STOPPED: {type(error).__name__}: {(redact(error, rpc).splitlines() or [''])[0][:300]}. {AGAIN}: it goes on where it stopped.")
        finally:
            os.chdir(here)
    return 1


if __name__ == "__main__":
    sys.exit(main())
