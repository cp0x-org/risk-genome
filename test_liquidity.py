"""Acceptance examples. All amounts and identities are synthetic."""
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from liquidity import assess


def fixture():
    # 100 owners with claims 1, 2, ... 100 split across two routes.
    p = [[i, str(i)] for i in range(1, 100)]
    return {
        "chainId": 1, "block": 123, "blockHash": "0x" + "b" * 64, "asset": "TEST",
        "pool": "Example", "decimals": 0,
        "cash": "4800", "book": "5055", "totalShares": "5055",
        "routes": [
            {"id": "a", "kind": "direct", "shares": "4950", "positions": p},
            {"id": "b", "kind": "tokenized", "shares": "100", "positions": [[100, "100"]]},
            {"id": "c", "kind": "treasury", "shares": "5", "positions": []},
        ],
    }


class ExitCoverage(unittest.TestCase):
    def test_every_field(self):
        data = fixture()
        original = copy.deepcopy(data)
        out = assess(data)
        self.assertEqual(data, original)
        self.assertEqual(out, {
            "chainId": 1, "block": 123, "blockHash": "0x" + "b" * 64,
            "asset": "TEST", "pool": "Example", "decimals": 0,
            "cash": "4800", "book": "5055", "treasury": "5",
            "ownerCount": 100, "ownerClaims": "5050",
            "scenario": {"trimPct": 1, "excluded": 1, "retained": 99, "cutoff": "99",
                         "sum": "4950", "spare": "0", "gap": "150"},
            "sensitivity": {"trimPct": 3, "excluded": 3, "retained": 97, "cutoff": "97",
                            "sum": "4753", "spare": "47", "gap": "0"},
        })

    def test_three_percent_comparison_cannot_turn_primary_green(self):
        from liquidity import reading
        # Cash of 4800 covers 1 through 97 but falls short of 1 through 99.
        out = reading(fixture())
        self.assertEqual(out["colour"], "red")
        self.assertEqual(out["coverageBps"], 9696)
        self.assertEqual(out["scenario"]["gap"], "150")
        self.assertEqual(out["sensitivity"]["spare"], "47")
        self.assertNotIn("colour", out["sensitivity"])
        self.assertIn("99 of 100", out["value"])

    def test_aggregate_by_owner_and_small_sample(self):
        data = fixture()
        data["routes"][1]["positions"] = [[1, "100"]]
        data["cash"] = "100"
        out = assess(data)
        self.assertEqual(out["ownerCount"], 99)
        a, b = out["scenario"], out["sensitivity"]
        self.assertEqual((a["excluded"], a["cutoff"], a["sum"]), (0, "101", "5050"))
        self.assertEqual((b["excluded"], b["cutoff"], b["sum"]), (2, "98", "4850"))

    def test_round_by_route_then_combine_no_floats(self):
        data = fixture()
        data["routes"][0].update(shares="1", positions=[[100, "1"]])
        data["routes"][1].update(shares="1", positions=[[100, "1"]])
        data.update(book="500010", totalShares="7", cash="2")
        # floor(1 * 1500010 / 1000007) twice, not floor(2 * ratio)
        a = assess(data)
        self.assertEqual((a["ownerClaims"], a["treasury"], a["ownerCount"]), ("2", "7", 1))
        self.assertEqual(a["scenario"]["gap"], "0")
        data = fixture()
        data["cash"] = "4950"
        self.assertEqual(assess(data)["scenario"]["spare"], "0")
        big = 10**27 + 51
        data["routes"][1].update(shares=str(big), positions=[[100, str(big)]])
        data.update(totalShares=str(big+4955), book=str(big+4955), cash="0")
        out = assess(data)
        self.assertEqual(out["ownerClaims"], str(big + 4950))
        self.assertEqual(out["scenario"]["gap"], "4950")

    def test_only_the_retained_sum_drives_the_colour(self):
        from liquidity import reading
        data = fixture()
        # A different claim in the excluded group cannot change this cash test.
        for n in [100, 20000]:
            data["routes"][1].update(shares=str(n), positions=[[100, str(n)]])
            data.update(totalShares=str(4955+n), book=str(4955+n))
            for cash, expected in [(4950, "green"), (4949, "red")]:
                with self.subTest(n=n, cash=cash):
                    out = reading(dict(data, cash=str(cash)))
                    self.assertEqual(out["colour"], expected)
                    self.assertEqual(out["coverageBps"], 10000 if cash == 4950 else 9997)
                    self.assertIn("99 of 100", out["value"])
                    self.assertIn("TEST", out["value"])
                    self.assertNotIn("colour", out["sensitivity"])
                    self.assertEqual(out["scenario"]["sum"], "4950")

    def test_historical_records_reproduce(self):
        from liquidity import reading
        base = Path(__file__).parent
        for block in (25641938, 26724102):
            with self.subTest(block=block):
                data = json.loads((base / f"input-{block}.json").read_text())
                published = json.loads((base / f"feed-{block}.json").read_text())
                self.assertEqual(block, data["block"])
                self.assertEqual(reading(data), published)

    def test_fail_closed(self):
        for field, bad in [("cash", "-1"), ("book", 4.0), ("totalShares", "5054"),
                           ("block", True), ("blockHash", "x"), ("chainId", 0),
                           ("decimals", -1), ("asset", ""), ("pool", " ")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                assess(dict(fixture(), **{field: bad}))
        for patch in [{"kind": "unknown"}, {"shares": "99"}, {"id": "a"},
                      {"positions": [[1, "50"], [1, "50"]]}, {"positions": [[1, "99"]]},
                      {"positions": [[True, "100"]]}, {"positions": [[1, "0"], [2, "100"]]}]:
            data = fixture()
            data["routes"][1].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                assess(data)
        data = fixture()
        data["routes"] = data["routes"][2:]
        data.update(totalShares="5", book="5", cash="0")
        with self.assertRaises(ValueError):
            assess(data)

    def test_cli(self):
        for data in [fixture(), dict(fixture(), cash="1e2"), {}]:
            proc = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("liquidity.py"))],
                                  input=json.dumps(data), capture_output=True, text=True)
            if data == fixture():
                self.assertEqual(proc.returncode, 0)
                from liquidity import reading
                self.assertEqual(json.loads(proc.stdout), reading(data))
            else:
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(proc.stdout, "")
                self.assertTrue(proc.stderr.strip())
