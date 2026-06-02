"""Build unsigned PSBTs from Pepecoin Core wallet UTXOs."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import BinaryIO

from embit.finalizer import finalize_psbt
from embit.psbt import PSBT, InputScope, OutputScope
from embit.script import Script
from embit.transaction import Transaction, TransactionInput, TransactionOutput

from . import network as _network  # noqa: F401 — register pepecoin in embit NETWORKS
from .coinselect import Utxo, change_output_count, select_coins
from .network import COIN, DUST_RIBBITS
from .rpc import PepecoinRpc, parse_amount_pepe, ribbits_to_pepe


@dataclass
class Payment:
    address: str | None = None
    amount_ribbits: int = 0
    script_hex: str | None = None  # OP_RETURN or raw scriptPubKey hex


@dataclass
class BuildResult:
    psbt_base64: str
    fee_ribbits: int
    change_ribbits: int
    input_count: int


def _reverse_txid_hex(txid: str) -> bytes:
    return bytes.fromhex(txid)[::-1]


def op_return_script_hex(payload: bytes) -> str:
    if len(payload) <= 75:
        script = bytes([0x6A, len(payload)]) + payload
    elif len(payload) <= 255:
        script = bytes([0x6A, 0x4C, len(payload)]) + payload
    else:
        raise ValueError("OP_RETURN payload too large (max 255 bytes)")
    return script.hex()


def utxos_from_rpc(rpc: PepecoinRpc, addresses: list[str] | None, minconf: int) -> list[Utxo]:
    params: list = [minconf, 9999999]
    if addresses:
        params.append(addresses)
    rows = rpc.call("listunspent", params)
    out: list[Utxo] = []
    for row in rows:
        if not row.get("spendable", True):
            continue
        if not row.get("solvable", True):
            continue
        out.append(
            Utxo(
                txid=row["txid"],
                vout=int(row["vout"]),
                amount_ribbits=int(round(float(row["amount"]) * COIN)),
                address=row.get("address", ""),
                script_pubkey_hex=row["scriptPubKey"],
                confirmations=int(row.get("confirmations", 0)),
            )
        )
    return out


def _fetch_prev_tx(rpc: PepecoinRpc, txid: str) -> Transaction:
    hex_tx = rpc.call("getrawtransaction", [txid, False])
    return Transaction.parse(bytes.fromhex(hex_tx))


def build_psbt(
    rpc: PepecoinRpc,
    payments: list[Payment],
    *,
    change_address: str | None = None,
    from_addresses: list[str] | None = None,
    minconf: int = 1,
    ribbits_per_vbyte: float = 100.0,
    locktime: int = 0,
) -> BuildResult:
    if not payments:
        raise ValueError("At least one output is required")

    send_total = sum(p.amount_ribbits for p in payments if p.address)
    op_return_count = sum(1 for p in payments if p.script_hex and not p.address)
    extra_vbytes = 0
    for p in payments:
        if p.script_hex:
            # OP_RETURN output: 8 value + 1 len + script (~9 + script len) in typical txs
            script_len = len(bytes.fromhex(p.script_hex))
            extra_vbytes += 9 + script_len

    utxos = utxos_from_rpc(rpc, from_addresses, minconf)
    if not utxos:
        raise RuntimeError("No spendable UTXOs found (try --from or lower --minconf)")

    # Initial output count: payments + possible change
    base_outputs = len(payments)
    guess_outputs = base_outputs + 1
    sel = select_coins(utxos, send_total, guess_outputs, ribbits_per_vbyte, extra_vbytes)
    if not sel:
        raise RuntimeError("Insufficient funds for outputs + fee")

    change_count = change_output_count(send_total, sel.input_sum, sel.fee_ribbits)
    output_count = base_outputs + change_count
    if change_count == 0 and output_count != guess_outputs:
        sel = select_coins(utxos, send_total, output_count, ribbits_per_vbyte, extra_vbytes)
        if not sel:
            raise RuntimeError("Insufficient funds for outputs + fee")

    change_ribbits = sel.input_sum - send_total - sel.fee_ribbits
    if change_count and change_ribbits < DUST_RIBBITS:
        change_count = 0
        change_ribbits = 0
        output_count = base_outputs
        sel = select_coins(utxos, send_total, output_count, ribbits_per_vbyte, extra_vbytes)
        if not sel:
            raise RuntimeError("Insufficient funds (change would be dust)")

    if change_count and not change_address:
        change_address = rpc.call("getrawchangeaddress", [])

    psbt = PSBT(tx=Transaction(version=2, vin=[], vout=[], locktime=locktime))

    for u in sel.utxos:
        prev_tx = _fetch_prev_tx(rpc, u.txid)
        inp = InputScope(vin=TransactionInput(_reverse_txid_hex(u.txid), u.vout))
        inp.non_witness_utxo = prev_tx
        psbt.inputs.append(inp)

    for p in payments:
        if p.script_hex:
            script = Script(bytes.fromhex(p.script_hex))
            psbt.outputs.append(OutputScope(vout=TransactionOutput(0, script)))
        elif p.address:
            script = Script.from_address(p.address)
            psbt.outputs.append(OutputScope(vout=TransactionOutput(p.amount_ribbits, script)))
        else:
            raise ValueError("Each payment needs --to or --op-return")

    if change_count and change_address:
        script = Script.from_address(change_address)
        psbt.outputs.append(OutputScope(vout=TransactionOutput(change_ribbits, script)))

    psbt_base64 = base64.b64encode(psbt.serialize()).decode()
    return BuildResult(
        psbt_base64=psbt_base64,
        fee_ribbits=sel.fee_ribbits,
        change_ribbits=change_ribbits if change_count else 0,
        input_count=len(sel.utxos),
    )


def load_psbt(path: str | None, data: str | None) -> PSBT:
    raw: bytes
    if path:
        content = open(path, "rb").read().strip()
        if content.startswith(b"cHNid"):
            raw = base64.b64decode(content)
        else:
            raw = bytes.fromhex(content.decode() if isinstance(content, bytes) else content)
    elif data:
        s = data.strip()
        if s.startswith("cHNid"):
            raw = base64.b64decode(s)
        elif s.startswith("70736274"):
            raw = bytes.fromhex(s)
        else:
            raw = base64.b64decode(s)
    else:
        raise ValueError("Provide --psbt, --psbt-file, or stdin")
    return PSBT.parse(raw)


def write_psbt(psbt: PSBT, stream: BinaryIO | None = None, as_base64: bool = True) -> str:
    blob = psbt.serialize()
    if as_base64:
        text = base64.b64encode(blob).decode()
    else:
        text = blob.hex()
    if stream:
        stream.write((text + "\n").encode())
    return text


def finalize_and_extract(psbt: PSBT) -> Transaction:
    tx = finalize_psbt(psbt)
    if tx is None:
        raise RuntimeError("PSBT is not fully signed (finalize returned nothing)")
    return tx


def decode_psbt_summary(psbt: PSBT) -> dict:
    tx = psbt.tx
    inputs = []
    for i, inp in enumerate(psbt.inputs):
        item = {"index": i, "txid": tx.vin[i].txid[::-1].hex(), "vout": tx.vin[i].vout}
        if inp.non_witness_utxo:
            item["non_witness_utxo_txid"] = inp.non_witness_utxo.txid()[::-1].hex()
        if inp.witness_utxo:
            item["witness_utxo_value"] = inp.witness_utxo.value
        if inp.partial_sigs:
            item["partial_sigs"] = len(inp.partial_sigs)
        inputs.append(item)
    outputs = []
    for i, out in enumerate(tx.vout):
        outputs.append(
            {
                "index": i,
                "value_pepe": ribbits_to_pepe(out.value),
                "script_hex": out.script_pubkey.serialize().hex(),
            }
        )
    return {
        "version": tx.version,
        "locktime": tx.locktime,
        "inputs": inputs,
        "outputs": outputs,
    }


def fund_via_core(
    rpc: PepecoinRpc,
    payments: list[Payment],
    *,
    change_address: str | None = None,
    fee_rate_per_kb: float | None = None,
    subtract_fee_from: list[int] | None = None,
) -> dict:
    """Legacy path: createrawtransaction + fundrawtransaction (no PSBT in Core 1.1)."""
    outputs: dict = {}
    for p in payments:
        if p.address:
            outputs[p.address] = p.amount_ribbits / COIN
        elif p.script_hex:
            outputs["data"] = p.script_hex
    raw = rpc.call("createrawtransaction", [[], outputs])
    options: dict = {}
    if change_address:
        options["changeAddress"] = change_address
    if fee_rate_per_kb is not None:
        options["feeRate"] = fee_rate_per_kb
    if subtract_fee_from:
        options["subtractFeeFromOutputs"] = subtract_fee_from
    return rpc.call("fundrawtransaction", [raw, options])
