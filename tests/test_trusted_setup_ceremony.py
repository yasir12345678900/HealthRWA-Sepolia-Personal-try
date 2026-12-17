"""The trusted-setup ceremony of the decision circuit (Chapter 7, point 8; decision D17): zk/verify_ceremony.js, which
verifies the final key of the ceremony and writes its record into zk/ceremony, and the key given to zk/build_decision.sh
as ZKEY.

snarkjs zkey verify alone accepts a key with no phase-two contribution. Its delta is then gamma, and with it anyone can
forge a proof that the verifier contract accepts. The verify script refuses such a key, a key of another circuit, a key
with fewer than two contributions besides the beacon and a key whose phase one is not the Hermez file of power 14; it
accepts the key of a ceremony on the Hermez file with two contributions and the beacon, and records it.

The keys of these tests are DEVELOPMENT keys made here on the r1cs of zk/build (groth16 setup, two contributions whose
entropy is given on the command line, a beacon of a fixed value), on each of two phase-one files:
  hermez       powersOfTau28_hez_final_14.ptau in zk/build/ceremony, where zk/ceremony/commands.txt downloads it. Without
               that file, or with a file of another blake2b, these tests are skipped with the reason.
  development  the development phase one of zk/build (bash zk/build_decision.sh). The same keys are then refused for their
               phase one, and every other check gives the result it gives on the Hermez file.
Skipped, with the reason, without Node, snarkjs 0.7.4 in zk/node_modules or the circuit builds of zk/build."""
import hashlib
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZK = os.path.join(ROOT, "zk")
BUILD = os.path.join(ZK, "build")
CLI = os.path.join(ZK, "node_modules", "snarkjs", "build", "cli.cjs")
SCRIPT = os.path.join(ZK, "verify_ceremony.js")
HERMEZ_BLAKE2B = ("eeefbcf7c3803b523c94112023c7ff89558f9b8e0cf5d6cdcba3ade60f168af4a181c9c21774b94fbae6c90411995f7d854d02ebd93fb"
                  "66043dbb06f17a831c1")       # published by the snarkjs README for powersOfTau28_hez_final_14.ptau
PHASE_ONE = {"hermez": os.path.join(BUILD, "ceremony", "powersOfTau28_hez_final_14.ptau"),
             "development": os.path.join(BUILD, "pot14_dev_final.ptau")}
R1CS = os.path.join(BUILD, "halah_decision.r1cs")
OTHER_R1CS = os.path.join(BUILD, "consent_validity.r1cs")      # another circuit: the one-predicate circuit of build_zk.sh
BEACON = "0102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20"
CHECKS = ("PHASE-ONE", "ZKEY-VERIFY", "CONTRIBUTIONS", "BEACON", "DELTA", "REPORTED")


def plain(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def blake2b(path):
    h = hashlib.blake2b()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def snarkjs(*args):
    r = subprocess.run(["node", CLI, *args], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, plain(r.stdout + r.stderr)
    return plain(r.stdout + r.stderr)


def shown_hash(output):
    """The Contribution Hash as snarkjs shows it to the contributor: the four lines below its title, kept as shown."""
    lines = output.splitlines()
    i = next(i for i, line in enumerate(lines) if "Contribution Hash:" in line)
    return "\n".join(lines[i + 1:i + 5])


def compact(shown):
    return re.sub(r"\s+", "", shown).lower()


def verify(*args):
    """Run zk/verify_ceremony.js: (exit code, {check: True for PASS, False for FAIL}, output)."""
    r = subprocess.run(["node", SCRIPT, *args], capture_output=True, text=True, timeout=600)
    out = r.stdout
    results = {m.group(2): m.group(1) == "PASS" for m in re.finditer(r"^(PASS|FAIL) ([A-Z-]+):", out, re.M)}
    return r.returncode, results, out


def record_args(keys, zkey, record, contributors=None, beacon=BEACON, other=False):
    """The arguments of record for the decision circuit, with the hashes the two contributions showed (those of the key
    of the other circuit when `other`)."""
    args = ["record", "--r1cs", R1CS, "--ptau", keys["ptau"], "--zkey", zkey]
    for role, shown in contributors or (("Contributor 1", keys["other_shown" if other else "shown"][0]),
                                         ("Contributor 2", keys["other_shown" if other else "shown"][1])):
        args += ["--contributor", role, shown]
    return args + ["--beacon", beacon, "--beacon-iterations", "10", "--beacon-source", "a value fixed for the test",
                   "--record", str(record)]


@pytest.fixture(scope="module", params=sorted(PHASE_ONE))
def phase_one(request):
    if shutil.which("node") is None:
        pytest.skip("Node is not installed: the keys are made and checked with snarkjs on Node")
    try:
        with open(os.path.join(ZK, "node_modules", "snarkjs", "package.json")) as f:
            version = json.load(f)["version"]
    except OSError:
        version = None
    if version != "0.7.4":
        pytest.skip("snarkjs 0.7.4 is not in zk/node_modules (found: %s): run bash zk/build_decision.sh" % version)
    if not os.path.exists(R1CS):
        pytest.skip("zk/build holds no build of the decision circuit: run bash zk/build_decision.sh")
    path = PHASE_ONE[request.param]
    if not os.path.exists(path):
        pytest.skip("%s is not there: %s" % (os.path.relpath(path, ROOT), "download it as zk/ceremony/commands.txt says"
                                                if request.param == "hermez" else "run bash zk/build_decision.sh"))
    if request.param == "hermez" and blake2b(path) != HERMEZ_BLAKE2B:
        pytest.skip("zk/build/ceremony/powersOfTau28_hez_final_14.ptau is not the Hermez file: its blake2b is not the "
                    "published one")
    return request.param, path


@pytest.fixture(scope="module")
def keys(phase_one, tmp_path_factory):
    """Development keys on the phase one: no contribution (0000), one (0001), two (0002), two and the beacon (final),
    one and the beacon (one_beacon); and a key of another circuit with two contributions and the beacon (other), when
    zk/build holds that circuit. With the hash each contribution showed."""
    name, ptau = phase_one
    d = tmp_path_factory.mktemp("ceremony_" + name)
    k = {"name": name, "ptau": ptau, **{n: str(d / ("halah_decision_%s.zkey" % n))
                                       for n in ("0000", "0001", "0002", "final", "one_beacon")}}
    snarkjs("groth16", "setup", R1CS, ptau, k["0000"])
    k["shown"] = [shown_hash(snarkjs("zkey", "contribute", k["0000"], k["0001"], "--name=Contributor 1",
                                     "-e=" + os.urandom(32).hex())),
                  shown_hash(snarkjs("zkey", "contribute", k["0001"], k["0002"], "--name=Contributor 2",
                                     "-e=" + os.urandom(32).hex()))]
    snarkjs("zkey", "beacon", k["0002"], k["final"], BEACON, "10", "-n=Final Beacon phase2")
    snarkjs("zkey", "beacon", k["0001"], k["one_beacon"], BEACON, "10", "-n=Final Beacon phase2")
    if os.path.exists(OTHER_R1CS):
        other = [str(d / ("other_%d.zkey" % i)) for i in range(4)]
        snarkjs("groth16", "setup", OTHER_R1CS, ptau, other[0])
        k["other_shown"] = [shown_hash(snarkjs("zkey", "contribute", other[i], other[i + 1], "--name=Contributor %d" % (i + 1),
                                               "-e=" + os.urandom(32).hex())) for i in (0, 1)]
        snarkjs("zkey", "beacon", other[2], other[3], BEACON, "10", "-n=Final Beacon phase2")
        k["other"] = other[3]
    return k


def test_the_commands_and_the_script_pin_the_same_phase_one_file():
    with open(os.path.join(ZK, "ceremony", "commands.txt")) as f:
        commands = f.read()
    with open(SCRIPT) as f:
        script = f.read()
    assert ("curl -fL -o zk/build/ceremony/powersOfTau28_hez_final_14.ptau "
            "https://circom.info/powersOfTau28_hez_final_14.ptau") in commands
    assert 'echo "%s  zk/build/ceremony/powersOfTau28_hez_final_14.ptau" | b2sum -c -' % HERMEZ_BLAKE2B in commands
    assert 'blake2b: "%s"' % HERMEZ_BLAKE2B in script


def test_a_key_with_two_contributions_and_the_beacon(keys, tmp_path):
    """On the Hermez file the key is accepted and its record written; on the development phase one the same key is
    refused for its phase one alone, and nothing is written."""
    record = tmp_path / "record"
    code, results, out = verify(*record_args(keys, keys["final"], record))
    if keys["name"] == "development":
        assert code == 1 and results == {c: c != "PHASE-ONE" for c in CHECKS}, out
        assert out.rstrip().endswith("CEREMONY KEY REFUSED: PHASE-ONE")
        assert not record.exists()
        return
    assert code == 0 and results == {c: True for c in CHECKS}, out
    assert "CEREMONY KEY ACCEPTED: record written to" in out
    assert sorted(os.listdir(record)) == ["halah_decision_ceremony.json", "halah_decision_verification_key.json"]
    rec = json.loads((record / "halah_decision_ceremony.json").read_text())
    assert rec["phase_one"] == {"file": "powersOfTau28_hez_final_14.ptau", "blake2b": HERMEZ_BLAKE2B, "power": 14}
    assert rec["circuit"]["r1cs_sha256"] == sha256(R1CS)
    assert (rec["circuit"]["constraints"], rec["circuit"]["public_inputs"]) == (8760, 7)
    assert [(c["number"], c["role"], c["hash"]) for c in rec["phase_two"]][:2] == [
        (1, "Contributor 1", compact(keys["shown"][0])), (2, "Contributor 2", compact(keys["shown"][1]))]
    beacon = rec["phase_two"][2]
    assert (beacon["number"], beacon["role"], beacon["beacon"]) == (
        3, "beacon", {"value": BEACON, "iterations_exp": 10, "source": "a value fixed for the test"})
    assert rec["final_zkey"] == {"file": "halah_decision_final.zkey", "sha256": sha256(keys["final"])}
    # the verification key written beside the record is the one snarkjs exports from the key, as zk/build_decision.sh does
    exported = tmp_path / "exported.json"
    snarkjs("zkey", "export", "verificationkey", keys["final"], str(exported))
    assert (record / "halah_decision_verification_key.json").read_bytes() == exported.read_bytes()
    assert rec["verification_key"] == {"file": "halah_decision_verification_key.json", "sha256": sha256(exported)}
    assert rec["checks"] == list(CHECKS)


def test_a_key_of_another_circuit_is_refused(keys, tmp_path):
    if "other" not in keys:
        pytest.skip("zk/build holds no build of the one-predicate circuit: run bash zk/build_zk.sh")
    code, results, out = verify(*record_args(keys, keys["other"], tmp_path / "record", other=True))
    assert code == 1 and not results["ZKEY-VERIFY"], out
    assert results == {c: c != "ZKEY-VERIFY" and (c != "PHASE-ONE" or keys["name"] == "hermez") for c in CHECKS}, out
    assert not (tmp_path / "record").exists()


def test_a_key_with_no_contribution_is_refused_although_snarkjs_zkey_verify_accepts_it(keys, tmp_path):
    code, results, out = verify(*record_args(keys, keys["0000"], tmp_path / "record"))
    assert code == 1 and results["ZKEY-VERIFY"], out
    assert {c for c, ok in results.items() if not ok} == {"CONTRIBUTIONS", "BEACON", "DELTA", "REPORTED"} | (
        {"PHASE-ONE"} if keys["name"] == "development" else set()), out
    assert "FAIL DELTA: delta of the key is gamma: anyone can forge a proof" in out
    assert not (tmp_path / "record").exists()
    exported = tmp_path / "vk.json"
    snarkjs("zkey", "export", "verificationkey", keys["0000"], str(exported))
    vk = json.loads(exported.read_text())
    assert vk["vk_delta_2"] == vk["vk_gamma_2"]          # why it must be refused


def test_hashes_other_than_those_the_contributors_reported_and_another_beacon_are_refused(keys, tmp_path):
    swapped = (("Contributor 1", keys["shown"][1]), ("Contributor 2", keys["shown"][0]))
    code, results, out = verify(*record_args(keys, keys["final"], tmp_path / "record", contributors=swapped,
                                             beacon="ff" * 32))
    assert code == 1, out
    assert {c for c, ok in results.items() if not ok} == {"REPORTED", "BEACON"} | (
        {"PHASE-ONE"} if keys["name"] == "development" else set()), out
    assert "the key does not hold the hash reported by Contributor 1, Contributor 2" in out
    assert not (tmp_path / "record").exists()


def test_the_checks_of_the_key_alone_that_zk_build_decision_sh_runs(keys):
    def check_key(zkey):
        r = subprocess.run(["node", SCRIPT, "check-key", "--ptau", keys["ptau"], "--zkey", zkey],
                           capture_output=True, text=True, timeout=120)
        return r.returncode, {c for c in re.findall(r"^FAIL ([A-Z-]+):", r.stdout, re.M)}
    phase = {"PHASE-ONE"} if keys["name"] == "development" else set()
    assert check_key(keys["final"]) == ((1, phase) if phase else (0, set()))
    assert check_key(keys["0000"]) == (1, {"CONTRIBUTIONS", "BEACON", "DELTA"} | phase)
    assert check_key(keys["one_beacon"]) == (1, {"CONTRIBUTIONS"} | phase)         # one contribution besides the beacon
    assert check_key(keys["0002"]) == (1, {"BEACON"} | phase)                       # two contributions, no beacon


def _build_in_a_copy(tmp_path, ptau, zkey):
    """zk/build_decision.sh run with PTAU and ZKEY in a copy of zk, so that nothing of the repository is written: the
    verifier it exports goes to <tmp_path>/contracts, beside the copy."""
    copy = tmp_path / "zk"
    copy.mkdir()
    for name in ("build_decision.sh", "halah_decision.circom", "verify_ceremony.js"):
        shutil.copy(os.path.join(ZK, name), copy / name)
    os.symlink(os.path.join(ZK, "node_modules"), copy / "node_modules")
    (tmp_path / "contracts").mkdir()
    env = dict(os.environ, PTAU=ptau, ZKEY=zkey)
    env.pop("DEPTH", None)
    return subprocess.run(["bash", str(copy / "build_decision.sh")], capture_output=True, text=True, timeout=900, env=env,
                          cwd=str(tmp_path))


def test_zk_build_decision_sh_refuses_a_given_key_with_no_contribution(keys, tmp_path):
    before = sha256(os.path.join(ROOT, "contracts", "HalahDecisionVerifier.sol"))
    r = _build_in_a_copy(tmp_path, keys["ptau"], keys["0000"])
    out = plain(r.stdout + r.stderr)
    assert r.returncode != 0, out
    assert "ZK DECISION BUILD FAILED: the given key is not the key of the ceremony" in out
    assert "FAIL DELTA: delta of the key is gamma" in out and "FAIL CONTRIBUTIONS" in out
    assert not (tmp_path / "zk" / "build" / "halah_decision.zkey").exists()
    assert not (tmp_path / "contracts" / "HalahDecisionVerifier.sol").exists()
    assert sha256(os.path.join(ROOT, "contracts", "HalahDecisionVerifier.sol")) == before


def test_zk_build_decision_sh_installs_the_key_of_a_ceremony_only_on_the_hermez_file(keys, tmp_path):
    before = sha256(os.path.join(ROOT, "contracts", "HalahDecisionVerifier.sol"))
    r = _build_in_a_copy(tmp_path, keys["ptau"], keys["final"])
    out = plain(r.stdout + r.stderr)
    build = tmp_path / "zk" / "build"
    if keys["name"] == "development":
        assert r.returncode != 0, out
        assert "FAIL PHASE-ONE" in out and "ZK DECISION BUILD FAILED: the given key is not the key of the ceremony" in out
        assert not (build / "halah_decision.zkey").exists()
        assert not (tmp_path / "contracts" / "HalahDecisionVerifier.sol").exists()
    else:
        assert r.returncode == 0 and "ZK DECISION BUILD OK" in out, out
        assert sha256(build / "halah_decision.zkey") == sha256(keys["final"])
        exported = tmp_path / "exported.json"
        snarkjs("zkey", "export", "verificationkey", keys["final"], str(exported))
        assert (build / "halah_decision_verification_key.json").read_bytes() == exported.read_bytes()
        assert (tmp_path / "contracts" / "HalahDecisionVerifier.sol").exists()
        assert "CEREMONY KEY ACCEPTED" in (build / "halah_decision_setup.txt").read_text()
    assert sha256(os.path.join(ROOT, "contracts", "HalahDecisionVerifier.sol")) == before
