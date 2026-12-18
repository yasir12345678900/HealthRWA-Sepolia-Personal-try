"""The Groth16 verifier of the decision circuit as snarkjs generates it from the proving key of zk/build, for the tests
that deploy it on an in-memory EVM (tests/test_contract_v4_groth16.py and tests/test_zk_decision.py; decision D26).

generate(folder)        snarkjs exports the verifier of zk/build/halah_decision.zkey into `folder` as
                        HalahDecisionVerifier.sol, and the file is compiled there (compile_verifier)
compile_verifier(path)  solc 0.8.24 with the optimizer on at 200 runs, as tools/compile_v4.js compiles
                        contracts/HalahDecisionVerifier.sol into blockchain/abi/HalahDecisionVerifier.json, under the same
                        source name, so the same source gives the same code byte for byte

Nothing outside `folder` is written. contracts/HalahDecisionVerifier.sol and blockchain/abi/HalahDecisionVerifier.json
are never replaced: they carry the key of the deployed setup, which the D17 ceremony replaces, and zk/build may hold
a development key (zk/build/halah_decision_setup.txt says which). The proofs of the tests come from the key of zk/build,
so the verifier that checks them is generated from that key.

What is missing on this machine skips the calling test with the reason: Node, the circuit build of zk/build, or snarkjs
or solc 0.8.24 in zk/node_modules."""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZK = os.path.join(ROOT, "zk")
NODE_MODULES = os.path.join(ZK, "node_modules")
SOLC_VERSION = "0.8.24"                       # the compiler of every artefact of blockchain/abi
SOURCE_NAME = "HalahDecisionVerifier.sol"     # the name the compiler gives the source, as tools/compile_v4.js does

# Compile one source file and print the ABI and the creation and runtime code of its Groth16Verifier.
# Arguments: the node_modules folder that holds solc, and the source file.
_COMPILE = ('const path=require("path"),fs=require("fs");const solc=require(path.join(process.argv[1],"solc"));'
            'const file=process.argv[2],name=' + json.dumps(SOURCE_NAME) + ';'
            'const out=JSON.parse(solc.compile(JSON.stringify({language:"Solidity",sources:{[name]:{content:fs.readFileSync(file,"utf8")}},'
            'settings:{optimizer:{enabled:true,runs:200},outputSelection:{"*":{"*":["abi","evm.bytecode.object","evm.deployedBytecode.object"]}}}})));'
            'const errors=(out.errors||[]).filter(e=>e.severity==="error");'
            'if(errors.length){console.error(errors.map(e=>e.formattedMessage).join("\\n"));process.exit(1);}'
            'const c=out.contracts[name].Groth16Verifier;'
            'console.log(JSON.stringify({compiler:"solc "+solc.version(),abi:c.abi,bytecode:"0x"+c.evm.bytecode.object,'
            'deployedBytecode:"0x"+c.evm.deployedBytecode.object}))')


def _package_version(name):
    path = os.path.join(NODE_MODULES, name, "package.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f).get("version")


def require_tools():
    """Skip the calling test, with the reason, when the verifier cannot be generated and compiled on this machine."""
    if shutil.which("node") is None:
        pytest.skip("Node is not installed: the Groth16 verifier is generated with snarkjs and compiled with solc on Node")
    from services import zk_decision_service as zd
    if not zd.decision_available():
        pytest.skip("zk/build holds no build of the decision circuit: run bash zk/build_decision.sh")
    if _package_version("snarkjs") is None:
        pytest.skip("snarkjs is not in zk/node_modules: run bash zk/build_decision.sh")
    version = _package_version("solc")
    if version != SOLC_VERSION:
        pytest.skip("solc %s is not in zk/node_modules (found: %s), the compiler of blockchain/abi: run "
                    "npm install solc@%s in zk" % (SOLC_VERSION, version or "none", SOLC_VERSION))


def compile_verifier(path):
    """The compiled Groth16Verifier of the source file `path`: compiler, abi, bytecode and deployedBytecode."""
    require_tools()
    r = subprocess.run(["node", "-e", _COMPILE, NODE_MODULES, str(path)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["compiler"].startswith("solc %s+" % SOLC_VERSION), out["compiler"]
    return out


def generate(folder):
    """The Groth16 verifier generated from the key of zk/build into `folder`, compiled: compiler, abi, bytecode,
    deployedBytecode, and source (its text)."""
    require_tools()
    source = os.path.join(str(folder), SOURCE_NAME)
    r = subprocess.run(["node", os.path.join(NODE_MODULES, "snarkjs", "build", "cli.cjs"), "zkey", "export", "solidityverifier",
                        os.path.join(ZK, "build", "halah_decision.zkey"), source], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and os.path.exists(source), r.stderr or r.stdout
    out = compile_verifier(source)
    with open(source) as f:
        out["source"] = f.read()
    return out
