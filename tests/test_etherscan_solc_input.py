"""The input for the source verification on Etherscan (decisions D18 and D29; Chapter 5, point 9; Chapter 7, point 9):
node tools/compile_v4.js --solc-input <dir> writes the solc standard JSON input of ConsentSBTv4, ConsentDecisionVerifier
and HalahDecisionVerifier (its contract Groth16Verifier), for the Standard-Json-Input form of Etherscan.

The test writes the three inputs into a temporary folder and compiles each with solc 0.8.24 without any import
callback, as Etherscan compiles it: every source must be inside the input. The creation code and the runtime code must
equal, byte for byte, those of the committed artefact in blockchain/abi, which tools/compile_v4.js built from the same
sources with the same settings; the metadata hash at the end of the code covers the name and the text of every source
and the settings, so the same code means the same input. blockchain/abi must be left as it was.

The toolchain is the one tools/compile_v4.js reads: the folder named by TC, or else tools, whose node_modules must hold
solc 0.8.24, @openzeppelin/contracts 4.9.6 and circomlibjs 0.1.7. What is missing on this machine skips the test with
the reason."""
import hashlib
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ABI_DIR = os.path.join(ROOT, "blockchain", "abi")
TOOLCHAIN = {"solc": "0.8.24", "@openzeppelin/contracts": "4.9.6", "circomlibjs": "0.1.7"}
# artefact: (source file in contracts/, contract)
CONTRACTS = {"ConsentSBTv4": ("ConsentSBTv4.sol", "ConsentSBTv4"),
             "ConsentDecisionVerifier": ("ConsentDecisionVerifier.sol", "ConsentDecisionVerifier"),
             "HalahDecisionVerifier": ("HalahDecisionVerifier.sol", "Groth16Verifier")}

# Compile a standard JSON input with no import callback and print the creation and runtime code of one contract.
# Arguments: the node_modules folder that holds solc, the input file, the source name and the contract.
_COMPILE = ('const path=require("path"),fs=require("fs");const solc=require(path.join(process.argv[1],"solc"));'
            'const out=JSON.parse(solc.compile(fs.readFileSync(process.argv[2],"utf8")));'
            'const errors=(out.errors||[]).filter(e=>e.severity==="error");'
            'if(errors.length){console.error(errors.map(e=>e.formattedMessage).join("\\n"));process.exit(1);}'
            'const c=out.contracts[process.argv[3]][process.argv[4]];'
            'console.log(JSON.stringify({bytecode:"0x"+c.evm.bytecode.object,deployedBytecode:"0x"+c.evm.deployedBytecode.object}))')


def _toolchain():
    """The toolchain folder of tools/compile_v4.js, or a skip that names what is missing."""
    if not shutil.which("node"):
        pytest.skip("Node is not installed")
    folder = os.environ.get("TC") or os.path.join(ROOT, "tools")
    modules = os.path.join(os.path.abspath(folder), "node_modules")
    for name, version in TOOLCHAIN.items():
        try:
            with open(os.path.join(modules, name, "package.json"), encoding="utf-8") as f:
                found = json.load(f).get("version")
        except (OSError, ValueError):
            found = None
        if found != version:
            pytest.skip(f"{name} {version} is not in {modules} (found {found or 'none'}): TC=<toolchain dir> names the "
                        "toolchain of tools/compile_v4.js (solc 0.8.24, @openzeppelin/contracts 4.9.6, circomlibjs 0.1.7)")
    return os.path.abspath(folder), modules


def _digest(folder):
    digests = {}
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), "rb") as f:
            digests[name] = hashlib.sha256(f.read()).hexdigest()
    return digests


def test_the_written_input_compiles_without_imports_to_the_code_of_the_committed_artefacts(tmp_path):
    folder, modules = _toolchain()
    before = _digest(ABI_DIR)
    out = tmp_path / "etherscan"
    done = subprocess.run(["node", os.path.join("tools", "compile_v4.js"), "--solc-input", str(out)], cwd=ROOT,
                          env=dict(os.environ, TC=folder), capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr
    assert _digest(ABI_DIR) == before                      # blockchain/abi is not rewritten
    assert sorted(os.listdir(out)) == sorted(f"{name}.solc-input.json" for name in CONTRACTS)

    for name, (source, contract) in CONTRACTS.items():
        path = out / f"{name}.solc-input.json"
        written = json.loads(path.read_text(encoding="utf-8"))
        with open(os.path.join(ROOT, "contracts", source), encoding="utf-8") as f:
            assert written["sources"][source]["content"] == f.read()
        assert written["language"] == "Solidity"
        assert written["settings"]["optimizer"] == {"enabled": True, "runs": 200}
        imported = sorted(p for p in written["sources"] if p != source)
        if name == "ConsentSBTv4":
            assert "@openzeppelin/contracts/token/ERC721/ERC721.sol" in imported
            assert "@openzeppelin/contracts/access/Ownable.sol" in imported
        else:
            assert imported == []

        compiled = subprocess.run(["node", "-e", _COMPILE, modules, str(path), source, contract], cwd=str(tmp_path),
                                  capture_output=True, text=True, timeout=600)
        assert compiled.returncode == 0, compiled.stderr
        code = json.loads(compiled.stdout)
        with open(os.path.join(ABI_DIR, f"{name}.json"), encoding="utf-8") as f:
            artefact = json.load(f)
        assert code["bytecode"] == artefact["bytecode"], name
        assert code["deployedBytecode"] == artefact["deployedBytecode"], name
