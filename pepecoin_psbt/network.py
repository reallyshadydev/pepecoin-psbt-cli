"""Pepecoin mainnet parameters (matches bitcoinjs-lib PEPE_NETWORK in pep-blackjack)."""

from embit.misc import const
from embit.networks import NETWORKS

PEPECOIN_MAINNET = {
    "name": "Pepecoin",
    "wif": b"\x9e",
    "p2pkh": b"\x38",
    "p2sh": b"\x16",
    "bech32": "pep",
    "xprv": b"\x02\xfa\xc3\x98",
    "xpub": b"\x02\xfa\xca\xfd",
    "yprv": b"\x02\xfa\xc3\x98",
    "zprv": b"\x02\xfa\xc3\x98",
    "Yprv": b"\x02\xfa\xc3\x98",
    "Zprv": b"\x02\xfa\xc3\x98",
    "ypub": b"\x02\xfa\xca\xfd",
    "zpub": b"\x02\xfa\xca\xfd",
    "Ypub": b"\x02\xfa\xca\xfd",
    "Zpub": b"\x02\xfa\xca\xfd",
    "bip32": const(0),
}

NETWORKS["pepecoin"] = PEPECOIN_MAINNET

COIN = 100_000_000  # 1 PEPE = 1e8 ribbits (smallest units)
DUST_RIBBITS = 100_000
P2PKH_INPUT_VBYTES = 148
P2PKH_OUTPUT_VBYTES = 34
TX_OVERHEAD_VBYTES = 10
