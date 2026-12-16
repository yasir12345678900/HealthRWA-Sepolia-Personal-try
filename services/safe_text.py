'''
Safe Text for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-12-17
'''
# What the application shows on a screen, writes into the audit ledger E, the database, a log or an evidence file, and
# how a value is put into those places:
#
#   - an RPC endpoint can hold the key of its provider in the user part, the path or the query of its URL (for example
#     https://<host>/v3/<key>), and the error of a connection names that URL. Only the scheme and the host of an endpoint
#     are shown or recorded (endpoint), and every text that comes from an error of the chain is passed through redact
#     before it is shown or recorded, and before it is cut to a length, so that no part of a key survives the cut.
#   - Streamlit renders Markdown in st.markdown, st.write, st.info, st.success, st.warning, st.error, st.caption and the
#     label of a button. A value that comes from a record of E or of the consent store, or from typed input, is drawn
#     through markdown_text, so that no link, image, code span, emphasis or line of its own is made of it.
#   - a spreadsheet that opens a CSV file takes a cell that starts with =, +, -, @, a tab or a carriage return as a
#     formula. Every text cell of a CSV file the code writes is passed through csv_cell.
#
# endpoint(url)          -> "https://<host>": the scheme and the host of an endpoint, never its user part, path or query
# redact(text, *urls)    -> the text with every URL in it reduced to its endpoint and every part of the configured RPC
#                           endpoint that can hold a key replaced by <hidden>
# markdown_text(value)   -> the value as text that Streamlit's Markdown draws as it is
# csv_cell(value)        -> the value as a CSV cell that a spreadsheet takes as text
# csv_row(row)           -> csv_cell applied to every value of a row (a dict)
# csv_frame(frame)       -> csv_cell applied to every cell of a pandas DataFrame
import os
import re
import unicodedata
from urllib.parse import parse_qsl, urlsplit

HIDDEN = "<hidden>"
NOT_SHOWN = "<endpoint not shown>"

# The settings that name an RPC endpoint. redact takes them from the environment beside the URLs it is given.
RPC_SETTINGS = ("RPC_URL",)

# A URL inside a text: a scheme of the web or of a WebSocket, then everything up to a space, a quote or a bracket.
_URL = re.compile(r"(?i)\b(?:https?|wss?)://[^\s'\"<>()\[\]{}|\\^`]+")

# A part of an endpoint shorter than this cannot hold a key, and replacing it would change ordinary words of a text.
_SHORTEST_PART = 4

# ASCII punctuation, each character of which Markdown may read as syntax.
_PUNCTUATION = re.compile(r"([!-/:-@\[-`{-~])")

# The first characters of a cell that a spreadsheet takes as the start of a formula.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def endpoint(url):
    """The scheme and the host of an endpoint (with its port when it names one), as it may be shown or recorded:
    https://<host>. The user part, the path, the query and the fragment are left out, because a provider of RPC
    endpoints puts its key in one of them. A value that is not a URL with a scheme and a host is not shown at all."""
    if not url:
        return ""
    try:
        parts = urlsplit(str(url).strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return NOT_SHOWN
    if not parts.scheme or not host:
        return NOT_SHOWN
    host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme.lower()}://{host}" + (f":{port}" if port else "")


def _configured(urls):
    """The endpoints to hide: those given and those the settings name."""
    found = [str(u) for u in urls if u]
    found += [os.environ[name] for name in RPC_SETTINGS if os.environ.get(name)]
    return list(dict.fromkeys(found))


def _secret_parts(url):
    """The parts of an endpoint that can hold a key: the path with its query, the path, its query and the user part,
    the path also without the slash it starts with, each segment of the path, and each parameter of the query and its
    value alone, so that a key is hidden wherever an error names it."""
    try:
        parts = urlsplit(url.strip())
        user, password = parts.username, parts.password
        pairs = parse_qsl(parts.query, keep_blank_values=True)
    except ValueError:
        return [url]
    path = parts.path.rstrip("/")
    found = [path + ("?" + parts.query if parts.query else ""), path, path.lstrip("/"), parts.query, parts.fragment,
             user, password]
    found += path.split("/") + parts.query.split("&") + [value for _name, value in pairs]
    return [p for p in found if p and len(p) >= _SHORTEST_PART]


def _endpoint_in_text(found):
    """A URL found in a text, reduced to its endpoint. A mark of punctuation that ends the sentence after it (a colon,
    a full stop, a comma) is a part of the text and is kept: "error at https://host: boom" stays a sentence."""
    url = found.group(0)
    bare = url.rstrip(".,:;!?")
    return endpoint(bare) + url[len(bare):]


def redact(text, *urls):
    """`text` as it may be shown or recorded. Every URL in it is reduced to its scheme and host (endpoint), and every
    part of an RPC endpoint that can hold a key is replaced by <hidden>: the endpoints given in `urls` and the one the
    setting RPC_URL names. An error of web3 or of requests can name the endpoint in full, its host with its path
    ("Max retries exceeded with url: /v3/<key>"), or the path alone, so the parts are replaced wherever they stand.
    Call it before the text is cut to a length."""
    text = "" if text is None else str(text)
    configured = _configured(urls)
    for url in sorted(configured, key=len, reverse=True):
        for form in (url, url.rstrip("/")):
            if form:
                text = text.replace(form, endpoint(url))
    text = _URL.sub(_endpoint_in_text, text)
    parts = {part for url in configured for part in _secret_parts(url)}
    for part in sorted(parts, key=len, reverse=True):
        text = text.replace(part, HIDDEN)
    return text


def markdown_text(value):
    """A value from a record or from typed input, as text that Streamlit's Markdown draws as it is: a control or format
    character (a line break, a tab, a direction mark) becomes a space, so that the value starts no line or block of its
    own, and every ASCII punctuation character is escaped with a backslash, so that no link, image, code span, emphasis,
    heading, colour or emoji shortcode is made of it. Draw it outside a code span: a backslash does not escape there."""
    text = "".join(" " if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") else ch for ch in str(value))
    return _PUNCTUATION.sub(r"\\\1", text)


def csv_cell(value):
    """A value as a cell of a CSV file the code writes: a text that starts with =, +, -, @, a tab or a carriage return
    is prefixed with a single quote, so that a spreadsheet that opens the file takes it as text and not as a formula.
    A number, a boolean and None are written as they are: they are not text that a spreadsheet reads as a formula."""
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    return value


def csv_row(row):
    """csv_cell applied to every value of a row of a CSV file (a dict)."""
    return {name: csv_cell(value) for name, value in row.items()}


def csv_frame(frame):
    """csv_cell applied to every cell of a pandas DataFrame, before it is written as CSV. A column of numbers keeps
    its numbers."""
    return frame.apply(lambda column: column.map(csv_cell))
