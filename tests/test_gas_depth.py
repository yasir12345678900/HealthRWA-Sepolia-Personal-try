"""tools/measure_gas_depth.py (decision D28): the gas of the mint and the revoke at tree depths 16 and 8 on the in-memory
chain, with its breakdown. The test runs the tool on a short sequence and checks that the file holds the fields the
thesis tables are filled from. No gas value of the in-memory chain is asserted: the figures are what the tool measures.
The last test sets the parts at the prices of Sepolia against receipts."""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "measure_gas_depth.py")
ABI_DIR = os.path.join(ROOT, "blockchain", "abi")
NOVEMBER = os.path.join(ROOT, "tests", "fixtures", "linkage_november_run", "chain", "events.json")
# Receipts: the gas used that Sepolia gave for these transactions of the November run (operation, token)
RECEIPTS = {("mint", 1): 1_283_238, ("mint", 2): 1_187_361, ("mint", 3): 1_089_417, ("mint", 9): 991_451,
            ("revoke", 6): 2_314_701, ("revoke", 1): 1_041_605, ("revoke", 11): 943_593}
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


def test_the_parts_at_the_prices_of_sepolia_add_up_to_the_receipts_of_november():
    """RECEIPTS are receipts of Sepolia, and every other gas figure here is computed by the tool in memory. The order of
    the mints and the revokes is that of the November run. The address and the commitment of its mints are not in the
    repository, so the test makes them up, without a zero byte except in the address of token 4. Each zero byte in the real
    ones would lower a receipt by 12 gas, and these four agree without one. The input data of a revoke is its token only,
    so nothing is made up there."""
    pytest.importorskip("eth_tester", reason="eth-tester not installed")
    spec = importlib.util.spec_from_file_location("measure_gas_depth", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    with open(NOVEMBER) as f:
        events = [(e["event"], int(e["arguments"]["tokenId"])) for e in json.load(f) if e["event"] != "ConsentVerified"]
    steps = [{"op": "mint", "holder": "0x" + f"{token:02x}" * 20, "commitment": str(int(f"{token:02x}" * 32, 16))}
             if event == "ConsentIssued" else {"op": "revoke", "tokenId": token} for event, token in events]
    for step, (_, token) in zip(steps, events):
        if (step["op"], token) in RECEIPTS:
            step["gas_used"] = RECEIPTS[step["op"], token]
    steps[3]["holder"] = "0x" + "04" * 19 + "00"                      # token 4, which has no receipt here
    r = tool.measure(steps, [16], "the November run")

    compared = {}
    for o in r["operations"]:
        s, b = o["16"]["at_sepolia_prices"], o["16"]["breakdown"]
        parts = ("intrinsic", "poseidon_execution", "poseidon_call_cost", "storage_writes", "storage_reads", "events", "memory", "other")
        assert sum(s[part] for part in parts) == s["total"] and sum(s["storage_writes_by_variable"].values()) == s["storage_writes"]
        assert sum(b[part] for part in parts) == o["16"]["gas"] < s["total"]          # the in-memory parts, at the earlier prices
        if "difference" in s:
            compared[o["op"], o["tokenId"]] = s["receipt_of_the_run"]
            assert (s["total"], s["difference"]) == (s["receipt_of_the_run"], 0)
    assert compared == RECEIPTS
    words = r["sepolia_prices"]["against_the_receipts"]
    assert "add up to the receipt at 7 of 16 steps" in words and "step 4 (mint of token 4) no receipt" in words
    # the address of the step is the one used: the zero byte in that of token 4 costs 12 gas less
    third, fourth = (r["operations"][n]["16"]["at_sepolia_prices"]["intrinsic"] for n in (2, 3))
    assert third - fourth == 12
    # the first mint: 16 hashes with their calls, two new slots of the tree and one slot written with the value it holds
    first = r["operations"][0]
    assert first["16"]["at_sepolia_prices"]["tree_update"]["gas"] == 464_080 + 4_500 + 2 * 110_020 + 100
    # a difference is written as it is
    first["16"]["at_sepolia_prices"] = tool.at_sepolia_prices(first["16"]["breakdown"], RECEIPTS["mint", 1] - 12)
    assert first["16"]["at_sepolia_prices"]["difference"] == 12
    assert tool.against_receipts([first]).endswith("at 0 of 1 steps. Total less receipt: step 1 (mint of token 1) +12")
    first["holder"] = "not given"
    assert tool.against_receipts([first]).endswith("step 1 (mint of token 1) +12 (address not given)")
    assert tool.against_receipts([{"step": 1, "op": "mint", "tokenId": 1, "8": {}}]).startswith("Depth 16 was not measured")
