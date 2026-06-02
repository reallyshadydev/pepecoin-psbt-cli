"""Simple largest-first coin selection for P2PKH-heavy wallets."""

from __future__ import annotations

from dataclasses import dataclass

from .network import (
    DUST_RIBBITS,
    P2PKH_INPUT_VBYTES,
    P2PKH_OUTPUT_VBYTES,
    TX_OVERHEAD_VBYTES,
)


@dataclass
class Utxo:
    txid: str
    vout: int
    amount_ribbits: int
    address: str
    script_pubkey_hex: str
    confirmations: int


@dataclass
class Selection:
    utxos: list[Utxo]
    input_sum: int
    fee_ribbits: int
    vsize: int


def estimate_vsize(input_count: int, output_count: int, extra_vbytes: int = 0) -> int:
    return TX_OVERHEAD_VBYTES + input_count * P2PKH_INPUT_VBYTES + output_count * P2PKH_OUTPUT_VBYTES + extra_vbytes


def fee_for_vsize(vsize: int, ribbits_per_vbyte: float) -> int:
    return max(1, int((vsize * ribbits_per_vbyte) + 0.999999))


def ribbits_per_kb_to_per_vbyte(ribbits_per_kb: float) -> float:
    return ribbits_per_kb / 1000.0


def select_coins(
    utxos: list[Utxo],
    target_ribbits: int,
    output_count: int,
    ribbits_per_vbyte: float,
    extra_vbytes: int = 0,
) -> Selection | None:
    sorted_utxos = sorted(utxos, key=lambda u: u.amount_ribbits, reverse=True)
    selected: list[Utxo] = []
    total = 0
    fee = 0
    vsize = 0
    for u in sorted_utxos:
        selected.append(u)
        total += u.amount_ribbits
        vsize = estimate_vsize(len(selected), output_count, extra_vbytes)
        fee = fee_for_vsize(vsize, ribbits_per_vbyte)
        if total >= target_ribbits + fee:
            return Selection(selected, total, fee, vsize)
    return None


def change_output_count(send_ribbits: int, input_sum: int, fee: int, dust: int = DUST_RIBBITS) -> int:
    change = input_sum - send_ribbits - fee
    return 1 if change >= dust else 0
