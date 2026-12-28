"""Aave V4 cash test for simultaneous withdrawals from one Hub asset."""

import json
import re
import sys


UINT256_MAX = (1 << 256) - 1
VIRTUAL_AMOUNT = 1_000_000
UNSIGNED_DECIMAL = re.compile(r"0|[1-9][0-9]*")
BLOCK_HASH = re.compile(r"0x[0-9a-fA-F]{64}")
SNAPSHOT_FIELDS = {
    "chainId", "block", "blockHash", "asset", "pool", "decimals",
    "cash", "book", "totalShares", "routes",
}
ROUTE_FIELDS = {"id", "kind", "shares", "positions"}


def _require_fields(value, fields, label):
    if not isinstance(value, dict) or value.keys() != fields:
        raise ValueError(f"invalid {label} fields")


def _integer(value, label, minimum=0, maximum=UINT256_MAX):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"invalid {label}")
    return value


def _amount(value, label, minimum=0):
    if (
        not isinstance(value, str)
        or len(value) > 78
        or UNSIGNED_DECIMAL.fullmatch(value) is None
    ):
        raise ValueError(f"invalid {label}")
    return _integer(int(value), label, minimum)


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid {label}")
    return value


def _route_claims(routes, book, total_shares):
    if not isinstance(routes, list):
        raise ValueError("routes must be an array")

    numerator = book + VIRTUAL_AMOUNT
    denominator = total_shares + VIRTUAL_AMOUNT
    route_ids = set()
    route_shares = 0
    treasury = 0
    owners = {}
    for route in routes:
        _require_fields(route, ROUTE_FIELDS, "route")
        route_id = _text(route["id"], "route id")
        if route_id in route_ids:
            raise ValueError("duplicate route id")
        route_ids.add(route_id)

        kind = route["kind"]
        if kind not in ("direct", "tokenized", "treasury"):
            raise ValueError("unknown route kind")
        shares = _amount(route["shares"], "route shares")
        route_shares += shares
        positions = route["positions"]
        if not isinstance(positions, list):
            raise ValueError("positions must be an array")

        if kind == "treasury":
            if positions:
                raise ValueError("treasury route must have no positions")
            treasury += shares * numerator // denominator
            continue

        route_owners = set()
        position_shares = 0
        for position in positions:
            if not isinstance(position, list) or len(position) != 2:
                raise ValueError("invalid position")
            owner = _integer(position[0], "owner index", minimum=1)
            if owner in route_owners:
                raise ValueError("duplicate owner on route")
            route_owners.add(owner)

            shares_held = _amount(position[1], "position shares", minimum=1)
            position_shares += shares_held
            claim = shares_held * numerator // denominator
            owners[owner] = owners.get(owner, 0) + claim

        if position_shares != shares:
            raise ValueError("position shares do not match route shares")

    if route_shares != total_shares:
        raise ValueError("route shares do not match totalShares")
    return owners, treasury


def _cohort(claims, cash, trim_pct):
    """Ascending claims. Keep at least the requested fraction of addresses."""
    excluded = len(claims) * trim_pct // 100
    retained = len(claims) - excluded
    retained_sum = sum(claims[:retained])
    return {
        "trimPct": trim_pct,
        "excluded": excluded,
        "retained": retained,
        "cutoff": str(claims[retained - 1]),
        "sum": str(retained_sum),
        "spare": str(max(0, cash - retained_sum)),
        "gap": str(max(0, retained_sum - cash)),
    }


def assess(data):
    """Return coverage for a validated snapshot without modifying it."""
    _require_fields(data, SNAPSHOT_FIELDS, "snapshot")
    chain_id = _integer(data["chainId"], "chainId", minimum=1)
    block = _integer(data["block"], "block", minimum=1)
    block_hash = data["blockHash"]
    if not isinstance(block_hash, str) or BLOCK_HASH.fullmatch(block_hash) is None:
        raise ValueError("invalid blockHash")
    asset = _text(data["asset"], "asset")
    pool = _text(data["pool"], "pool")
    decimals = _integer(data["decimals"], "decimals", maximum=255)
    cash = _amount(data["cash"], "cash")
    book = _amount(data["book"], "book", minimum=1)
    total_shares = _amount(data["totalShares"], "totalShares", minimum=1)

    owners, treasury = _route_claims(data["routes"], book, total_shares)
    claims = sorted(claim for claim in owners.values() if claim > 0)
    if not claims:
        raise ValueError("no owners with positive claims")
    owner_claims = sum(claims)

    return {
        "chainId": chain_id,
        "block": block,
        "blockHash": block_hash,
        "asset": asset,
        "pool": pool,
        "decimals": decimals,
        "cash": str(cash),
        "book": str(book),
        "treasury": str(treasury),
        "ownerCount": len(claims),
        "ownerClaims": str(owner_claims),
        "scenario": _cohort(claims, cash, 1),
        "sensitivity": _cohort(claims, cash, 3),
    }


def _units(raw, decimals):
    whole, fraction = divmod(int(raw), 10**decimals)
    suffix = f".{fraction:0{decimals}d}".rstrip("0") if fraction else ""
    return f"{whole:,}{suffix}"


def reading(data):
    """Only the primary group's cash constraint carries a colour."""
    out = assess(data)
    cohort = out["scenario"]
    covered = cohort["gap"] == "0"
    n, kept = out["ownerCount"], cohort["retained"]
    difference = _units(cohort["spare" if covered else "gap"], out["decimals"])
    direction = "left" if covered else "short"
    covered_bps = min(10000, int(out["cash"]) * 10000 // int(cohort["sum"]))
    out.update({
        "provider": "Risk Genome by cp0x, the team behind DeFi DNA",
        "methodVersion": "0.3-draft",
        "protocolId": "aave-v4",
        "coverageBps": covered_bps,
        "scope": "Supplier access to existing cash only. Simultaneous requests, no other flows.",
        "colour": "green" if covered else "red",
        "value": (f"{out['pool']} · {out['asset']} · cash covers "
                  f"{covered_bps // 100}.{covered_bps % 100:02d}% of simultaneous requests "
                  f"by the smallest {kept} of {n} balances · {difference} {out['asset']} {direction}"),
        "action": ("Recheck pool cash and individual withdrawal eligibility before relying on it."
                   if covered else
                   "Keep a separate source for time-critical payments before committing funds."),
        "limits": ("A cash gap means some requests cannot settle immediately. "
                   "This test does not determine principal loss, waiting time or wallet eligibility."),
    })
    return out


def _unique_object(pairs):
    obj = {}
    for field, value in pairs:
        if field in obj:
            raise ValueError("duplicate JSON field")
        obj[field] = value
    return obj


def _invalid_constant(_):
    raise ValueError("invalid JSON constant")


def _main():
    try:
        data = json.loads(
            sys.stdin.buffer.read().decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
        result = reading(data)
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        print("Invalid input: malformed JSON", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Invalid input: {error}", file=sys.stderr)
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
