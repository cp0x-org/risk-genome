"""Read a finalized Aave V4 Ethereum Core USDC snapshot with Foundry cast.

Only the two studied blocks are supported. Use an archive node via ETH_RPC_URL.
Owner numbers are local to this snapshot. No wallet addresses are exported.
"""

import argparse
import json
import re
import subprocess
import sys

from liquidity import assess


HUB = "0xcca852bc40e560adc3b1cc58ca5b55638ce826c9"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
TREASURY = "0xb9b0b8616f6bf6841972a52058132be08d723155"
TOKENIZED = "0x531e90a2376902de8915789fcc1075e3b0c153e7"
MULTICALL = "0xca11bde05977b3631167028862be2a173976ca11"
BEFORE_LAUNCH = 24558867
DEFAULT_LOG_WINDOW = 80_000
BLOCKS = {
    25641938: "0xb8e3dbada1cf9a4f1938b5bffda3366e7880185575b13f09b929e3ff1d0a33cd",
    26724102: "0x246e6d427aa84292716252cd0f7169d1e539bde76033b4a7374703e9a7685992",
}
EVENTS = {
    "Supply": "Supply(uint256,address,address,uint256,uint256)",
    "LiquidationCall": ("LiquidationCall(uint256,uint256,address,address,bool,uint256,uint256,"
                        "(int256,int256,uint256),uint256,uint256,uint256)"),
    "Transfer": "Transfer(address,address,uint256)",
}


def cast(*args):
    # Keep the RPC endpoint in the environment. Do not echo the command or user data.
    try:
        return subprocess.run(["cast", *map(str, args)], check=True, text=True,
                              capture_output=True, timeout=180).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"cast {args[0]} failed ({type(exc).__name__})") from None


def rpc(block, target, signature, *args):
    return json.loads(cast("call", target, signature, *args, "--block", block, "--json"))


def recipient(event, name):
    # A Supply may credit someone other than the caller. Liquidators can receive shares.
    if name == "LiquidationCall":
        word = event["data"][:66]
    else:
        word = event["topics"][3 if name == "Supply" else 2]
    if not re.fullmatch(r"0x0{24}[0-9a-fA-F]{40}", word):
        raise ValueError("invalid recipient")
    return "0x" + word[-40:].lower()


def candidates(block, target, reserve, log_window=DEFAULT_LOG_WINDOW):
    if type(log_window) is not int or log_window < 1:
        raise ValueError("log window must be a positive number of blocks")
    owners = set()
    topics = [] if reserve is None else [f"0x{reserve:064x}"]
    names = ["Transfer"] if reserve is None else ["Supply", "LiquidationCall"]
    for name in names:
        sig = cast("keccak", EVENTS[name])
        for start in range(BEFORE_LAUNCH + 1, block + 1, log_window):
            end = min(start + log_window - 1, block)
            rows = json.loads(cast("logs", "--from-block", start, "--to-block", end,
                                   "--address", target, "--json", sig, *topics))
            if not isinstance(rows, list):
                raise ValueError("missing event list")
            for event in rows:
                if (event["removed"] or event["address"].lower() != target
                        or not start <= int(event["blockNumber"], 16) <= end
                        or event["topics"][:1 + len(topics)] != [sig, *topics]):
                    raise ValueError("log does not match the requested range or route")
                owner = recipient(event, name)
                if int(owner, 16):
                    owners.add(owner)
    return owners


def balances(block, target, reserve, owners):
    # balanceOf(address) or getUserSuppliedShares(uint256,address)
    prefix = "0x70a08231" if reserve is None else f"0x2fa08544{reserve:064x}"
    ordered = sorted(owners)
    result = {}
    for start in range(0, len(ordered), 150):
        batch = ordered[start:start + 150]
        calls = [f"({target},false,{prefix}{owner[2:]:0>64})" for owner in batch]
        rows, = rpc(block, MULTICALL, "aggregate3((address,bool,bytes)[])((bool,bytes)[])",
                    "[" + ",".join(calls) + "]")
        if len(rows) != len(batch):
            raise ValueError("incomplete balance batch")
        for owner, (ok, raw) in zip(batch, rows):
            if ok is not True or not re.fullmatch(r"0x[0-9a-fA-F]{64}", raw):
                raise ValueError("missing share balance")
            result[owner] = int(raw, 16)
    return result


def normalise(block, block_hash, cash, book, total, routes):
    # Sort by the portfolio of shares. Identical portfolios remain distinct.
    ordered = sorted(routes, key=lambda row: row[0])
    owners = {a for _, _, _, group in ordered for a, size in group.items() if size > 0}
    ranks = sorted(owners, key=lambda a: tuple(g.get(a, 0) for _, _, _, g in ordered))
    data = {
        "chainId": 1, "block": block, "blockHash": block_hash,
        "asset": "USDC", "pool": "Aave V4 Ethereum Core Hub", "decimals": 6,
        "cash": str(cash), "book": str(book), "totalShares": str(total),
        "routes": [
            {"id": target, "kind": kind, "shares": str(shares),
             "positions": [[i, str(group[a])] for i, a in enumerate(ranks, 1) if group.get(a)]}
            for target, kind, shares, group in ordered
        ],
    }
    assess(data)  # Reconcile every share before emitting even a partial snapshot.
    return data


def capture(block, log_window=DEFAULT_LOG_WINDOW):
    def check_block():
        record = json.loads(cast("block", block, "--json"))
        if record["hash"] != BLOCKS[block] or int(record["number"], 16) != block:
            raise ValueError("block identity changed")

    def read(target, sig, *args):
        item, = rpc(block, target, sig, *args)
        return item

    check_block()
    asset = int(read(HUB, "getAssetId(address)(uint256)", USDC))
    underlying, decimals = rpc(block, HUB, "getAssetUnderlyingAndDecimals(uint256)(address,uint8)", asset)
    if underlying.lower() != USDC or int(decimals) != 6:
        raise ValueError("unexpected Core asset")

    def quantity(name):
        return int(read(HUB, name + "(uint256)(uint256)", asset))

    routes = []
    for i in range(quantity("getSpokeCount")):
        target = read(HUB, "getSpokeAddress(uint256,uint256)(address)", asset, i).lower()
        shares = int(read(HUB, "getSpokeAddedShares(uint256,address)(uint256)", asset, target))
        kind = "treasury" if target == TREASURY else "tokenized" if target == TOKENIZED else "direct"
        group = {}
        if kind != "treasury" and shares:
            reserve = None
            if kind == "tokenized":
                if (read(target, "hub()(address)").lower() != HUB
                        or read(target, "asset()(address)").lower() != USDC
                        or int(read(target, "totalSupply()(uint256)")) != shares):
                    raise ValueError("wrapper identity or supply mismatch")
            else:
                reserve = int(read(target, "getReserveId(address,uint256)(uint256)", HUB, asset))
            owners = candidates(block, target, reserve, log_window)
            group = balances(block, target, reserve, owners)
        routes.append((target, kind, shares, group))

    data = normalise(block, BLOCKS[block], quantity("getAssetLiquidity"),
                     quantity("getAddedAssets"), quantity("getAddedShares"), routes)
    check_block()
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("block", type=int, choices=sorted(BLOCKS))
    parser.add_argument("--log-window", type=int, default=DEFAULT_LOG_WINDOW,
                        help="maximum blocks per event query, inclusive (default %(default)s)")
    args = parser.parse_args()
    if args.log_window < 1:
        parser.error("--log-window must be positive")
    try:
        print(json.dumps(capture(args.block, args.log_window), separators=(",", ":")))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        print(f"Could not verify snapshot: {exc}", file=sys.stderr)
        sys.exit(1)
