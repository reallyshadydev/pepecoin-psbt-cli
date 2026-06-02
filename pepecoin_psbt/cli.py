#!/usr/bin/env python3
"""Command-line interface for Pepecoin PSBT workflows."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .builder import (
    BuildResult,
    Payment,
    build_psbt,
    decode_psbt_summary,
    finalize_and_extract,
    fund_via_core,
    load_psbt,
    op_return_script_hex,
    write_psbt,
)
from .coinselect import ribbits_per_kb_to_per_vbyte
from .network import COIN
from .rpc import PepecoinRpc, default_datadir, parse_amount_pepe, ribbits_to_pepe


def _rpc_from_args(args: argparse.Namespace) -> PepecoinRpc:
    return PepecoinRpc(
        url=args.rpc_url,
        user=args.rpc_user,
        password=args.rpc_password,
        datadir=Path(args.datadir) if args.datadir else None,
        timeout=args.rpc_timeout,
    )


def _parse_to(spec: str) -> Payment:
    if ":" not in spec:
        raise argparse.ArgumentTypeError(f"Expected ADDRESS:AMOUNT, got {spec!r}")
    address, amount = spec.rsplit(":", 1)
    return Payment(address=address.strip(), amount_ribbits=parse_amount_pepe(amount.strip()))


def _read_psbt_arg(args: argparse.Namespace):
    if args.psbt_file:
        return load_psbt(args.psbt_file, None)
    if args.psbt:
        return load_psbt(None, args.psbt)
    if not sys.stdin.isatty():
        data = sys.stdin.read().strip()
        if data:
            return load_psbt(None, data)
    raise SystemExit("Provide --psbt, --psbt-file, or pipe PSBT on stdin")


def cmd_info(args: argparse.Namespace) -> int:
    rpc = _rpc_from_args(args)
    info = rpc.call("getblockchaininfo")
    wallet = rpc.call("getwalletinfo")
    print(json.dumps({"rpc_url": rpc.url, "datadir": str(rpc.datadir), "chain": info.get("chain"), "blocks": info.get("blocks"), "wallet": wallet.get("walletname"), "balance": wallet.get("balance")}, indent=2))
    return 0


def cmd_create(args: argparse.Namespace) -> int:
    rpc = _rpc_from_args(args)
    payments: list[Payment] = list(args.to or [])
    for payload in args.op_return or []:
        if payload.startswith("hex:"):
            data = bytes.fromhex(payload[4:])
        else:
            data = payload.encode("utf-8")
        payments.append(Payment(script_hex=op_return_script_hex(data)))

    if not payments:
        print("error: at least one --to or --op-return required", file=sys.stderr)
        return 1

    ribbits_per_vbyte = args.ribbits_per_vbyte
    if args.fee_rate_per_kb is not None:
        ribbits_per_vbyte = ribbits_per_kb_to_per_vbyte(args.fee_rate_per_kb)

    result = build_psbt(
        rpc,
        payments,
        change_address=args.change,
        from_addresses=args.from_address,
        minconf=args.minconf,
        ribbits_per_vbyte=ribbits_per_vbyte,
        locktime=args.locktime,
    )
    _print_create_result(result, args)
    if args.output:
        Path(args.output).write_text(result.psbt_base64 + "\n", encoding="utf-8")
    return 0


def _print_create_result(result: BuildResult, args: argparse.Namespace) -> None:
    summary = {
        "inputs": result.input_count,
        "fee_pepe": ribbits_to_pepe(result.fee_ribbits),
        "change_pepe": ribbits_to_pepe(result.change_ribbits) if result.change_ribbits else "0",
    }
    if args.json:
        print(json.dumps({"psbt": result.psbt_base64, **summary}, indent=2))
    else:
        print(f"# inputs={summary['inputs']} fee={summary['fee_pepe']} PEPE change={summary['change_pepe']} PEPE", file=sys.stderr)
        print(result.psbt_base64)


def cmd_fund_raw(args: argparse.Namespace) -> int:
    """Use Core createrawtransaction + fundrawtransaction (wallet must hold keys)."""
    rpc = _rpc_from_args(args)
    payments = list(args.to or [])
    for payload in args.op_return or []:
        data = bytes.fromhex(payload[4:]) if payload.startswith("hex:") else payload.encode()
        payments.append(Payment(script_hex=op_return_script_hex(data)))
    funded = fund_via_core(
        rpc,
        payments,
        change_address=args.change,
        fee_rate_per_kb=args.fee_rate_per_kb,
        subtract_fee_from=args.subtract_fee_from,
    )
    if args.json:
        print(json.dumps(funded, indent=2))
    else:
        print(funded["hex"])
        print(f"# fee={funded['fee']} PEPE changepos={funded['changepos']}", file=sys.stderr)
    return 0


def cmd_decode(args: argparse.Namespace) -> int:
    psbt = _read_psbt_arg(args)
    summary = decode_psbt_summary(psbt)
    try:
        summary["fee_pepe"] = ribbits_to_pepe(psbt.fee())
    except Exception:
        pass
    print(json.dumps(summary, indent=2))
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    psbt = _read_psbt_arg(args)
    tx = finalize_and_extract(psbt)
    hex_tx = tx.serialize().hex()
    if args.json:
        print(json.dumps({"hex": hex_tx}, indent=2))
    else:
        print(hex_tx)
    return 0


def cmd_broadcast(args: argparse.Namespace) -> int:
    rpc = _rpc_from_args(args)
    if args.hex:
        raw = args.hex.strip()
    else:
        psbt = _read_psbt_arg(args)
        tx = finalize_and_extract(psbt)
        raw = tx.serialize().hex()
    txid = rpc.call("sendrawtransaction", [raw])
    print(txid)
    return 0


def cmd_sign_wallet(args: argparse.Namespace) -> int:
    """Sign a funded raw hex tx with the local wallet (not PSBT-aware)."""
    rpc = _rpc_from_args(args)
    raw = args.hex.strip() if args.hex else _read_psbt_arg(args).tx.serialize().hex()
    signed = rpc.call("signrawtransaction", [raw])
    if args.json:
        print(json.dumps(signed, indent=2))
    else:
        print(signed["hex"])
        if not signed.get("complete"):
            print("# signing incomplete", file=sys.stderr)
    return 0 if signed.get("complete") else 2


def cmd_utxos(args: argparse.Namespace) -> int:
    rpc = _rpc_from_args(args)
    from .builder import utxos_from_rpc

    utxos = utxos_from_rpc(rpc, args.from_address, args.minconf)
    rows = [
        {
            "txid": u.txid,
            "vout": u.vout,
            "address": u.address,
            "amount_pepe": ribbits_to_pepe(u.amount_ribbits),
            "confirmations": u.confirmations,
        }
        for u in utxos[: args.limit]
    ]
    print(json.dumps(rows, indent=2))
    if len(utxos) > args.limit:
        print(f"# showing {args.limit} of {len(utxos)}", file=sys.stderr)
    return 0


def _add_rpc_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--datadir", default=str(default_datadir()), help="Pepecoin data directory (default: ~/.pepecoin)")
    p.add_argument("--rpc-url", help="RPC URL (default: from pepecoin.conf or PEPECOIN_RPC_URL)")
    p.add_argument("--rpc-user", help="RPC user (default: pepecoin.conf / PEPECOIN_RPC_USER)")
    p.add_argument("--rpc-password", help="RPC password (default: pepecoin.conf / PEPECOIN_RPC_PASSWORD)")
    p.add_argument("--rpc-timeout", type=int, default=120)


def _add_output_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("-o", "--output", help="Write PSBT base64 to file")
    p.add_argument("--json", action="store_true", help="JSON output")


def _add_psbt_input_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--psbt", help="PSBT as base64 or hex string")
    p.add_argument("--psbt-file", help="Path to PSBT file")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pepecoin-psbt",
        description="Build and manage PSBT transactions using Pepecoin Core RPC (~/.pepecoin).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="Show RPC and wallet status")
    _add_rpc_flags(p_info)
    p_info.set_defaults(func=cmd_info)

    p_create = sub.add_parser(
        "create",
        help="Build unsigned PSBT from wallet UTXOs (for external signing)",
    )
    _add_rpc_flags(p_create)
    _add_output_flags(p_create)
    p_create.add_argument("--to", action="append", type=_parse_to, metavar="ADDRESS:AMOUNT", help="Payment output (amount in PEPE)")
    p_create.add_argument("--op-return", action="append", metavar="TEXT", help="OP_RETURN payload (prefix hex: for raw bytes)")
    p_create.add_argument("--from", dest="from_address", action="append", metavar="ADDRESS", help="Only spend UTXOs paid to these addresses")
    p_create.add_argument("--change", help="Change address (default: getrawchangeaddress)")
    p_create.add_argument("--minconf", type=int, default=1)
    p_create.add_argument("--ribbits-per-vbyte", type=float, default=100.0, help="Fee rate in ribbits/vbyte (default 100)")
    p_create.add_argument("--fee-rate-per-kb", type=float, help="Fee rate in PEPE/kB (overrides --ribbits-per-vbyte)")
    p_create.add_argument("--locktime", type=int, default=0)
    p_create.set_defaults(func=cmd_create)

    p_fund = sub.add_parser(
        "fund-raw",
        help="Fund via createrawtransaction + fundrawtransaction (wallet signs with sign-wallet)",
    )
    _add_rpc_flags(p_fund)
    p_fund.add_argument("--to", action="append", type=_parse_to, metavar="ADDRESS:AMOUNT")
    p_fund.add_argument("--op-return", action="append")
    p_fund.add_argument("--change", help="changeAddress for fundrawtransaction")
    p_fund.add_argument("--fee-rate-per-kb", type=float, help="feeRate in PEPE per KB")
    p_fund.add_argument("--subtract-fee-from", type=int, nargs="*", dest="subtract_fee_from", metavar="VOUT")
    p_fund.add_argument("--json", action="store_true")
    p_fund.set_defaults(func=cmd_fund_raw)

    p_decode = sub.add_parser("decode", help="Decode PSBT to JSON summary")
    _add_psbt_input_flags(p_decode)
    p_decode.set_defaults(func=cmd_decode)

    p_fin = sub.add_parser("finalize", help="Finalize signed PSBT to raw transaction hex")
    _add_psbt_input_flags(p_fin)
    p_fin.add_argument("--json", action="store_true")
    p_fin.set_defaults(func=cmd_finalize)

    p_bc = sub.add_parser("broadcast", help="Finalize (if needed) and broadcast via sendrawtransaction")
    _add_rpc_flags(p_bc)
    _add_psbt_input_flags(p_bc)
    p_bc.add_argument("--hex", help="Already-finalized raw tx hex (skip PSBT)")
    p_bc.set_defaults(func=cmd_broadcast)

    p_sign = sub.add_parser("sign-wallet", help="Sign raw tx with Pepecoin Core wallet keys")
    _add_rpc_flags(p_sign)
    _add_psbt_input_flags(p_sign)
    p_sign.add_argument("--hex", help="Raw transaction hex to sign")
    p_sign.add_argument("--json", action="store_true")
    p_sign.set_defaults(func=cmd_sign_wallet)

    p_utxo = sub.add_parser("utxos", help="List spendable wallet UTXOs (JSON)")
    _add_rpc_flags(p_utxo)
    p_utxo.add_argument("--from", dest="from_address", action="append", metavar="ADDRESS")
    p_utxo.add_argument("--minconf", type=int, default=1)
    p_utxo.add_argument("--limit", type=int, default=50)
    p_utxo.set_defaults(func=cmd_utxos)

    return parser


def main(argv: list[str] | None = None) -> int:
    import pepecoin_psbt.network  # noqa: F401 — register pepecoin in embit NETWORKS

    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
