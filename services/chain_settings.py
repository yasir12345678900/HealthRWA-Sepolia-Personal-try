'''
Chain Settings for HALAH
History Access Link for Authorised Healthcare Version 1
Authors: Charles, Yasir, Daniel, Kejia, Yasmin, Farookh
Date: 2026-12-17
'''
# The settings that name a consent contract and the key that signs its transactions (CONTRACT_V4_ADDRESS,
# CONTRACT_ADDRESS, VERIFIER_ADDRESS, PRIVATE_KEY, RPC_URL, ...) are kept in the .env file of the repository: .env.example
# says to copy it there, and the deployment command (blockchain/deploy_v4.py) writes the addresses there. They are read
# here, into the environment of the process, and nowhere else first.
#
# Fail closed (decision F3): the file is read before any client of the chain is loaded, and without web3. A client that
# cannot be loaded (a release of web3 without one of the modules the client imports) must not leave the settings unread:
# the application would then see no consent contract and take a configured chain for demo mode, with the server clock,
# the local proof and the derived demonstration keys. A file that is there and cannot be read (python-dotenv not
# installed, no permission, not a file) is named by problem(): the settings it holds are unknown, so the application
# takes the chain as configured and refuses every decision with that reason, as for any other setting of a chain that
# cannot be used (blockchain_service.configuration_problem, identity_service.chain_configured,
# state_service.onchain_mode).
#
# The file is read once in a process (read_once), by the first of blockchain_service and blockchain/contract.py that is
# loaded, so that a tool that takes a setting out of its own environment after loading them (tools/final_run.py takes
# out PRIVATE_KEY) does not get it back from a later import. A setting already in the environment is kept, as
# python-dotenv does (override=False), so that a setting given to a process, even an empty one, is the one it uses.
#
# SETTINGS_FILE      the .env file of the repository
# read_once()        -> reads SETTINGS_FILE at the first call of the process; None or the reason it could not be read
# read(path=None)    -> reads the file now (SETTINGS_FILE by default); None or the reason it could not be read
# problem()          -> the reason the settings file, which is there, could not be read at the last read, or None
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_FILE = os.path.join(ROOT, ".env")
NAME = ".env"                                  # the file as a screen and the audit ledger name it, without its folder

_STATE = {"read": False, "problem": None}


def read(path=None):
    '''Reads the settings file into the environment of the process: a setting already there is kept. Returns None, or
    the reason why the file, which is there, could not be read; problem() gives the same until the next read. No file
    is no problem: the settings are then those of the environment alone (demo mode when it names no consent contract).
    The reason names the error and never a value of the file.'''
    path = path or SETTINGS_FILE
    _STATE["read"], _STATE["problem"] = True, None
    if not os.path.lexists(path):
        return None
    if not os.path.isfile(path):
        # a folder or a link that leads nowhere, which python-dotenv would read as an empty file, or a pipe, which
        # could be read only once in a process that reads the file twice (blockchain/contract.py reads it again)
        _STATE["problem"] = "it is not a file that can be read"
        return _STATE["problem"]
    try:
        from dotenv import load_dotenv
        load_dotenv(path, override=False)
    except UnicodeError as error:                  # its message would quote a byte of the file
        _STATE["problem"] = f"{type(error).__name__}: it is not text in UTF-8"
    except OSError as error:
        _STATE["problem"] = f"{type(error).__name__}: {error.strerror or error}"
    except Exception as error:                     # python-dotenv not installed, or not the one the code was written for
        _STATE["problem"] = f"{type(error).__name__}: {error}"
    return _STATE["problem"]


def read_once():
    '''read() at the first call of the process, and the reason of that read at every later call.'''
    if not _STATE["read"]:
        read()
    return _STATE["problem"]


def problem():
    '''The reason why the settings file, which is there, could not be read at the last read, or None.'''
    return _STATE["problem"]
