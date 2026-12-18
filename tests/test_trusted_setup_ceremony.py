"""The trusted-setup ceremony of the decision circuit (Chapter 7, point 8; decision D17): zk/verify_ceremony.js, which
verifies the final key of the ceremony and writes its record into zk/ceremony, and the key given to zk/build_decision.sh
as ZKEY.

snarkjs zkey verify alone accepts a key with no phase-two contribution. Its delta is then gamma, and with it anyone can
forge a proof that the verifier contract accepts. The verify script refuses such a key, a key of another circuit, a key
with fewer than two contributions besides the beacon and a key whose phase one is not the Hermez file of power 14 (its
published blake2b, decision Q10, which the download step of zk/ceremony/commands.txt also checks); it accepts the key of a
ceremony on the Hermez file with two contributions and the beacon, and records it. In record it also refuses an r1cs other
than that of the decision circuit of depth 16, two contributions with the same role, and a folder that already holds a
record or a verification key unless --replace is given; it writes the record before the verification key.

The keys of these tests are DEVELOPMENT keys made here on the r1cs of zk/build (groth16 setup, two contributions whose
entropy is given on the command line, a beacon of a fixed value), on each of two phase-one files:
  hermez       powersOfTau28_hez_final_14.ptau in zk/build/ceremony, where zk/ceremony/commands.txt downloads it. Without
               that file, or with a file of another blake2b, these tests are skipped with the reason.
  development  the development phase one of zk/build (bash zk/build_decision.sh). The same keys are then refused for their
               phase one, and every other check gives the result it gives on the Hermez file.
The writing of the record is tested on the development phase one too, with a copy of the script whose pinned blake2b is
that of the development file; the script itself keeps the published one.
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
D8_R1CS = os.path.join(BUILD, "halah_decision_d8.r1cs")         # the same circuit at depth 8 (DEPTH=8 bash zk/build_decision.sh)
OTHER_R1CS = os.path.join(BUILD, "consent_validity.r1cs")      # another circuit: the one-predicate circuit of build_zk.sh
BEACON = "0102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f20"
CHECKS = ("PHASE-ONE", "CIRCUIT", "ZKEY-VERIFY", "CONTRIBUTIONS", "BEACON", "DELTA", "REPORTED")
RECORD_FILES = ["halah_decision_ceremony.json", "halah_decision_verification_key.json"]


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


def verify(*args, script=SCRIPT):
    """Run zk/verify_ceremony.js (or `script`): (exit code, {check: True for PASS, False for FAIL}, output)."""
    r = subprocess.run(["node", script, *args], capture_output=True, text=True, timeout=600)
    out = r.stdout
    results = {m.group(2): m.group(1) == "PASS" for m in re.finditer(r"^(PASS|FAIL) ([A-Z-]+):", out, re.M)}
    return r.returncode, results, out


def record_args(keys, zkey, record, contributors=None, beacon=BEACON, other=False, r1cs=R1CS,
                source="a value fixed for the test"):
    """The arguments of record for the decision circuit, with the hashes the two contributions showed (those of the key
    of the other circuit when `other`)."""
    args = ["record", "--r1cs", r1cs, "--ptau", keys["ptau"], "--zkey", zkey]
    for role, shown in contributors or (("Contributor 1", keys["other_shown" if other else "shown"][0]),
                                         ("Contributor 2", keys["other_shown" if other else "shown"][1])):
        args += ["--contributor", role, shown]
    return args + ["--beacon", beacon, "--beacon-iterations", "10", "--beacon-source", source, "--record", str(record)]


def pinned_copy(tmp_path, ptau):
    """zk/verify_ceremony.js in a copy whose pinned blake2b is that of `ptau`, beside a link to zk/node_modules: on the
    development phase one the copy accepts what the script accepts on the Hermez file (on the Hermez file it is the script
    itself). Every other check is the script's own."""
    copy = tmp_path / "pinned"
    copy.mkdir()
    with open(SCRIPT) as f:
        script = f.read()
    assert script.count(HERMEZ_BLAKE2B) == 1
    (copy / "verify_ceremony.js").write_text(script.replace(HERMEZ_BLAKE2B, blake2b(ptau)))
    os.symlink(os.path.join(ZK, "node_modules"), copy / "node_modules")
    return str(copy / "verify_ceremony.js")


def need_snarkjs():
    if shutil.which("node") is None:
        pytest.skip("Node is not installed: the keys are made and checked with snarkjs on Node")
    try:
        with open(os.path.join(ZK, "node_modules", "snarkjs", "package.json")) as f:
            version = json.load(f)["version"]
    except OSError:
        version = None
    if version != "0.7.4":
        pytest.skip("snarkjs 0.7.4 is not in zk/node_modules (found: %s): run bash zk/build_decision.sh" % version)


@pytest.fixture(scope="module", params=sorted(PHASE_ONE))
def phase_one(request):
    need_snarkjs()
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


def test_the_download_step_refuses_a_file_with_another_blake2b(tmp_path):
    """Step 1 of zk/ceremony/commands.txt, run as written on a file in the place of the Hermez file: b2sum -c refuses it
    unless its blake2b is the published one."""
    if shutil.which("b2sum") is None:
        pytest.skip("b2sum is not installed")
    with open(os.path.join(ZK, "ceremony", "commands.txt")) as f:
        line = next(l.strip() for l in f if "| b2sum -c -" in l)
    (tmp_path / "zk" / "build" / "ceremony").mkdir(parents=True)
    other = tmp_path / "zk" / "build" / "ceremony" / "powersOfTau28_hez_final_14.ptau"
    other.write_bytes(b"a file that is not the Hermez file of power 14")
    r = subprocess.run(["bash", "-c", line], capture_output=True, text=True, cwd=str(tmp_path), timeout=60)
    assert r.returncode != 0 and "FAILED" in r.stdout, r.stdout + r.stderr
    # the same line with the blake2b of that file accepts it: the line checks the hash it carries
    r = subprocess.run(["bash", "-c", line.replace(HERMEZ_BLAKE2B, blake2b(str(other)))], capture_output=True, text=True,
                       cwd=str(tmp_path), timeout=60)
    assert r.returncode == 0 and r.stdout.strip().endswith(": OK"), r.stdout + r.stderr


def test_a_phase_one_with_another_blake2b_is_refused(tmp_path):
    """The pin of zk/verify_ceremony.js (decision Q10), on any file whose blake2b is not the published one; the keys of a
    ceremony on another phase one are refused below, by record and by zk/build_decision.sh."""
    need_snarkjs()
    ptau, zkey = tmp_path / "other.ptau", tmp_path / "other.zkey"
    ptau.write_bytes(b"a file that is not the Hermez file of power 14")
    zkey.write_bytes(b"not a key")
    code, results, out = verify("check-key", "--ptau", str(ptau), "--zkey", str(zkey))
    assert code == 1 and results["PHASE-ONE"] is False, out
    assert ("FAIL PHASE-ONE: blake2b of other.ptau is %s, not that of powersOfTau28_hez_final_14.ptau" % blake2b(str(ptau))
            in out), out
    assert "CEREMONY KEY REFUSED: PHASE-ONE" in out


def test_the_script_pins_the_r1cs_of_the_decision_circuit_of_depth_16(tmp_path):
    """The sha256 that record pins is that of the r1cs compiled from zk/halah_decision.circom as zk/build_decision.sh
    compiles it, so the pin is that of the circuit of this commit."""
    need_snarkjs()
    if not os.path.exists(os.path.join(ZK, "node_modules", "circom2", "cli.js")):
        pytest.skip("circom2 is not in zk/node_modules: run bash zk/build_decision.sh")
    with open(SCRIPT) as f:
        pinned = re.search(r'const CIRCUIT = \{ depth: 16, sha256: "([0-9a-f]{64})" \};', f.read()).group(1)
    lib = os.path.dirname(os.path.realpath(os.path.join(ZK, "node_modules", "circomlib")))
    r = subprocess.run(["node", os.path.join(ZK, "node_modules", "circom2", "cli.js"), os.path.join(ZK, "halah_decision.circom"),
                        "--r1cs", "--wasm", "--sym", "--O2", "-o", str(tmp_path), "-l", lib],
                       capture_output=True, text=True, cwd="/", timeout=600)
    assert r.returncode == 0, plain(r.stdout + r.stderr)
    assert sha256(tmp_path / "halah_decision.r1cs") == pinned
    info = snarkjs("r1cs", "info", str(tmp_path / "halah_decision.r1cs"))
    assert "# of Constraints: 8760" in info and "# of Public Inputs: 7" in info


def test_two_contributions_with_the_same_role_are_refused(tmp_path):
    """Each contribution has a role of its own in the record, the beacon's included; record is not run otherwise."""
    if shutil.which("node") is None:
        pytest.skip("Node is not installed")
    junk = tmp_path / "file"
    junk.write_bytes(b"x")
    for roles in (("Contributor 1", "Contributor 1"), ("Contributor 1", " contributor 1 "), ("Contributor 1", "Beacon")):
        args = ["record", "--r1cs", str(junk), "--ptau", str(junk), "--zkey", str(junk)]
        for role in roles:
            args += ["--contributor", role, "ab" * 64]
        r = subprocess.run(["node", SCRIPT, *args, "--beacon", BEACON, "--beacon-iterations", "10", "--beacon-source", "x",
                            "--record", str(tmp_path / "record")], capture_output=True, text=True, timeout=60)
        assert r.returncode == 2, r.stdout + r.stderr
        assert r.stdout.startswith("CEREMONY CHECK NOT RUN: the role %s is given to two contributions" % roles[1].strip())
        assert not (tmp_path / "record").exists()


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


def test_the_r1cs_of_another_circuit_is_refused_although_its_key_passes_every_other_check(keys, tmp_path):
    """The decision circuit at depth 8, with a key made for it on the same phase one (two contributions and the beacon):
    zkey verify accepts that key for that r1cs, and record refuses it for its circuit alone, writing nothing."""
    if not os.path.exists(D8_R1CS):
        pytest.skip("zk/build holds no build of the circuit of depth 8: run DEPTH=8 bash zk/build_decision.sh")
    d8 = [str(tmp_path / ("d8_%d.zkey" % i)) for i in range(4)]
    snarkjs("groth16", "setup", D8_R1CS, keys["ptau"], d8[0])
    shown = [shown_hash(snarkjs("zkey", "contribute", d8[i], d8[i + 1], "--name=Contributor %d" % (i + 1),
                                "-e=" + os.urandom(32).hex())) for i in (0, 1)]
    snarkjs("zkey", "beacon", d8[2], d8[3], BEACON, "10", "-n=Final Beacon phase2")
    code, results, out = verify(*record_args(keys, d8[3], tmp_path / "record", r1cs=D8_R1CS,
                                             contributors=(("Contributor 1", shown[0]), ("Contributor 2", shown[1]))),
                                script=pinned_copy(tmp_path, keys["ptau"]))
    assert code == 1 and results == {c: c != "CIRCUIT" for c in CHECKS}, out
    assert ("FAIL CIRCUIT: sha256 of halah_decision_d8.r1cs is %s, not that of the decision circuit of depth 16"
            % sha256(D8_R1CS)) in out
    assert out.rstrip().endswith("CEREMONY KEY REFUSED: CIRCUIT")
    assert not (tmp_path / "record").exists()


def test_a_record_or_a_verification_key_is_replaced_only_when_asked(keys, tmp_path):
    """record writes the record and its verification key; a second record into the same folder is not run, whether the
    folder holds both files or the verification key alone, unless --replace is given; with it both are replaced."""
    script, record = pinned_copy(tmp_path, keys["ptau"]), tmp_path / "record"
    code, results, out = verify(*record_args(keys, keys["final"], record), script=script)
    assert code == 0 and results == {c: True for c in CHECKS}, out
    assert sorted(os.listdir(record)) == RECORD_FILES
    rec = json.loads((record / RECORD_FILES[0]).read_text())
    assert rec["verification_key"]["sha256"] == sha256(record / RECORD_FILES[1])
    assert rec["final_zkey"]["sha256"] == sha256(keys["final"]) and rec["checks"] == list(CHECKS)
    before = {name: (record / name).read_bytes() for name in RECORD_FILES}

    code, results, out = verify(*record_args(keys, keys["final"], record, source="another source"), script=script)
    assert code == 2 and results == {}, out
    assert out.startswith("CEREMONY CHECK NOT RUN: %s already holds %s and %s: record replaces a record or a verification "
                          "key only when --replace is given" % (record, *RECORD_FILES)), out
    assert {name: (record / name).read_bytes() for name in RECORD_FILES} == before

    (record / RECORD_FILES[0]).unlink()
    code, results, out = verify(*record_args(keys, keys["final"], record, source="another source"), script=script)
    assert code == 2 and results == {} and "already holds %s:" % RECORD_FILES[1] in out, out
    assert os.listdir(record) == [RECORD_FILES[1]] and (record / RECORD_FILES[1]).read_bytes() == before[RECORD_FILES[1]]

    code, results, out = verify(*record_args(keys, keys["final"], record, source="another source"), "--replace",
                                script=script)
    assert code == 0 and results == {c: True for c in CHECKS}, out
    assert sorted(os.listdir(record)) == RECORD_FILES                  # no file left under a temporary name
    rec = json.loads((record / RECORD_FILES[0]).read_text())
    assert rec["phase_two"][2]["beacon"]["source"] == "another source"
    assert rec["verification_key"]["sha256"] == sha256(record / RECORD_FILES[1])


def test_a_record_that_cannot_be_written_leaves_the_verification_key_as_it_was(keys, tmp_path):
    """The record is put in place before its verification key: when the record cannot be written (here its name is taken
    by a folder), the verification key already there is left as it was and no file is left under a temporary name."""
    script, record = pinned_copy(tmp_path, keys["ptau"]), tmp_path / "record"
    (record / RECORD_FILES[0]).mkdir(parents=True)
    (record / RECORD_FILES[1]).write_bytes(b"the verification key already there")
    code, results, out = verify(*record_args(keys, keys["final"], record), "--replace", script=script)
    assert code == 2 and results == {c: True for c in CHECKS} and "CEREMONY CHECK FAILED" in out, out
    assert sorted(os.listdir(record)) == RECORD_FILES
    assert (record / RECORD_FILES[0]).is_dir() and os.listdir(record / RECORD_FILES[0]) == []
    assert (record / RECORD_FILES[1]).read_bytes() == b"the verification key already there"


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
