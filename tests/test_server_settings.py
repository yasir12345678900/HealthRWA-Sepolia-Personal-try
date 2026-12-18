"""The settings of the Streamlit server (.streamlit/config.toml) on the real application: app.py is started with
`streamlit run` from the repository, so that the repository's own settings apply, headless, in demo mode (no chain
setting) and with stores of its own in a temporary folder. The server listens on 127.0.0.1 only, a WebSocket opened by
a page of another site (its Origin header) is refused before any message is exchanged, and the application's own page
loads and runs over its own WebSocket. Started with the command of the final-run tool in a Codespace (decision Q7), it
also accepts the WebSocket of the address at which the Codespace forwards its port, and still refuses another site. The
server is kept offline: every lookup it would make of an outside address goes to a closed local port. The test is
skipped when Streamlit cannot start here."""
import asyncio, base64, contextlib, inspect, os, socket, subprocess, sys, time, urllib.request
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Every chain setting is set, and empty: a local .env file does not fill a setting that is already set
# (python-dotenv), so the application stays in demo mode and reads no chain.
EMPTY = ("PRIVATE_KEY", "RPC_URL", "SEPOLIA_RPC_URL", "CONTRACT_ADDRESS", "CONTRACT_V4_ADDRESS", "VERIFIER_ADDRESS",
         "POSEIDON_ADDRESS", "GROTH16_VERIFIER_ADDRESS", "CONTRACT_V4_DEPLOY_BLOCK")
FOREIGN = "https://attacker.example"
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # this machine is asked directly


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(folder, command, port):
    """`command`, a `streamlit run app.py` on `port`, started from the repository in demo mode, offline and with stores
    of its own in `folder`. Yields the port once the server answers, and stops the server afterwards."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("STREAMLIT_")}
    env.update({name: "" for name in EMPTY})
    env.update(CHAIN_ID="11155111", CONTRACT_VERSION="2", HALAH_DB_PATH=str(folder / "halah.db"),
               HALAH_VAULT_PATH=":memory:", HALAH_KEYSTORE_PATH=":memory:",
               HALAH_STATUS_LIST_PATH=str(folder / "credential_status.json"), PYTHONDONTWRITEBYTECODE="1")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env[name] = "http://127.0.0.1:9"                   # offline: an outside lookup fails at once
    for name in ("NO_PROXY", "no_proxy"):
        env.pop(name, None)
    log = open(folder / "server.log", "w")
    process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(240):
            try:
                LOCAL.open(f"http://127.0.0.1:{port}/_stcore/health", timeout=1)
                break
            except Exception:
                if process.poll() is not None:
                    pytest.skip("streamlit run did not start here")
                time.sleep(0.25)
        else:
            pytest.skip("the Streamlit server did not answer")
        yield port
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    """app.py served by `streamlit run` from the repository. Yields the port."""
    pytest.importorskip("streamlit")
    port = _free_port()
    yield from _serve(tmp_path_factory.mktemp("served_application"), [sys.executable, "-m", "streamlit", "run", "app.py",
                      "--server.port", str(port), "--server.fileWatcherType", "none"], port)


def _handshake(port, origin):
    """The opening of the WebSocket of the application with the given Origin header, as a browser sends it. Returns
    the status line of the answer."""
    key = base64.b64encode(os.urandom(16)).decode()
    request = (f"GET /_stcore/stream HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
               f"Sec-WebSocket-Protocol: streamlit\r\nOrigin: {origin}\r\n\r\n")
    with socket.create_connection(("127.0.0.1", port), timeout=30) as s:
        s.sendall(request.encode())
        answer = b""
        while b"\r\n" not in answer:
            chunk = s.recv(4096)
            if not chunk:
                break
            answer += chunk
    return answer.split(b"\r\n", 1)[0].decode(errors="replace")


def _listening(port):
    """The local addresses of the sockets that listen on the port, from /proc/net/tcp and tcp6, or None when this
    machine does not have them."""
    found, seen = [], False
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        if not os.path.exists(name):
            continue
        seen = True
        with open(name) as f:
            for line in f.read().splitlines()[1:]:
                fields = line.split()
                if fields[3] == "0A" and int(fields[1].split(":")[1], 16) == port:
                    found.append(fields[1].split(":")[0])
    return found if seen else None


def test_server_listens_on_this_machine_only(served):
    found = _listening(served)
    if found is None:
        pytest.skip("this machine does not show its listening sockets")
    assert found and all(address == "0100007F" for address in found)      # 127.0.0.1, not 0.0.0.0


def test_websocket_from_a_page_of_another_site_is_refused(served):
    """Cross-site WebSocket hijacking: a page of another site that opens the connection of the application gets no
    connection, so it cannot pick a role, read E or press a button."""
    assert _handshake(served, FOREIGN).split(" ")[1] == "403"
    assert _handshake(served, "http://evil.example:8501").split(" ")[1] == "403"


def test_the_application_page_loads_and_runs_over_its_own_websocket(served):
    """The page of the application itself: its HTML is served, its WebSocket opens from its own origin, and the
    script of the application runs over it to the end, drawing its title."""
    page = LOCAL.open(f"http://127.0.0.1:{served}/", timeout=30)
    assert page.status == 200 and b"<html" in page.read().lower()
    assert _handshake(served, f"http://127.0.0.1:{served}").split(" ")[1] == "101"
    client = pytest.importorskip("websockets.asyncio.client")
    if "proxy" not in inspect.signature(client.connect).parameters:
        pytest.skip("this release of websockets cannot be told to connect without a proxy")
    from streamlit.proto import BackMsg_pb2, ForwardMsg_pb2

    async def run_once():
        async with client.connect(f"ws://127.0.0.1:{served}/_stcore/stream", origin=f"http://127.0.0.1:{served}",
                                  subprotocols=["streamlit"], max_size=None, proxy=None) as ws:
            rerun = BackMsg_pb2.BackMsg()
            rerun.rerun_script.query_string = ""
            rerun.rerun_script.page_script_hash = ""
            await ws.send(rerun.SerializeToString())
            received = []
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=240)
                message = ForwardMsg_pb2.ForwardMsg()
                message.ParseFromString(raw)
                received.append(raw)
                if message.WhichOneof("type") == "script_finished":
                    return message.script_finished, b"".join(received)
    finished, blob = asyncio.run(run_once())
    assert finished == ForwardMsg_pb2.ForwardMsg.FINISHED_SUCCESSFULLY
    assert b"HALAH System" in blob


def test_websocket_from_the_address_that_the_codespace_forwards_is_accepted_and_from_another_refused(tmp_path, monkeypatch):
    """Decision Q7: the application started with the command of tools/final_run.py in a Codespace, which adds the address
    at which the Codespace forwards its port to server.corsAllowedOrigins. A WebSocket opened with that address as its
    Origin, as the browser of the owner of the Codespace opens it, is accepted; one opened from another site, or from the
    forwarded address of another Codespace, is refused, since the check of the origin stays on."""
    pytest.importorskip("streamlit")
    client = pytest.importorskip("websockets.sync.client")
    if "proxy" not in inspect.signature(client.connect).parameters:
        pytest.skip("this release of websockets cannot be told to connect without a proxy")
    from websockets.exceptions import InvalidStatus
    from tools import final_run
    for name, value in (("CODESPACES", "true"), ("CODESPACE_NAME", "fuzzy-space-waddle-7v6x"),
                        ("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")):
        monkeypatch.setenv(name, value)
    port = _free_port()
    origin = final_run.codespace_origin(port)
    command = final_run.application_command(port)
    assert origin == f"https://fuzzy-space-waddle-7v6x-{port}.app.github.dev"
    assert command[command.index("--server.corsAllowedOrigins") + 1] == origin

    def opening(origin):
        """The status of the answer to the opening of the WebSocket of the application with that Origin header."""
        try:
            with client.connect(f"ws://127.0.0.1:{port}/_stcore/stream", origin=origin, subprotocols=["streamlit"],
                                proxy=None, open_timeout=30) as ws:
                return ws.response.status_code
        except InvalidStatus as refused:
            return refused.response.status_code
    with contextlib.contextmanager(_serve)(tmp_path, command, port):
        assert opening(origin) == 101
        assert opening(FOREIGN) == 403
        assert opening(f"https://another-codespace-x2k9-{port}.app.github.dev") == 403
