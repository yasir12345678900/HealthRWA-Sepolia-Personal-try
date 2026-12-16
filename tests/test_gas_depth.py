"""tools/measure_gas_depth.py (decision D28): the gas of the mint and the revoke at tree depths 16 and 8 on the in-memory
chain, with its breakdown. The test runs the tool on a short sequence and checks that the file holds the fields the
thesis tables are filled from. No gas value is asserted: the figures are what the tool measures."""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "measure_gas_depth.py")
ABI_DIR = os.path.join(ROOT, "blockchain", "abi")
DEPTHS = [16, 8]                  # the depth-8 artefact is committed (tools/compile_v4.js), so both depths are measured


def test_gas_depth_tool_writes_the_gas_of_each_step_at_each_depth(tmp_path):
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    with open(os.path.join(ABI_DIR, "ConsentTreeVectors.json")) as f:
        vectors = json.load(f)["sequence"][:7]                        # 5 mints, then the revokes of tokens 2 and 1
    steps = [{"op": "mint"} if s["op"] == "mint" else {"op": "revoke", "tokenId": s["tokenId"]} for s in vectors]
    sequence, out = tmp_path / "sequence.json", tmp_path / "gas_depth.json"
    sequence.write_text(json.dumps(steps))
    done = subprocess.run([sys.executable, TOOL, "--sequence", str(sequence), "--out", str(out)], cwd=ROOT,
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr
    r = json.loads(out.read_text())

    depths = DEPTHS
    assert r["depths"] == depths and set(r["artefacts"]) == {str(d) for d in depths} and r["not_measured"] == {}
    assert r["chain"]["kind"].startswith("in-memory") and r["chain"]["evm"].startswith("py-evm")
    assert r["sequence"]["steps"] == steps and (r["sequence"]["mints"], r["sequence"]["revokes"]) == (5, 2)
    for field in ("receipt_gas", "intrinsic", "execution", "method"):
        assert field in r["poseidon_call"]
    assert r["hash_calls"] == {str(d): {"mint": d, "revoke": d} for d in depths}
    assert set(r["method"]) == {"gas", "hash_calls", "breakdown", "tree_update", "difference", "poseidon_call"}
    assert "lower bound" in r["method"]["tree_update"]
    assert "sepolia" in r["trace"] and "available_here" in r["trace"]

    assert [(o["step"], o["op"], o["tokenId"]) for o in r["operations"]] == [(n, s["op"], s["tokenId"]) for n, s in enumerate(vectors, 1)]
    for o, expected in zip(r["operations"], vectors):
        for d in depths:
            m = o[str(d)]
            assert isinstance(m["gas"], int) and m["gas"] > 0 and m["hash_calls"] == d and m["roots_match_offchain"] is True
            b = m["breakdown"]
            for field in ("intrinsic", "execution", "refund_or_floor", "poseidon_execution", "poseidon_call_cost",
                          "storage_writes", "storage_writes_by_variable", "storage_reads", "events", "memory", "other",
                          "tree_update", "token_storage_writes", "call_cost_reasons"):
                assert field in b
            assert b["receipt_gas"] == m["gas"] and "unlabelled_writes" not in b
            assert b["charges_captured"] is True and b["reconciled"] is True
            # the call cost holds the charges of the call instruction only (not CALLVALUE, CALLDATASIZE, CALLDATALOAD
            # or CALLER), and it is exactly one account load per hash call
            assert b["call_cost_reasons"] and all(x.split(" ", 1)[0] in ("STATICCALL", "CALL") for x in b["call_cost_reasons"])
            c = b["call_cost_check"]
            assert c["holds"] is True and c["account_loads"] == c["hash_calls"] == d
            assert c["account_load_gas"] == b["poseidon_call_cost"]
        # at depth 16 the roots are those that circomlibjs computed for ConsentTreeVectors.json
        assert (o["16"]["consent_root"], o["16"]["revocation_root"]) == (expected["consentRoot"], expected["revocationRoot"])
        assert o["difference_16_minus_8"] == o["16"]["gas"] - o["8"]["gas"]
        assert o["difference_per_level"] == o["difference_16_minus_8"] / 8
    for d in depths:
        for op, n in (("mint", 5), ("revoke", 2)):
            s = r["summary"][str(d)][op]
            assert s["n"] == n and s["minimum"] <= s["median"] <= s["maximum"] and s["first"] == s["all_in_order"][0]
    assert set(r["summary"]["difference_16_minus_8"]) == {"mint", "revoke"}


def test_gas_depth_tool_refuses_or_names_what_it_cannot_measure(tmp_path, monkeypatch, capsys):
    """The paths without a measurement: an invalid sequence, a missing depth-8 artefact, more mints than depth 8 holds,
    and no --out. Nothing is estimated in place of a figure."""
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    spec = importlib.util.spec_from_file_location("measure_gas_depth", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    def run(steps, *extra):
        sequence, out = tmp_path / "sequence.json", tmp_path / "gas_depth.json"
        if out.exists():
            out.unlink()
        sequence.write_text(json.dumps(steps))
        code = tool.main(["--sequence", str(sequence), "--out", str(out), *extra])
        return code, (json.loads(out.read_text()) if out.exists() else None), capsys.readouterr().err

    with pytest.raises(SystemExit):                                   # --out is required: no default file
        tool.main([])
    capsys.readouterr()
    # an invalid sequence gives exit 1 and writes no file; JSON true is not token 1
    for steps in ([], [{"op": "revoke", "tokenId": 1}], [{"op": "mint"}, {"op": "revoke", "tokenId": True}],
                  [{"op": "mint"}, {"op": "revoke", "tokenId": 1}, {"op": "revoke", "tokenId": 1}], [{"op": "burn"}]):
        code, written, err = run(steps)
        assert code == 1 and written is None and "NOT MEASURED" in err
    # more mints than the tree of depth 8 holds: depth 8 alone cannot be measured
    code, written, err = run([{"op": "mint"}] * 257, "--depths", "8")
    assert code == 1 and written is None and "256" in err

    # without the depth-8 artefact: --depths 8 gives exit 1; the default measures depth 16 and names depth 8 with the
    # command that builds it
    real = tool.artefact
    monkeypatch.setattr(tool, "artefact", lambda name: None if name == "ConsentSBTv4_d8" else real(name))
    code, written, err = run([{"op": "mint"}], "--depths", "8")
    assert code == 1 and written is None and "ConsentSBTv4_d8.json is missing" in err
    code, written, err = run([{"op": "mint"}])
    assert code == 0 and written["depths"] == [16] and set(written["not_measured"]) == {"8"}
    assert "node tools/compile_v4.js" in written["not_measured"]["8"]
    assert "difference_16_minus_8" not in written["operations"][0] and "difference_16_minus_8" not in written["summary"]
