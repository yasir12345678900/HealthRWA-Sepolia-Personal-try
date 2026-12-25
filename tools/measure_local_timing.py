"""Local timings of the decision components and of the off-chain issuance, with the machine they were measured on (no
chain access, nothing is written to the ledger of the application). Every off-chain row of Table 5.10 comes from this
script, measured in one process on one machine (Chapter 5, point 11; decision D27).
Run:  python3 tools/measure_local_timing.py                         (1,000 trials of each operation)
      python3 tools/measure_local_timing.py --runs 3 --out <file>   (a short run, for the tests)
      N_RUNS=1000 TIMING_OUT=<file> python3 tools/measure_local_timing.py      (the form the final-run tool names)
--runs, or N_RUNS, is the number of trials of each operation (default 1,000). Writes --out, or TIMING_OUT, or
docs/final_check/metrics_local_<today>.json, so the file of 11 October is not written over. Each row is reported as
the median, the mean, the minimum and the maximum over its trials, and the output names what each row includes.
The machine is recorded in the output (environment): processor and cores, memory, operating system, Python and Node
versions, the git commit and the date, with one sentence in the form of Section 7.5.2 for the whole table. The
submit-to-confirmation times of the transactions come from the evidence of a run and not from this script:
tools/submit_confirmation.py reads them.
The decision rule is timed as in tools/collect_metrics.py (evaluate_allow on consent f050c29a, predicates only with a
DID-syntax checker), so the two files can be compared. Every other row has N trials (--runs, 1,000 by default) and the
decision rule N x 50, which is 50,000 at the default, the count of tools/collect_metrics.py (N x 50 with its N_RUNS:
1,000 at its default of 20, in docs/final_check/metrics.json). Consent f050c29a is REVOKED, as it was on 1 October;
the state is written to the output. A store without that consent gives the first consent it holds, and an empty store
a consent made for the measurement, approved over its consent identifier as a record made before the commitment
(consent_source in the output). The rows that use that consent name it in what they include, as consent_source names
it.
The measurement stops with a sentence, and writes nothing, when a row of Table 5.10 was not measured, so that no row of
the table is missing without notice.
It also times the credential check (one credential), EIP-712 signature recovery (one guardian approval over c), and
the decision rule with the credential and signature checks switched on.
2026-12-17 (decision D27, state what each timing includes): the signature recovery row times the check that the
request path runs today, the one threshold_check (Algorithm 5.2) makes of each recorded approval at every count and at
every request (decisions D10 and D11): identity_service.approval_verifier over the c the count verifies against, which
recovers the signer of the version-2 typed data over c. It is never the approval over the consent identifier
(verify_signature, the older form). When the consent of the store holds no approval over c that the count verifies,
the row is timed on the consent made for the measurement that the request path rows use, committed and approved over c,
and signature_consent_source in the output and what the row includes say so.
Added for the thesis design: the identity verification of Algorithm 5.1 (one participant), the recovery of an approval
signed over the consent commitment, and the request path of the clinician screen (identity, triggers, decision matrix,
lifecycle check, the local proof and the release from a sealed copy) on a consent made for the measurement, with a
ledger, a vault and a store of its own in memory. The chain is not used: the request path is timed in the mode without
a chain, so the proof is the local one-predicate proof of services/zk_service and no transaction is sent; it is not
the request path with the decision-rule proof.
2026-12-12: a request is signed by its requester before it is submitted (decision D5). The requests of the measurement
are prepared and signed with the derived demonstration key before the timing starts, one for each timed submission, so
the figure is still the submission of a request, which now checks its signature (Algorithm 6.1, line 1). The consent of
the measurement is for a patient whom the requester's credential names as treated, since Treatment needs that claim
(decision D8).
2026-12-16 (decision D27, Chapter 5 point 11): the off-chain issuance rows of Table 5.10, for the configurations 2-of-2,
2-of-3 and 3-of-5, and their components: the identity verification of a guardian (Algorithm 5.1, line 18 against the
patient of the consent), the verification of one approval over c as the Guardian screen makes it, the commitment
computation, the threshold check (Algorithm 5.2, lines 18 to 28, with every recorded approval verified again over the
current c, decision D10) and the local record of issuance. The issuance is timed from the first approval to the local
record of issuance, each approval as the Guardian screen handles it (app.py, the button "Sign Consent via VC"); the
screen drawing, the sealing of the consent-bound copy (Algorithm 6.5) and the mint are not in it. The consents are for
the patient whom the five demonstration guardians name as a ward, with demonstration identifiers and their derived keys
(the mode without a chain). The guardians' signatures are made before the timing, as a guardian makes it in a wallet.
The rows of the ledger and the consent record of the issuance rows are written, as the screen writes them, to a SQLite
database of the measurement's own (a temporary file, deleted at the end), so the database of the application is not
written. The recovery of a signature is kept by the process once made (identity_service._recover_message): the rows of
one recovery and the threshold-check rows empty that store before each trial, outside the timing, so each trial
recovers its signatures, while an issuance run keeps it as the application does within one process.
2026-12-17 (decision D13): the release reads the consent record again from the consent store immediately before it
opens the vault. The request path row reads it from the store of the measurement in memory, which holds the consent
made for the measurement.
2026-12-18 (decisions D22 and D27, Section 7.6.2): one more row, the request path in the mode without a chain with the
decision-rule proof made on the keys of zk/build (zk_decision_service.prove_decision) and verified locally
(zk_decision_service.verify_decision_proof), no transaction sent (request_path_with_decision_proof_s). The application
has no such path, so for that row alone the two steps of the request path that make the statement and the proof in the
mode without a chain are replaced (decision_proof_on_trees): the statement is built over the roots of two trees held in
memory that hold the consent, and the decision-rule proof of it is made and verified before the release; every other
step is the application's own, and what the row includes says so. The row needs the build of the decision circuit in
zk/build (bash zk/build_decision.sh) and Node with snarkjs: without them the measurement stops with its sentence before
anything is timed, and writes nothing.
2026-12-23 (decision D27): the output records decision_zkey_sha256, the sha256 of zk/build/halah_decision.zkey, the
proving key of the row request_path_with_decision_proof_s, so that the key of that row can be compared with the key of
the run."""
import argparse
import contextlib
import datetime
import functools
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAIN_SETTINGS = ("CONTRACT_V4_ADDRESS", "CONTRACT_ADDRESS", "VERIFIER_ADDRESS", "PRIVATE_KEY")
DEFAULT_RUNS = 1000
STORE_CONSENT = "f050c29a-3d92-4131-8605-63bcb1ff8d92"
REQUESTER = "did:hospital:001"                                   # Dr Mitchell, the treating clinician of the case study
GUARDIANS = ("did:parent:A", "did:parent:B", "did:parent:C", "did:parent:D", "did:parent:E")
CONFIGURATIONS = (("2_of_2", 2, 2), ("2_of_3", 2, 3), ("3_of_5", 3, 5))   # name, N, |G| (Table 5.6, Table 5.10)
SCOPE, PURPOSE, CONTEXT = ["Observation"], "Treatment", "AU"

# What each timing includes (decision D27), in the order of the rows. The rows of Table 5.10 are named first.
TABLE_5_8 = [
    ("vc_verify_one_credential_s", "Credential check, one credential",
     "verify_vc of the requester's credential: the issuer, the signature of the credential (one recovery), the "
     "subject, the validity time and the role"),
    ("identity_verification_guardian_algorithm_5_1_s", "Identity verification (Algorithm 5.1), one guardian",
     "verify_identity of one guardian with the role guardian and the patient of the consent: the DID resolved and its "
     "document verified, the credential retrieved and its four conditions and its status checked, the role and the "
     "ward (line 18) matched; line 21 (the evidence written) is not in it, the Guardian screen writes it once the "
     "approval signature has verified. The signed status list is verified once and kept by the process, as in the "
     "application"),
    ("eip712_recover_s", "EIP-712 signature recovery, one guardian approval over c",
     "the check that threshold_check (Algorithm 5.2) makes of one recorded guardian approval at every count and at "
     "every request (VA, decisions D10 and D11), on {consent}: the verifier of identity_service.approval_verifier over "
     "the c the count verifies the approvals against, which compares the consent identifier, applies the did:key rule "
     "of decisions D3 and SEC1, takes the key bound to the guardian (party_address) and runs verify_signature_v2 (the "
     "version-2 typed data over c encoded, the signer recovered and compared); the recovery store emptied before each "
     "trial; N trials. An approval over the consent identifier (the form of a record made before the commitment) is "
     "never timed in this row"),
    ("approval_signature_verification_s", "Approval signature verification, one approval over c",
     "what the Guardian screen does with one approval (Algorithm 5.2): recover_signer_v2 and verify_signature_v2 of "
     "the EIP-712 approval over the consent commitment c against the key bound to the guardian; the recovery store "
     "emptied before each trial, so the approval is recovered as at its submission"),
    ("commitment_computation_2_of_2_s", "Commitment computation, 2-of-2",
     "commit_consent: the opening of the ten committed fields (two guardians in the guardians digest) and the Poseidon "
     "hash, with a fresh blinding value"),
    ("commitment_computation_2_of_3_s", "Commitment computation, 2-of-3", "commit_consent with three guardians"),
    ("commitment_computation_3_of_5_s", "Commitment computation, 3-of-5", "commit_consent with five guardians"),
    ("threshold_check_2_of_2_s", "Threshold check (Algorithm 5.2), 2-of-2, two approvals",
     "access_service.threshold_check at the threshold: the current c recomputed from the record and its opening, and "
     "each recorded approval verified again over it (decision D10); the recovery store emptied before each trial, so "
     "every approval is recovered again"),
    ("threshold_check_2_of_3_s", "Threshold check (Algorithm 5.2), 2-of-3, two approvals", "as for 2-of-2"),
    ("threshold_check_3_of_5_s", "Threshold check (Algorithm 5.2), 3-of-5, three approvals", "as for 2-of-2"),
    ("local_record_of_issuance_s", "Local record of issuance, one consent",
     "at THRESHOLD-MET: the local token identifier, the consent record written and the MINT_SBT row written to the "
     "ledger, to the database of the measurement (a 3-of-5 consent)"),
    ("issuance_off_chain_2_of_2_s", "Issuance off chain, 2-of-2 (two approvals)",
     "from the first approval to the local record of issuance, each approval as the Guardian screen handles it: the "
     "lifecycle state at the time read, the end of the window, Algorithm 5.1 for the guardian, the approval recovered "
     "and verified over c, the evidence of line 21 and the SIGN_CONSENT row written, the record written, then "
     "Algorithm 5.2 (the threshold check over the current c); at THRESHOLD-MET the local record of issuance. The rows "
     "and the record go to the database of the measurement. Not in it: the commitment (made when the consent is "
     "created), the guardians' signing in their wallets, the screen drawing, the sealing of the copy and the mint"),
    ("issuance_off_chain_2_of_3_s", "Issuance off chain, 2-of-3 (two approvals)", "as for 2-of-2"),
    ("issuance_off_chain_3_of_5_s", "Issuance off chain, 3-of-5 (three approvals)", "as for 2-of-2"),
]
OTHER_ROWS = [
    ("decision_rule_s", "Decision rule, predicates only",
     "evaluate_allow with a DID-syntax checker on {consent}, as tools/collect_metrics.py times it; N x 50 trials (N is "
     "n_runs, so 50,000 at the default of 1,000), the count of tools/collect_metrics.py, where every other row has N"),
    ("decision_rule_with_credential_and_signature_checks_s", "Decision rule with the credential and signature checks",
     "evaluate_allow with verify_vc and verify_signature on {consent}; the recoveries of its approvals are kept by the "
     "process after the first trial, as in the application; N trials"),
    ("identity_verification_algorithm_5_1_s", "Identity verification (Algorithm 5.1), the requester",
     "verify_identity with the role doctor of the requester of {consent}, without line 21; N trials"),
    ("eip712_recover_over_commitment_s", "EIP-712 signature recovery, one approval over c",
     "verify_signature_v2 of one approval of the consent of the measurement; the recovery store emptied before each "
     "trial"),
    ("request_path_without_chain_s", "Request path without a chain",
     "submit_request of one signed request on the consent of the measurement: the request signature, identity, "
     "triggers, decision matrix, lifecycle check, the local one-predicate proof, the consent record read again and "
     "the release from a sealed copy, with a ledger, a vault and a store in memory; not the decision-rule proof. At "
     "each request VA verifies every "
     "recorded approval again over the current c (threshold_check, decision D11); the recoveries of the approvals are "
     "kept by the process after the first request, as in the application"),
    ("request_path_with_decision_proof_s", "Request path without a chain, with the decision-rule proof verified locally",
     "submit_request of one signed request on the consent of the measurement, as the row request_path_without_chain_s "
     "times it (the request signature, identity, triggers, decision matrix with VA over the current c, lifecycle "
     "check, the consent record read again and the release from a sealed copy, with a ledger, a vault and a store in "
     "memory), with the decision-rule proof in the place of the one-predicate proof: zk_decision_service.prove_decision "
     "(the witness with the two Merkle paths, and the Groth16 prover in a Node process of its own, node "
     "zk/prove_decision.js, on the keys of zk/build) over a consent tree and a revocation tree held in memory, the "
     "consent at leaf 0 and not revoked, then zk_decision_service.verify_decision_proof (node zk/verify_decision.js, "
     "with the verification key of zk/build) before the release. No chain is read and no transaction is sent. The "
     "statement of each request is built over the roots of those trees and signed before the timing; the first "
     "request is made before the timing; N trials"),
]

# Where the consent of the store rows comes from (consent_source in the output): the decision rule, the decision rule
# with the checks and the identity verification of the requester.
FROM_STORE = "the store"
MADE_FOR_MEASUREMENT = "made for the measurement (the store holds no consent)"
# Where the consent of the signature recovery row comes from (signature_consent_source in the output): the consent of
# the store when it holds an approval over c that the count verifies, else the consent made for the measurement that
# the request path rows use, committed and approved over c by its two guardians, with the reason.
OVER_C_NO_STORE = "made for the measurement and approved over c (the store holds no consent)"
OVER_C_NO_APPROVAL = "made for the measurement and approved over c (the consent of the store holds no approval over c)"
OVER_C_NOT_VERIFIED = ("made for the measurement and approved over c (no approval over c of the consent of the store "
                       "verifies over the c of the count)")
_MEASUREMENT_CONSENT = ("the consent made for the measurement that the request path rows use, committed and approved "
                        "over c")
# How a row names its consent in what it includes ({consent}), the same words for every row that names one.
CONSENT_NAMED = {FROM_STORE: "the consent of the store",
                 MADE_FOR_MEASUREMENT: "a consent made for the measurement, as the store holds none, with its "
                                       "approvals over its consent identifier",
                 OVER_C_NO_STORE: f"{_MEASUREMENT_CONSENT}, as the store holds no consent",
                 OVER_C_NO_APPROVAL: f"{_MEASUREMENT_CONSENT}, as the consent of the store holds no approval over c",
                 OVER_C_NOT_VERIFIED: f"{_MEASUREMENT_CONSENT}, as no approval over c of the consent of the store "
                                      "verifies over the c of the count"}
SIGNATURE_ROW = "eip712_recover_s"


def named(source, field):
    """The consent of a row in the words of CONSENT_NAMED, with the field of the output that records where it came
    from."""
    return f"{CONSENT_NAMED[source]} ({field})"


def described(source, signature_source):
    """(key, row, includes) of every row, the rows of Table 5.10 first, each row that names its consent naming it in the
    same words (decision D27): the signature recovery as signature_consent_source names it, the other rows as
    consent_source names it."""
    return [(key, label, includes.replace("{consent}", named(signature_source, "signature_consent_source")
                                          if key == SIGNATURE_ROW else named(source, "consent_source")))
            for key, label, includes in TABLE_5_8 + OTHER_ROWS]


def table_rows(summary, source, signature_source):
    """The rows of Table 5.10, in its order, each with what it includes and its figures. A row that was not measured
    stops the measurement: no row of the table can be missing without notice."""
    missing = [key for key, _, _ in TABLE_5_8 if key not in summary]
    if missing:
        raise Refused(f"the row(s) {', '.join(missing)} of Table 5.10 were not measured; nothing is written")
    table = {key for key, _, _ in TABLE_5_8}
    return [{"row": label, "key": key, "includes": includes, **summary[key]}
            for key, label, includes in described(source, signature_source) if key in table]


# ---------------------------------------------------------------------------------------------------------
# The machine (Section 7.5.2: processor and cores, memory, operating system and versions)
# ---------------------------------------------------------------------------------------------------------
def _command(*command):
    """The first line printed by a command run from the repository root, or None when it cannot be run."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=ROOT)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _processor():
    for line in (_read("/proc/cpuinfo") or "").splitlines():
        if line.lower().startswith("model name"):
            return line.split(":", 1)[1].strip()
    if platform.system() == "Darwin":
        return _command("sysctl", "-n", "machdep.cpu.brand_string")
    return platform.processor() or None


def _operating_system():
    fields = dict(line.split("=", 1) for line in (_read("/etc/os-release") or "").splitlines() if "=" in line)
    if fields.get("PRETTY_NAME"):
        return fields["PRETTY_NAME"].strip('"')
    if platform.system() == "Darwin":
        return f"macOS {platform.mac_ver()[0]}"
    return platform.platform()


def _limit(path, scale):
    """A limit of the control group of the process (cgroup v2), or None when there is none."""
    text = (_read(path) or "").split()
    try:
        if len(text) == 1 and text[0] != "max":
            return round(int(text[0]) / scale, 1)
        if len(text) == 2 and text[0] != "max":
            return round(int(text[0]) / int(text[1]), 2)
    except ValueError:
        pass
    return None


def environment():
    """The machine and the build of the measurement: one environment for the whole of Table 5.10 (Chapter 5, point 11),
    stated in the form of Section 7.5.2. cores is the number of logical CPUs this process may use (vCPUs on a cloud
    machine), with logical_processors, the logical CPUs of the machine, beside it; a limit of its control group (a
    container) is given beside them when there is one."""
    try:
        cores = len(os.sched_getaffinity(0))
    except AttributeError:
        cores = os.cpu_count()
    try:
        memory = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30, 1)
    except (AttributeError, ValueError, OSError):
        memory = None
    node = _command("node", "--version")
    changed = _command("git", "status", "--porcelain", "--untracked-files=no")
    env = {
        "processor": _processor(),
        # The logical CPUs this process may use (its CPU affinity): vCPUs on a cloud machine, not physical cores.
        # logical_processors, beside it, counts every logical CPU of the machine.
        "cores": cores,
        "logical_processors": os.cpu_count(),
        "cpu_limit_of_the_container": _limit("/sys/fs/cgroup/cpu.max", 1),
        "memory_gib": memory,
        "memory_limit_of_the_container_gib": _limit("/sys/fs/cgroup/memory.max", 2 ** 30),
        "operating_system": _operating_system(),
        "kernel": f"{platform.system()} {platform.release()}",
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "node": node[1:] if node and node.startswith("v") else node,
        "git_commit": _command("git", "rev-parse", "HEAD"),
        "git_tracked_files_changed": len(changed.splitlines()) if changed is not None else None,
        "date": datetime.date.today().isoformat(),
        "measured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    env["statement"] = statement(env)
    return env


def statement(env):
    """One sentence for the table, in the form of Section 7.5.2. A build with tracked files changed from its commit
    says how many."""
    commit = (env.get("git_commit") or "unknown")[:7]
    changed = env.get("git_tracked_files_changed") or 0
    if changed > 0:
        commit += f" with {changed} tracked file{'' if changed == 1 else 's'} changed"
    return (f"{env.get('cores')} cores of {env.get('processor') or 'an unnamed processor'} and "
            f"{env.get('memory_gib')} GiB of memory, running {env.get('operating_system')}, "
            f"Node.js {env.get('node') or '(not found)'}, and Python {env.get('python')}; "
            f"build {commit}, measured on {env.get('date')}")


# ---------------------------------------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------------------------------------
def timed(fn, n, before=None):
    """n trials of fn, in seconds. `before` runs before each trial, outside the timing, and its result is passed to
    fn when it returns one."""
    v = []
    for _ in range(n):
        state = before() if before is not None else None
        t0 = time.perf_counter()
        fn(state) if before is not None else fn()
        v.append(time.perf_counter() - t0)
    return v


def summ(v):
    return {"n": len(v), "mean_ms": statistics.mean(v) * 1000, "median_ms": statistics.median(v) * 1000,
            "min_ms": min(v) * 1000, "max_ms": max(v) * 1000, "stdev_ms": statistics.stdev(v) * 1000 if len(v) > 1 else 0}


@contextlib.contextmanager
def scratch_database():
    """The consent store and the audit ledger of the application, written to a SQLite file of the measurement's own
    for the duration (HALAH_DB_PATH, read at every write by database/db.py). The published status lists stay those of
    the application (HALAH_STATUS_LIST_PATH is fixed first). The rows and the consents added in memory are taken out
    again and the file is deleted, so nothing of the measurement is kept."""
    from database import audit_db, consent_db
    from services import credential_status
    saved = {name: os.environ.get(name) for name in ("HALAH_DB_PATH", "HALAH_STATUS_LIST_PATH")}
    folder = tempfile.mkdtemp(prefix="halah_timing_")
    rows, consents = len(audit_db.AUDIT), set(consent_db.CONSENTS)
    os.environ["HALAH_STATUS_LIST_PATH"] = credential_status.status_list_path()
    os.environ["HALAH_DB_PATH"] = os.path.join(folder, "timing.db")
    try:
        yield
    finally:
        del audit_db.AUDIT[rows:]
        for consent_id in set(consent_db.CONSENTS) - consents:
            consent_db.CONSENTS.pop(consent_id, None)
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        shutil.rmtree(folder, ignore_errors=True)


# ---------------------------------------------------------------------------------------------------------
# The issuance, as the Guardian screen handles an approval (app.py, the button "Sign Consent via VC")
# ---------------------------------------------------------------------------------------------------------
class Refused(RuntimeError):
    """A step of the measured path refused: the measurement stops rather than time a refusal."""


def record_issuance(consent):
    """The local record of issuance at THRESHOLD-MET (app.py): the local token identifier, the record and the
    MINT_SBT row, the record that the mint was submitted."""
    from database import audit_db, consent_db
    consent.token_id = f"SBT-LOCAL-{consent.consent_id[:8]}"
    consent_db.update(consent)
    return audit_db.log(actor_did="Blockchain", actor_role="SmartContract", action="MINT_SBT",
                        patient_did=consent.patient_did, consent_id=consent.consent_id, scope=consent.scope,
                        purpose=consent.purpose, metadata={"token_id": consent.token_id})


def approve(consent, did, signature):
    """One approval of `did` over the commitment c of `consent`, as the Guardian screen handles it, without the
    screen: the checks before Algorithm 5.1 (one approval for each guardian, a did:key where a chain is configured, the
    consent not revoked, the window not ended), Algorithm 5.1 (lines 1 to 20 and 22), the approval of Algorithm 5.2
    verified against the key bound to the guardian, line 21 recorded, the approval added and recorded, then the count
    of Algorithm 5.2 over the current c (decision D10) and, at THRESHOLD-MET, the local record of issuance. Returns the
    count. Kept in step with app.py by hand: the screen is a Streamlit page and cannot be called."""
    from database import audit_db, consent_db
    from services import identity_service, time_source
    from services.access_service import APPROVAL_THRESHOLD_MET, guardian_approvals, threshold_check
    from services.state_service import lifecycle_state, window_ended
    gt = time_source.read_time(None)                     # the server clock: the mode without a chain
    if did in consent.signatures:
        raise Refused(f"{did} has already approved")
    if did != consent.patient_did and identity_service.did_key_required(did):
        raise Refused(f"{did} is not a did:key and a chain is configured")
    if getattr(consent, "revoked", False) or lifecycle_state(consent, gt["time"]) == "REVOKED":
        raise Refused("the consent is revoked")
    if window_ended(consent, gt["time"]):
        raise Refused("the window has ended")
    result = identity_service.verify_identity(did, role="guardian", now=gt["time"], patient=consent.patient_did)
    if not result.valid:
        raise Refused(f"Algorithm 5.1 refused {did}: {result.reason}")
    signer = identity_service.recover_signer_v2(did, consent.consent_id, consent.commitment, signature)
    if not identity_service.verify_signature_v2(did, consent.consent_id, consent.commitment, signature,
                                                address=identity_service.party_address(consent, did)):
        raise Refused(f"the approval of {did} does not verify")
    result = identity_service.record_verification(result, functools.partial(
        identity_service.record_identity_evidence, consent_id=consent.consent_id, patient_did=consent.patient_did,
        actor_role="Guardian"))
    if not result.valid:
        raise Refused("the evidence of Algorithm 5.1 was not recorded")
    consent.signature_data[did] = {"scheme": "EIP-712", "version": 2, "signer": signer, "signature": signature}
    consent.signatures.append(did)
    consent_db.update(consent)
    audit_db.log(actor_did=did, actor_role="Guardian", action="SIGN_CONSENT", patient_did=consent.patient_did,
                 consent_id=consent.consent_id, scope=consent.scope, purpose=consent.purpose, result="SUCCESS",
                 metadata={"threshold": consent.threshold, "signature_count": len(guardian_approvals(consent)),
                           "scheme": "EIP-712", "guardian_address": signer, "signature": signature,
                           "credential_id": result.evidence["credential_id"],
                           "credential_issuer": result.evidence["issuer"], "time_source": gt["source"], "version": 2})
    count = threshold_check(consent) if not consent.token_id and lifecycle_state(consent) != "REVOKED" else None
    if count is not None and count["result"] == APPROVAL_THRESHOLD_MET:
        record_issuance(consent)
    return count


def ward_of_every_guardian():
    """The patient whom every demonstration guardian's credential names as a ward (Algorithm 5.1, line 18)."""
    from services import identity_service
    wards = None
    for did in GUARDIANS:
        credential = identity_service.get_credential(did)
        if credential is None:
            raise Refused(f"no credential is held for {did}")
        named = set(identity_service.credential_claims(credential)["guardianOf"])
        wards = named if wards is None else wards & named
    if not wards:
        raise Refused("no patient is named as a ward by every demonstration guardian credential")
    return sorted(wards)[0]


def measurement_consent(patient, guardians, threshold, now):
    """A consent of the measurement as the Patient screen leaves it: created and committed. It is written nowhere but to
    the database of the measurement, by the issuance rows."""
    from services import commitment_service
    from services.consent_service import create_consent
    consent = create_consent(patient, REQUESTER, list(guardians), list(SCOPE), PURPOSE,
                             (now - datetime.timedelta(days=1)).isoformat(), (now + datetime.timedelta(days=30)).isoformat(),
                             threshold=threshold, context=CONTEXT)
    commitment_service.commit_consent(consent)
    return consent


def signed(consent, threshold):
    """The approvals of the first N guardians over c, made before the timing as each guardian makes it in a wallet."""
    from services import identity_service
    return [(g, identity_service.sign_consent_v2(g, consent.consent_id, consent.commitment)[0])
            for g in consent.guardian_dids[:threshold]]


def approved(consent, threshold):
    """The consent with its first N approvals recorded and no token: the record at the N-th approval."""
    for g, sig in signed(consent, threshold):
        consent.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": None, "signature": sig}
        consent.signatures.append(g)
    return consent


def issuance_timings(n, now):
    """The issuance rows and their components for 2-of-2, 2-of-3 and 3-of-5."""
    from services import commitment_service, identity_service
    from services.access_service import APPROVAL_THRESHOLD_MET, threshold_check
    forget = identity_service._recover_message.cache_clear    # the recoveries kept by the process
    patient = ward_of_every_guardian()
    timing = {}
    first = measurement_consent(patient, GUARDIANS[:2], 2, now)
    g, sig = signed(first, 1)[0]
    if not identity_service.verify_identity(g, role="guardian", patient=patient).valid:
        raise Refused(f"Algorithm 5.1 refused {g}")
    timing["identity_verification_guardian_algorithm_5_1_s"] = timed(
        lambda: identity_service.verify_identity(g, role="guardian", now=now, patient=patient), n)

    def verify_approval(_):
        identity_service.recover_signer_v2(g, first.consent_id, first.commitment, sig)
        if not identity_service.verify_signature_v2(g, first.consent_id, first.commitment, sig,
                                                    address=identity_service.party_address(first, g)):
            raise Refused("the approval does not verify")
    timing["approval_signature_verification_s"] = timed(verify_approval, n, before=forget)

    for name, k, size in CONFIGURATIONS:
        consent = measurement_consent(patient, GUARDIANS[:size], k, now)
        timing[f"commitment_computation_{name}_s"] = timed(lambda: commitment_service.commit_consent(consent), n)
        consent = approved(measurement_consent(patient, GUARDIANS[:size], k, now), k)
        if threshold_check(consent)["result"] != APPROVAL_THRESHOLD_MET:
            raise Refused(f"the threshold check of {name} does not reach THRESHOLD-MET")
        timing[f"threshold_check_{name}_s"] = timed(lambda _: threshold_check(consent), n, before=forget)

    with scratch_database():
        consent = approved(measurement_consent(patient, GUARDIANS[:5], 3, now), 3)

        def unrecorded():
            consent.token_id = None
        timing["local_record_of_issuance_s"] = timed(lambda _: record_issuance(consent), n, before=unrecorded)
        for name, k, size in CONFIGURATIONS:
            def prepared():
                consent = measurement_consent(patient, GUARDIANS[:size], k, now)
                return consent, signed(consent, k)

            def issue(state):
                consent, approvals = state
                for did, signature in approvals:
                    count = approve(consent, did, signature)
                if count is None or count["result"] != APPROVAL_THRESHOLD_MET or not consent.token_id:
                    raise Refused(f"the issuance of {name} did not reach the local record of issuance")
            timing[f"issuance_off_chain_{name}_s"] = timed(issue, n, before=prepared)
    return timing, patient


# ---------------------------------------------------------------------------------------------------------
# The request path with the decision-rule proof verified locally (Section 7.6.2; decisions D22 and D27)
# ---------------------------------------------------------------------------------------------------------
NO_DECISION_BUILD = ("the decision circuit is not built in zk/build, or node is not found (bash zk/build_decision.sh), so "
                     "the row request_path_with_decision_proof_s cannot be measured; nothing is written")


def check_decision_build():
    """Stop before anything is timed when the decision-rule proof cannot be made on this machine."""
    from services import zk_decision_service
    if not zk_decision_service.decision_available():
        raise Refused(NO_DECISION_BUILD)


@contextlib.contextmanager
def decision_proof_on_trees(consent):
    """The request path of the mode without a chain with the decision-rule proof, for the row
    request_path_with_decision_proof_s and for nothing else. The application has no such path: without a chain it signs
    a statement over two roots of 0 and makes the one-predicate proof. For the duration, the two steps of
    services/request_service that do so are replaced: the statement of a request is built over the roots of a consent
    tree and a revocation tree held in memory, which hold `consent` at leaf 0, not revoked; and the proof step makes the
    decision-rule proof of that statement (zk_decision_service.prove_decision on the keys of zk/build) and gives
    zk_decision_service.verify_decision_proof to the release, which verifies it before any data are released. Every other
    step of submit_request is the application's own. A prover that gives no proof stops the measurement. Both steps are
    put back at the end."""
    from services import merkle_service, request_service, zk_decision_service as zd
    tree, revocations = merkle_service.ConsentTree([consent.commitment]), merkle_service.RevocationTree()

    def statement(consent, requester, purpose, context, scope, time):
        return zd.build_statement(consent, zd.tree_roots(tree, revocations), requester_did=requester, purpose=purpose,
                                  context=context, scope=scope, now_ts=time["unix"])

    def proof(consent, statement, signed, path=None):
        try:
            made = zd.prove_decision(statement, tree, revocations)
        except (zd.DecisionProofError, zd.ProofUnavailable) as error:
            raise Refused(f"the decision-rule prover gave no proof for a request of the measurement ({error}); nothing "
                          "is written") from None
        reference = {"nonce": statement["audit"]["nonce"], "signature": signed["signature"], "signer": signed["signer"]}
        return made, zd.verify_decision_proof, reference, None
    saved = request_service._request_statement, request_service._decision_proof
    request_service._request_statement, request_service._decision_proof = statement, proof
    try:
        yield
    finally:
        request_service._request_statement, request_service._decision_proof = saved


def decision_zkey_sha256():
    """The sha256 of zk/build/halah_decision.zkey, in hexadecimal: the proving key with which the row
    request_path_with_decision_proof_s was proved (decision D27). zk/build is not in the repository, so the output records
    it, and the final-run tool compares it with setup/zkey.sha256, the key of the run."""
    with open(os.path.join(ROOT, "zk", "build", "halah_decision.zkey"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def request_path_with_decision_proof(consent, signed_request, submit, n):
    """The row request_path_with_decision_proof_s, in seconds: N signed requests on `consent`, each submitted once
    (submit) with the decision-rule proof made and verified locally (decision_proof_on_trees). The requests are prepared
    and signed before the timing (signed_request), and the first is made before it. A request that is not granted with
    its proof verified stops the measurement."""
    with decision_proof_on_trees(consent):
        requests = [signed_request() for _ in range(n + 1)]

        def request():
            out = submit(*requests.pop())
            if out["outcome"] != "GRANTED" or out["proof_verified"] is not True:
                raise Refused("a request of the measurement with the decision-rule proof was not granted with its proof "
                              f"verified ({out.get('reason') or out['outcome']}); nothing is written")
        request()
        return timed(request, n)


# ---------------------------------------------------------------------------------------------------------
# The measurement
# ---------------------------------------------------------------------------------------------------------
def store_consent():
    """Consent f050c29a of the store, or the first consent of the store, or a consent made for the measurement and
    approved over its consent identifier (a record made before the commitment), with where it came from."""
    from database import consent_db
    from services import identity_service
    from services.consent_service import create_consent
    cons = consent_db.get(STORE_CONSENT) or next(iter(consent_db.CONSENTS.values()), None)
    if cons is not None:
        return cons, FROM_STORE
    now = datetime.datetime.now()
    cons = create_consent(ward_of_every_guardian(), REQUESTER, list(GUARDIANS[:2]), list(SCOPE), PURPOSE,
                          (now - datetime.timedelta(days=1)).isoformat(), (now + datetime.timedelta(days=30)).isoformat(),
                          threshold=2, context=CONTEXT)
    for g in cons.guardian_dids:
        sig, addr = identity_service.sign_consent(g, cons.consent_id)
        cons.signatures.append(g)
        cons.signature_data[g] = {"scheme": "EIP-712", "signer": addr, "signature": sig}
    cons.token_id = "SBT-LOCAL-" + cons.consent_id[:8]
    return cons, MADE_FOR_MEASUREMENT


def approval_over_c(consent):
    """One recorded guardian approval of `consent` and the check that the count of Algorithm 5.2 makes of it at every
    count and at every request (access_service.threshold_check, decisions D10 and D11): the verifier of
    identity_service.approval_verifier over the c the count verifies the approvals against (the current c of the
    record; the stored c of a consent that has ended), with the chain identifier and the key rule the count passes.
    Returns (signer, signature, check), where check(did, consent_id, signature) is called as threshold_check calls it,
    or None when the record holds no approval over c that the count verifies. A record without c carries approvals over
    its consent identifier (the older form), and None is returned for it: that form is never timed as this check."""
    from services import identity_service
    from services.access_service import threshold_check
    from services.did_resolver import canonical_did
    count = threshold_check(consent)
    if not count["commitment_recorded"] or count["commitment"] is None:
        return None
    counted = set(count["approvals_counted"])
    entries = getattr(consent, "signature_data", None) or {}
    check = identity_service.approval_verifier(consent, commitment=count["commitment"])
    for signer in dict.fromkeys(getattr(consent, "signatures", None) or []):
        entry = entries.get(signer) if isinstance(signer, str) and isinstance(entries, dict) else None
        if isinstance(entry, dict) and canonical_did(signer) in counted and check(signer, consent.consent_id,
                                                                                  entry.get("signature")):
            return signer, entry.get("signature"), check
    return None


def signature_recovery(cons, source, measurement):
    """What the row eip712_recover_s times: the consent, the approval and the check of approval_over_c, and where the
    consent comes from (signature_consent_source). The consent of the store when it holds an approval over c that the
    count verifies; otherwise `measurement`, the consent made for the measurement that the request path rows use
    (committed and approved over c), with the reason. Never an approval over the consent identifier."""
    from services.access_service import guardian_approvals
    found = approval_over_c(cons) if source == FROM_STORE else None
    if found is not None:
        return (cons,) + found, FROM_STORE
    if source != FROM_STORE:
        why = OVER_C_NO_STORE
    elif getattr(cons, "commitment", None) and guardian_approvals(cons):
        why = OVER_C_NOT_VERIFIED
    else:
        why = OVER_C_NO_APPROVAL
    found = approval_over_c(measurement)
    if found is None:
        raise Refused("the consent made for the measurement holds no approval over c that the count verifies, so the "
                      "row eip712_recover_s of Table 5.10 cannot be measured; nothing is written")
    return (measurement,) + found, why


def measure(n):
    """Every row, in seconds, with the consent of the store, the consent of the signature recovery row and where it
    comes from, and the patient of the issuance consents."""
    from services.access_service import evaluate_allow
    from services.identity_service import verify_signature, verify_vc, is_valid_did
    from services import commitment_service, data_vault, identity_service, key_store, request_service, time_source
    from services.consent_service import create_consent
    check_decision_build()        # the request path with the decision-rule proof: stop before anything is timed
    forget = identity_service._recover_message.cache_clear    # the recoveries kept by the process
    cons, source = store_consent()
    syntax_only = lambda d, role=None, now=None: is_valid_did(d)
    timing = {
        "decision_rule_s": timed(lambda: evaluate_allow(cons, "AU", verify_did=syntax_only), n * 50),
        "vc_verify_one_credential_s": timed(lambda: verify_vc(cons.requester_did, role="doctor"), n),
        "decision_rule_with_credential_and_signature_checks_s": timed(
            lambda: evaluate_allow(cons, "AU", verify_sig=verify_signature, verify_did=verify_vc), n),
    }

    # A consent made for the measurement, as the form and the guardian screen leave it: committed, approved by both
    # guardians over the commitment, with a token of the local ledger. Nothing of it is stored.
    now = datetime.datetime.now()
    treated = identity_service.verify_identity(cons.requester_did, role="doctor").claims.get("treatingClinicianOf") or ["did:patient:timing"]
    probe = create_consent(treated[0], cons.requester_did, ["did:parent:A", "did:parent:B"], ["Observation"], "Treatment",
                           (now - datetime.timedelta(days=1)).isoformat(), (now + datetime.timedelta(days=30)).isoformat(),
                           threshold=2, context="AU")
    commitment_service.commit_consent(probe)
    for g in probe.guardian_dids:
        sig, addr = identity_service.sign_consent_v2(g, probe.consent_id, probe.commitment)
        probe.signatures.append(g)
        probe.signature_data[g] = {"scheme": "EIP-712", "version": 2, "signer": addr, "signature": sig}
    probe.token_id = "SBT-LOCAL-" + probe.consent_id[:8]

    # The signature recovery row (Table 5.10): one approval over c checked as threshold_check checks it at every count
    # and every request, on the consent of the store when it holds one that the count verifies, else on this consent.
    (signed_consent, g, s, check), signature_source = signature_recovery(cons, source, probe)

    def recovery(_):
        if not check(g, signed_consent.consent_id, s):
            raise Refused("the approval over c does not verify")
    timing["eip712_recover_s"] = timed(recovery, n, before=forget)

    class _Ledger:                                     # the rows of the measurement are kept nowhere
        def log(self, **row):
            return row

        def get(self):
            return []

    class _Store:                                      # the record the release reads again before the vault (D13)
        def get(self, consent_id):
            return probe if consent_id == probe.consent_id else None

    vault = data_vault.DataVault(key_store.KeyStore(None), None)
    vault.seal(probe, {"Observation": [{"code": "8302-2", "value": 170}]})
    g0 = probe.guardian_dids[0]

    def signed_request():
        """One request prepared and signed by its requester (decision D5), with the demonstration key of this process."""
        prepared = request_service.prepare_request(probe, probe.requester_did, ["Observation"], "Treatment",
                                                   time=time_source.read_time(None))
        return prepared, identity_service.sign_request(probe.requester_did, prepared["typed_data"])[0]

    def submit(prepared, signature):
        return request_service.submit_request(probe, probe.requester_did, ["Observation"], "Treatment", prepared=prepared,
                                              signature=signature, vault=vault, audit=_Ledger(), save=lambda c: None,
                                              consent_store=_Store())

    requests = [signed_request() for _ in range(n + 1)]                 # prepared and signed before the timing starts
    request = lambda: submit(*requests.pop())                           # each signed request is submitted once
    assert request()["outcome"] == "GRANTED"
    timing["identity_verification_algorithm_5_1_s"] = timed(lambda: identity_service.verify_identity(cons.requester_did, role="doctor"), n)
    timing["eip712_recover_over_commitment_s"] = timed(lambda _: identity_service.verify_signature_v2(
        g0, probe.consent_id, probe.commitment, probe.signature_data[g0]["signature"]), n, before=forget)
    timing["request_path_without_chain_s"] = timed(request, n)
    timing["request_path_with_decision_proof_s"] = request_path_with_decision_proof(probe, signed_request, submit, n)

    issuance, patient = issuance_timings(n, now)
    timing.update(issuance)
    return timing, cons, source, signed_consent, signature_source, patient


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 tools/measure_local_timing.py",
                                     description="Local timings of Table 5.10, with the machine they were measured on.")
    parser.add_argument("--runs", type=int, default=None,
                        help=f"trials of each operation (default: N_RUNS, or {DEFAULT_RUNS})")
    parser.add_argument("--out", default=None,
                        help="the file to write (default: TIMING_OUT, or docs/final_check/metrics_local_<today>.json)")
    args = parser.parse_args(argv)
    n = args.runs if args.runs is not None else int(os.environ.get("N_RUNS") or DEFAULT_RUNS)
    if n < 1:
        parser.error("--runs must be at least 1")
    out = os.path.abspath(args.out or os.environ.get("TIMING_OUT")
                          or os.path.join(ROOT, "docs", "final_check", f"metrics_local_{datetime.date.today().isoformat()}.json"))
    sys.path.insert(0, ROOT)
    os.chdir(ROOT)
    # The modules of the measurement are loaded first: loading the chain client reads a local .env, whose chain
    # settings are then taken out below.
    from database import audit_db, consent_db                                                     # noqa: F401
    from services import (access_service, commitment_service, consent_service, credential_status,  # noqa: F401
                          data_vault, identity_service, key_store, request_service, state_service, time_source)
    # No chain access: the settings of a chain are taken out of this process, so the request path runs without one.
    for name in CHAIN_SETTINGS:
        os.environ.pop(name, None)
    env = environment()
    try:
        timing, cons, source, signed_consent, signature_source, patient = measure(n)
        summary = {k: summ(v) for k, v in timing.items()}
        rows = table_rows(summary, source, signature_source)
    except Refused as stop:
        print(f"The measurement stopped: {stop}.", file=sys.stderr)
        return 1
    res = {"collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "n_runs": n,
           "environment": env,
           "consent_id": cons.consent_id[:8], "consent_state": state_service.lifecycle_state(cons), "consent_source": source,
           "signature_consent_id": signed_consent.consent_id[:8], "signature_consent_source": signature_source,
           "issuance_patient": patient, "issuance_guardians": {name: list(GUARDIANS[:size]) for name, _, size in CONFIGURATIONS},
           "decision_zkey_sha256": decision_zkey_sha256(),
           "table_5_8": rows,
           "includes": {key: includes for key, _, includes in described(source, signature_source)},
           "timing_summary": summary, "timing": timing}
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("Environment:", env["statement"])
    for row in rows:
        print(f"  {row['row']}: median {row['median_ms']:.2f} ms, minimum {row['min_ms']:.2f} ms, "
              f"maximum {row['max_ms']:.2f} ms (n = {row['n']})")
    print("written", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
