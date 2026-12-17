"""The signing step in a browser (decisions D3 and D4): the control "Sign with wallet" asks the wallet of the page for
its account, checks the chain of the typed data and calls eth_signTypedData_v4 with the typed data the services
produce, and the signature returns to the server, which puts it in the field and verifies it against the did:key of
the signer. The wallet is a stand-in for MetaMask (window.ethereum) that answers with a signature made in the test by a
key made in the test. The page runs in its own Streamlit server and the browser is the Chromium of the environment;
the test is skipped when either cannot start."""
import glob, json, os, socket, subprocess, sys, time, urllib.request
import pytest
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_keys import keys
from web3 import Web3
from services import did_resolver, identity_service as ids

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONSENT, COMMITMENT = "consent-of-the-page", 12345

PAGE = """import os, sys
sys.path.insert(0, {root!r})
import streamlit as st
from services import identity_service as ids, wallet_signing
signer = os.environ["SIGNER_DID"]
typed = ids.approval_typed_data(signer, {consent!r}, {commitment!r})
signature = wallet_signing.signing_step(typed, signer, "wallet_sig:page", field_label="Signature of the approval (0x...)",
                                        wallet_label="Sign the approval with wallet")
if signature:
    st.write("approval verified: %s" % ids.verify_signature_v2(signer, {consent!r}, {commitment!r}, signature,
                                                                 allow_demo_key=False))
"""

# The stand-in wallet: it records every call and answers as MetaMask does on Sepolia.
WALLET = """
window.walletCalls = [];
window.ethereum = { request: async ({ method, params }) => {
  window.walletCalls.push({ method: method, params: params });
  if (method === "eth_requestAccounts") return [%s];
  if (method === "eth_chainId") return "0xaa36a7";
  if (method === "eth_signTypedData_v4") return %s;
  throw new Error("unexpected call " + method);
} };
"""


def _browser(playwright):
    """The Chromium of the environment: the one named by CHROMIUM, the one Playwright installed, or a build found
    under PLAYWRIGHT_BROWSERS_PATH (this test does not install one)."""
    found = sorted(glob.glob(os.path.join(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"),
                                          "chromium_headless_shell-*", "*", "chrome-headless-shell")))
    for path in ([os.environ["CHROMIUM"]] if os.environ.get("CHROMIUM") else []) + [None] + found[::-1]:
        try:
            return playwright.chromium.launch(**({"executable_path": path} if path else {}))
        except Exception:
            continue
    return None


@pytest.fixture()
def page_server(tmp_path):
    """The signing step on a page of its own, served by Streamlit, for a guardian whose did:key is a wallet of the test."""
    held = Account.from_key(Web3.keccak(text="test wallet of the signing page"))
    signer = did_resolver.did_key(keys.PrivateKey(held.key).public_key.to_compressed_bytes())
    script = tmp_path / "signing_page.py"
    script.write_text(PAGE.format(root=ROOT, consent=CONSENT, commitment=COMMITMENT), encoding="utf-8")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, SIGNER_DID=signer)
    process = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(script), "--server.headless", "true",
                                "--server.port", str(port), "--server.address", "127.0.0.1",
                                "--server.fileWatcherType", "none", "--browser.gatherUsageStats", "false"],
                               cwd=str(tmp_path), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=1)
                break
            except Exception:
                if process.poll() is not None:
                    pytest.skip("the Streamlit server of the page did not start")
                time.sleep(0.25)
        else:
            pytest.skip("the Streamlit server of the page did not answer")
        yield f"http://127.0.0.1:{port}/", held, signer
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def test_sign_with_wallet_returns_the_signature_of_the_typed_data_to_the_server(page_server):
    sync_api = pytest.importorskip("playwright.sync_api")
    url, held, signer = page_server
    typed = ids.approval_typed_data(signer, CONSENT, COMMITMENT)
    signature = "0x" + bytes(held.sign_message(encode_typed_data(full_message=typed)).signature).hex()
    with sync_api.sync_playwright() as playwright:
        browser = _browser(playwright)
        if browser is None:
            pytest.skip("no Chromium can start in this environment")
        try:
            page = browser.new_page()
            page.add_init_script(WALLET % (json.dumps(held.address.lower()), json.dumps(signature)))
            page.goto(url)
            page.get_by_role("button", name="Sign the approval with wallet").click(timeout=60000)
            page.get_by_text("approval verified: True").wait_for(timeout=60000)
            calls = page.evaluate("window.walletCalls")
            assert [c["method"] for c in calls] == ["eth_requestAccounts", "eth_chainId", "eth_signTypedData_v4"]
            account, sent = calls[-1]["params"]
            assert account == held.address.lower() and json.loads(sent) == typed      # the typed data of the service
            assert page.get_by_label("Signature of the approval (0x...)").input_value() == signature
            # the did:key of the signer; the caption can be drawn again while the page settles after the answer of the wallet,
            # so it is awaited like the lines above before it is counted
            page.get_by_text(f"wallet identifier {signer}").wait_for(timeout=60000)
            assert page.get_by_text(f"wallet identifier {signer}").count() == 1
            # a browser without a wallet: nothing is signed, and the page says why
            bare = browser.new_page()
            bare.goto(url)
            bare.get_by_role("button", name="Sign the approval with wallet").click(timeout=60000)
            bare.get_by_text("The wallet gave no signature: no wallet was found in this browser.").wait_for(timeout=60000)
            assert bare.get_by_label("Signature of the approval (0x...)").input_value() == ""
        finally:
            browser.close()
