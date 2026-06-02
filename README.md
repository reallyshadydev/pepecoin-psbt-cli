# pepecoin-psbt-cli

Python CLI to **create PSBT transactions** for Pepecoin using **Pepecoin Core RPC** (default datadir: `~/.pepecoin`).

Pepecoin Core 1.1.x does not expose BIP174 RPCs (`createpsbt`, `walletcreatefundedpsbt`, etc.). This tool:

1. Reads spendable UTXOs from your wallet via `listunspent`
2. Fetches previous transactions via `getrawtransaction`
3. Builds an **unsigned PSBT** locally (BIP174) for signing in Peppool, hardware wallets, or other signers
4. Can **finalize** and **broadcast** completed PSBTs via `sendrawtransaction`

For transactions signed entirely inside Core, use `fund-raw` + `sign-wallet` + `broadcast --hex`.

## Install

```bash
cd pepecoin-psbt-cli
pip install -e .
```

## Configuration

Reads `rpcuser`, `rpcpassword`, `rpcport`, `rpcconnect` from `~/.pepecoin/pepecoin.conf`, or override:

- `PEPECOIN_DATADIR`
- `PEPECOIN_RPC_URL`, `PEPECOIN_RPC_USER`, `PEPECOIN_RPC_PASSWORD`

## Examples

```bash
# Connection / wallet summary
pepecoin-psbt info

# Send 10 PEPE — outputs base64 PSBT for external signing
pepecoin-psbt create --to PRecipient...:10

# Higher fee (100 ribbits/vbyte ≈ 100k ribbits/kB)
pepecoin-psbt create --to PAddr...:1.5 --ribbits-per-vbyte 200

# OP_RETURN memo
pepecoin-psbt create --to PAddr...:0.01 --op-return "hello pep"

# Save PSBT to file
pepecoin-psbt create --to PAddr...:5 -o payment.psbt

# Inspect PSBT
pepecoin-psbt decode --psbt-file payment.psbt

# After signing — extract raw hex
pepecoin-psbt finalize --psbt-file payment-signed.psbt

# Broadcast
pepecoin-psbt broadcast --psbt-file payment-signed.psbt

# Wallet-only path (no PSBT export)
pepecoin-psbt fund-raw --to PAddr...:10 > funded.hex
pepecoin-psbt sign-wallet --hex "$(cat funded.hex)"
pepecoin-psbt broadcast --hex "$(pepecoin-psbt sign-wallet --hex "$(cat funded.hex)" 2>/dev/null)"
```

## Commands

| Command | Description |
|---------|-------------|
| `info` | RPC / chain / wallet status |
| `create` | Build unsigned PSBT from wallet UTXOs |
| `fund-raw` | `createrawtransaction` + `fundrawtransaction` |
| `decode` | Human-readable PSBT summary (JSON) |
| `finalize` | Signed PSBT → raw tx hex |
| `broadcast` | `sendrawtransaction` |
| `sign-wallet` | `signrawtransaction` with local wallet |
| `utxos` | List spendable UTXOs (JSON) |
