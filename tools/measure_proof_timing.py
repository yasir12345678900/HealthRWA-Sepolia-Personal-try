"""Proving and verification times of Table 7.5, measured per process as the application makes a proof and in one process
with the keys loaded once, with the machine they were measured on (Chapter 7, point 12; decision D27). No chain access:
nothing is sent, and nothing is written to the ledger, the consent store or the database of the application.
Run:  python3 tools/measure_proof_timing.py --out <file>                (1,000 runs of each circuit)
      python3 tools/measure_proof_timing.py --runs 2 --out <file>       (a short run, for the tests)
--runs is the number of runs of each circuit (default 1,000, and at least 2, since the first run of the one process is
reported apart). --out is required: the file of the figures is written only where it is named.

The circuits are those of Table 7.5: the one-predicate circuit (zk/consent_validity.circom) as the baseline, and the
decision-rule circuit (zk/halah_decision.circom) at the deployed tree depth 16 and at depth 8. For each circuit:
  per process   N proofs and N verifications made as the application makes them, each in a Node process of its own,
                timed from the Python call to its return. The decision-rule circuit: zk_decision_service.run_prover (the
                prover step of Algorithm 7.2, node zk/prove_decision.js) on the circuit inputs of a fresh request, assembled
                before the timing, then verify_decision_proof (node zk/verify_decision.js) of that proof. The one-predicate
                circuit: zk_service.generate_proof (node zk/prove.js, which computes the commitment with circomlibjs before
                it proves) and zk_service.verify_proof (node zk/verify.js). These are the rows of Table 7.5 measured again,
                and each includes the fixed cost that each process pays again: the start of the process, the loading of
                snarkjs and of the keys, the BN254 curve built with its worker threads, and the end of the process.
  one process   node zk/time_proof.js run once with N runs on the inputs of one request: Node start, loading snarkjs and
                loading the keys, once; then the witness generation, the proving and the verification of each run, the
                first run reported apart from runs 2 to N. The whole Node process is also timed from the call.
Each row is the median, the mean, the minimum and the maximum over its runs, with what it includes. The output also holds
the number of constraints of each circuit (from the header of its r1cs file), its public inputs, the size of a proof and of
its public inputs as passed to the verifier contract (ABI-encoded), the sha256 of its proving and verification keys, and
the machine: processor and cores, memory, operating system, Python, Node and snarkjs, the git commit and the date, with one
sentence in the form of Section 7.5.2. The figures belong to the keys of zk/build: when the keys change (the setup of
decision D17), they are measured again on the new keys.
It needs the three builds in zk/build (bash zk/build_zk.sh; bash zk/build_decision.sh; DEPTH=8 bash zk/build_decision.sh)
and Node with snarkjs in zk/node_modules. The measurement stops with a sentence, and writes nothing, when a circuit is not
built, or a proof is refused or does not verify, so that no row is missing without notice.
The consents are made for the measurement and kept nowhere: the decision-rule consent is committed and placed at leaf 3 of
a consent tree of six leaves whose leaf 1 is revoked, and requested within its window, its role, purpose, context and
scope, as tests/test_zk_decision.py makes it."""
import argparse
import datetime
import hashlib
import json
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tools.measure_local_timing import environment, summ  # noqa: E402

DEFAULT_RUNS = 1000
ZK = os.path.join(ROOT, "zk")
BUILD = os.path.join(ZK, "build")
REQUESTER = "did:hospital:001"
REQUEST = dict(role="doctor", purpose="Treatment", context="AU", scope=["Observation"])
# key, row of Table 7.5, circuit name in zk/build, tree depth (None for the one-predicate circuit), the build command
CIRCUITS = (("one_predicate", "One-predicate circuit", "consent_validity", None, "bash zk/build_zk.sh"),
            ("decision_depth_16", "Decision-rule circuit, depth 16", "halah_decision", 16, "bash zk/build_decision.sh"),
            ("decision_depth_8", "Decision-rule circuit, depth 8", "halah_decision_d8", 8, "DEPTH=8 bash zk/build_decision.sh"))

# What each timing includes (decision D27).
PER_PROCESS = {
    "prove": ("Groth16 proof generation, a process for each proof",
              {"one_predicate": "zk_service.generate_proof as the application calls it, a Node process started for the "
                                "proof (node zk/prove.js): the fixed cost that each process pays again (node started, "
                                "snarkjs and circomlibjs loaded, the wasm and the zkey read from zk/build, the wasm "
                                "compiled into the witness calculator, the BN254 curve built and its worker threads "
                                "started, and the process ended), the commitment computed with circomlibjs, the witness "
                                "computed and the proof made (snarkjs groth16.fullProve), and the proof printed and read "
                                "back",
               "decision": "zk_decision_service.run_prover as the request path calls it (the prover step of Algorithm "
                           "7.2), a Node process started for the proof (node zk/prove_decision.js): the fixed cost that "
                           "each process pays again (node started, snarkjs loaded, the wasm and the zkey read from "
                           "zk/build, the wasm compiled into the witness calculator, the BN254 curve built and its worker "
                           "threads started, and the process ended), the witness computed and the proof made (snarkjs "
                           "groth16.fullProve), and the proof printed and read back; the circuit inputs of a fresh request "
                           "(Algorithm 7.1 and the two Merkle paths) assembled before the timing"}),
    "verify": ("Groth16 proof verification, a process for each verification",
               {"one_predicate": "zk_service.verify_proof as the application calls it, a Node process started for the "
                                 "verification (node zk/verify.js): the fixed cost that each process pays again (node "
                                 "started, snarkjs loaded, the verification key read, the BN254 curve built and its worker "
                                 "threads started, and the process ended), the proof verified (snarkjs groth16.verify), and "
                                 "the answer read back",
                "decision": "zk_decision_service.verify_decision_proof, a Node process started for the verification (node "
                            "zk/verify_decision.js): the fixed cost that each process pays again (node started, snarkjs "
                            "loaded, the verification key read, the BN254 curve built and its worker threads started, and "
                            "the process ended), the proof verified (snarkjs groth16.verify), and the answer read back"}),
}
ONE_PROCESS = (   # key in the output of zk/time_proof.js, row, what it includes
    ("node_start_ms", "one process, Node start (once)",
     "from the start of the Node process (performance.timeOrigin) to the first line of zk/time_proof.js"),
    ("load_snarkjs_ms", "one process, loading snarkjs (once)", "require('snarkjs') with its dependencies"),
    ("load_keys_ms", "one process, loading the keys (once)",
     "the wasm, the proving key (zkey) and the verification key read from zk/build into memory, and the wasm compiled "
     "into the witness calculator"),
    ("first_witness_ms", "one process, first run, witness generation",
     "the witness computed by the calculator already compiled; the first run of the process"),
    ("first_prove_ms", "one process, first run, proving",
     "snarkjs groth16.prove on the zkey and the witness in memory; the first run, which also builds the BN254 curve "
     "and its worker threads, kept for the later runs"),
    ("first_verify_ms", "one process, first run, verification",
     "snarkjs groth16.verify with the verification key in memory; the first run"),
    ("witness_ms", "one process, witness generation, runs 2 to N",
     "the witness computed by the calculator already compiled, as snarkjs wtns.calculate computes it"),
    ("prove_ms", "one process, proving, runs 2 to N",
     "snarkjs groth16.prove on the zkey and the witness in memory, the zkey's sections parsed in each run"),
    ("verify_ms", "one process, verification, runs 2 to N",
     "snarkjs groth16.verify of the proof with the verification key in memory; every proof verified"),
    ("process_ms", "one process, the whole Node process of N runs",
     "subprocess.run of node zk/time_proof.js, timed by this script from the call to its return"),
)


class Refused(RuntimeError):
    """A step of the measurement failed: it stops rather than report a figure it did not measure."""


# ---------------------------------------------------------------------------------------------------------
# The circuits: their files, constraints, keys and the size of a proof
# ---------------------------------------------------------------------------------------------------------
def files(name):
    """The files of a circuit in zk/build, as zk/time_proof.js reads them, with its r1cs."""
    if name == "consent_validity":
        found = {"wasm": "consent_validity_js/consent_validity.wasm", "zkey": "consent_validity.zkey",
                 "verification_key": "verification_key.json"}
    else:
        found = {"wasm": os.path.join(name + "_js", name + ".wasm"), "zkey": name + ".zkey",
                 "verification_key": name + "_verification_key.json"}
    found["r1cs"] = name + ".r1cs"
    return {part: os.path.join(BUILD, path) for part, path in found.items()}


def r1cs_header(path):
    """The header section (section type 1) of an r1cs file in the binary format of circom: the field size, the wires,
    the outputs, the public and private inputs, the labels and the constraints."""
    with open(path, "rb") as f:
        if f.read(4) != b"r1cs":
            raise Refused(f"{os.path.relpath(path, ROOT)} is not an r1cs file")
        _version, sections = struct.unpack("<II", f.read(8))
        for _ in range(sections):
            kind, size = struct.unpack("<IQ", f.read(12))
            if kind != 1:
                f.seek(size, os.SEEK_CUR)
                continue
            n8 = struct.unpack("<I", f.read(4))[0]
            f.seek(n8, os.SEEK_CUR)                                   # the prime of the field
            wires, outputs, public, private, labels, constraints = struct.unpack("<IIIIQI", f.read(28))
            return {"constraints": constraints, "wires": wires, "outputs": outputs, "public_inputs": public,
                    "private_inputs": private, "labels": labels, "field_bytes": n8}
    raise Refused(f"{os.path.relpath(path, ROOT)} has no header section")


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def proof_size(proof):
    """The bytes of a proof (a, b, c) and of its public inputs as they are passed to verifyProof of the verifier
    contract, ABI-encoded."""
    from eth_abi import encode
    from services.zk_decision_service import solidity_calldata
    a, b, c, signals = solidity_calldata(proof)
    return (len(encode(["uint256[2]", "uint256[2][2]", "uint256[2]"], [a, b, c])),
            len(encode([f"uint256[{len(signals)}]"], [signals])))


def snarkjs_version():
    try:
        with open(os.path.join(ZK, "node_modules", "snarkjs", "package.json"), encoding="utf-8") as f:
            return json.load(f)["version"]
    except (OSError, ValueError, KeyError):
        return None


def check_builds():
    """Stop with a sentence when Node, snarkjs or a build of Table 7.5 is missing."""
    from services import zk_decision_service as zd, zk_service
    if snarkjs_version() is None:
        raise Refused("snarkjs is not installed in zk/node_modules (bash zk/build_decision.sh installs it)")
    for _, row, name, depth, command in CIRCUITS:
        built = zk_service.zk_available() if depth is None else zd.decision_available(depth)
        if not built or not all(os.path.exists(path) for path in files(name).values()):
            raise Refused(f"the {row} is not built in zk/build, or node is not found: run {command}")


# ---------------------------------------------------------------------------------------------------------
# The consents of the measurement and the inputs of their proofs
# ---------------------------------------------------------------------------------------------------------
def measurement_consent(consent_id):
    """A consent made for the measurement, its window around now, committed; it is stored nowhere."""
    from models.consent import Consent
    from services import commitment_service
    now = datetime.datetime.now()
    consent = Consent(consent_id=consent_id, patient_did="did:patient:timing", requester_did=REQUESTER,
                      guardian_dids=["did:parent:A", "did:parent:B"], purpose=REQUEST["purpose"],
                      scope=list(REQUEST["scope"]), threshold=2,
                      start_date=(now - datetime.timedelta(days=1)).isoformat(),
                      expiry_date=(now + datetime.timedelta(days=30)).isoformat(), jurisdiction=REQUEST["context"])
    commitment_service.commit_consent(consent)
    return consent


class DecisionCircuit:
    """The decision-rule circuit of one tree depth, proved and verified as the request path does."""

    def __init__(self, depth):
        from services import commitment_service as cs, merkle_service as ms
        self.depth = depth
        self.consent = measurement_consent(f"proof-timing-depth-{depth}")
        self.tree = ms.ConsentTree([cs.poseidon([7, i]) for i in range(3)], depth=depth)
        self.tree.append(self.consent.commitment)
        for i in range(2):
            self.tree.append(cs.poseidon([8, i]))
        self.revocations = ms.RevocationTree([1], depth=depth)

    def inputs(self):
        """The circuit inputs of a fresh request (Algorithm 7.1, a fresh request tag, and the two Merkle paths)."""
        from services import zk_decision_service as zd
        statement = zd.build_statement(self.consent, zd.tree_roots(self.tree, self.revocations), requester_did=REQUESTER,
                                       **REQUEST)
        inputs, predicates = zd.assemble_witness(statement, self.tree, self.revocations)
        failed = [name for name, held in predicates.items() if not held]
        if failed:
            raise Refused(f"the request of the measurement fails {', '.join(failed)} at depth {self.depth}")
        return inputs

    def prove(self, inputs):
        from services import zk_decision_service as zd
        try:
            return zd.run_prover(inputs, self.depth)
        except (zd.DecisionProofError, zd.ProofUnavailable) as error:
            raise Refused(f"the prover of depth {self.depth} gave no proof: {error}") from None

    @staticmethod
    def verify(proof):
        from services import zk_decision_service as zd
        return zd.verify_decision_proof(proof)


class OnePredicateCircuit:
    """The one-predicate circuit, proved and verified as services/zk_service does."""

    def __init__(self):
        from services import zk_service
        self.consent = measurement_consent("proof-timing-one-predicate")
        zk_service.ensure_secret(self.consent)

    def inputs(self):
        return None                                   # zk/prove.js makes the inputs from the consent itself

    def prove(self, _):
        from services import zk_service, zk_decision_service as zd
        try:
            proof = zk_service.generate_proof(self.consent)
        except subprocess.TimeoutExpired:
            # the text of the exception holds the command line, and with it the secret of the consent: it is not passed on
            raise Refused("the one-predicate prover gave no proof: it did not answer in time") from None
        except (RuntimeError, OSError, ValueError, KeyError) as error:
            # the line that names the refusal, the one run_prover keeps (zk_decision_service.refusal_line)
            raise Refused("the one-predicate prover gave no proof: %s"
                          % (zd.refusal_line(error) or type(error).__name__)) from None
        if proof.get("mode") != "groth16":
            raise Refused("the one-predicate prover gave no Groth16 proof")
        return proof

    @staticmethod
    def verify(proof):
        from services import zk_service
        return zk_service.verify_proof(proof)

    def one_process_inputs(self, proof):
        """The inputs of zk/time_proof.js: those zk/prove.js gave the prover for `proof`, the commitment computed here
        and compared with the one circomlibjs computed."""
        from services import commitment_service as cs, zk_service
        expiry = zk_service._expiry_ts(self.consent)
        commitment = str(cs.poseidon([int(self.consent.zk_secret), expiry]))
        if commitment != proof["commitment"]:
            raise Refused("the commitment computed here differs from the one of zk/prove.js")
        return {"secret": self.consent.zk_secret, "expiry": str(expiry), "commitment": commitment,
                "now": str(proof["now"])}


# ---------------------------------------------------------------------------------------------------------
# The measurement
# ---------------------------------------------------------------------------------------------------------
def per_process(circuit, n):
    """N proofs and N verifications, each in a process of its own, in seconds; the inputs of each request are made
    before its timing. Every proof must verify. Returns (prove times, verify times, the inputs and proof of the last
    run)."""
    proving, verifying = [], []
    for _ in range(n):
        inputs = circuit.inputs()
        t0 = time.perf_counter()
        proof = circuit.prove(inputs)
        t1 = time.perf_counter()
        verified = circuit.verify(proof)
        t2 = time.perf_counter()
        if verified is not True:
            raise Refused("a proof made for the measurement does not verify")
        proving.append(t1 - t0)
        verifying.append(t2 - t1)
    return proving, verifying, inputs, proof


def one_process(name, n, inputs):
    """node zk/time_proof.js with N runs on one set of circuit inputs, and the time of the whole process from the call."""
    t0 = time.perf_counter()
    try:
        done = subprocess.run(["node", os.path.join(ZK, "time_proof.js"), name, str(n), json.dumps(inputs)],
                              capture_output=True, text=True, cwd=ZK, timeout=300 + 120 * n)
    except (OSError, subprocess.TimeoutExpired) as error:
        # the text of the exception holds the command line, and with it the witness: it is not passed on
        raise Refused(f"zk/time_proof.js did not run for {name}: {type(error).__name__}") from None
    elapsed = time.perf_counter() - t0
    if done.returncode != 0:
        raise Refused(f"zk/time_proof.js failed for {name}: {(done.stderr.strip().splitlines() or ['no output'])[-1]}")
    try:
        out = json.loads(done.stdout)
        later = out["later_runs"]
        if out["circuit"] != name or out["runs"] != n or any(len(later[k]) != n - 1 for k in ("witness_ms", "prove_ms", "verify_ms")):
            raise ValueError("not the runs asked for")
    except (ValueError, KeyError, TypeError) as error:
        raise Refused(f"zk/time_proof.js printed no timing for {name}: {error}") from None
    out["process_ms"] = elapsed * 1000
    return out


def ms_summary(values_ms):
    """summ over times given in milliseconds."""
    return summ([v / 1000 for v in values_ms])


def single(value_ms):
    return summ([value_ms / 1000])


def measure(n):
    """Every circuit of Table 7.5, per process and in one process. Returns (circuits, rows, raw timings)."""
    check_builds()
    circuits, rows, raw = [], [], {}
    for key, label, name, depth, _ in CIRCUITS:
        circuit = OnePredicateCircuit() if depth is None else DecisionCircuit(depth)
        proving, verifying, inputs, proof = per_process(circuit, n)
        if depth is None:
            inputs = circuit.one_process_inputs(proof)
        single_process = one_process(name, n, inputs)
        paths = files(name)
        header = r1cs_header(paths["r1cs"])
        with open(paths["verification_key"], encoding="utf-8") as f:
            verification_key = json.load(f)
        proof_bytes, public_bytes = proof_size(proof)
        if len(proof["publicSignals"]) != verification_key["nPublic"]:
            raise Refused(f"the proof of the {label} has not the public inputs of its verification key")
        facts = {"key": key, "row": label, "circuit": name, "tree_depth": depth, **header,
                 "public_signals": verification_key["nPublic"], "proof_bytes": proof_bytes,
                 "public_signals_bytes": public_bytes, "zkey_sha256": sha256(paths["zkey"]),
                 "verification_key_sha256": sha256(paths["verification_key"])}
        if depth is not None:
            facts["consent"] = (f"made for the measurement, committed, at leaf 3 of a consent tree of depth {depth} with "
                                "six leaves, leaf 1 revoked; a fresh request tag for each proof made per process, and "
                                "the inputs of one request for the one process")
        else:
            facts["consent"] = "made for the measurement, with a secret of its own and its expiry 30 days ahead"
        circuits.append(facts)
        kind = "one_predicate" if depth is None else "decision"
        for stage, times in (("prove", proving), ("verify", verifying)):
            row, includes = PER_PROCESS[stage][0], PER_PROCESS[stage][1][kind]
            rows.append({"row": f"{label}, {row}", "key": f"{key}_{stage}_per_process", "includes": includes,
                         "constraints": header["constraints"], "proof_bytes": proof_bytes, **summ(times)})
            raw[f"{key}_{stage}_per_process_s"] = times
        values = dict(single_process, first_witness_ms=single_process["first_run"]["witness_ms"],
                      first_prove_ms=single_process["first_run"]["prove_ms"],
                      first_verify_ms=single_process["first_run"]["verify_ms"], **single_process["later_runs"])
        for stage, row, includes in ONE_PROCESS:
            figure = ms_summary(values[stage]) if isinstance(values[stage], list) else single(values[stage])
            rows.append({"row": f"{label}, {row}", "key": f"{key}_{stage[:-3]}_one_process", "includes": includes,
                         "constraints": header["constraints"], "proof_bytes": proof_bytes, **figure})
        raw[f"{key}_one_process_ms"] = single_process
    return circuits, rows, raw


def statement(env):
    """One sentence for the table, in the form of Section 7.5.2, with the version of snarkjs. A build with tracked files
    changed from its commit says how many."""
    commit = (env.get("git_commit") or "unknown")[:7]
    changed = env.get("git_tracked_files_changed") or 0
    if changed > 0:
        commit += f" with {changed} tracked file{'' if changed == 1 else 's'} changed"
    return (f"{env.get('cores')} cores of {env.get('processor') or 'an unnamed processor'} and "
            f"{env.get('memory_gib')} GiB of memory, running {env.get('operating_system')}, "
            f"Node.js {env.get('node') or '(not found)'} with snarkjs {env.get('snarkjs') or '(not found)'}, and "
            f"Python {env.get('python')}; build {commit}, measured on {env.get('date')}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 tools/measure_proof_timing.py",
                                     description="Proving and verification times of Table 7.5, per process and in one "
                                                 "process, with the machine they were measured on.")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS,
                        help=f"runs of each circuit (default {DEFAULT_RUNS}; at least 2)")
    parser.add_argument("--out", required=True, help="the file to write")
    args = parser.parse_args(argv)
    if args.runs < 2:
        parser.error("--runs must be at least 2: the first run of the one process is reported apart")
    out = os.path.abspath(args.out)
    os.chdir(ROOT)
    env = environment()
    env["snarkjs"] = snarkjs_version()
    env["statement"] = statement(env)
    try:
        circuits, rows, raw = measure(args.runs)
    except Refused as stop:
        print(f"The measurement stopped: {stop}.", file=sys.stderr)
        return 1
    res = {"collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "n_runs": args.runs,
           "environment": env, "circuits": circuits, "table_7_5": rows,
           "includes": {row["key"]: row["includes"] for row in rows}, "timing": raw}
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("Environment:", env["statement"])
    for c in circuits:
        print(f"  {c['row']}: {c['constraints']} constraints, {c['public_signals']} public signals, a proof of "
              f"{c['proof_bytes']} bytes")
    for row in rows:
        if row["n"] == 1:
            print(f"  {row['row']}: {row['median_ms']:.2f} ms")
        else:
            print(f"  {row['row']}: median {row['median_ms']:.2f} ms, minimum {row['min_ms']:.2f} ms, "
                  f"maximum {row['max_ms']:.2f} ms (n = {row['n']})")
    print("written", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
