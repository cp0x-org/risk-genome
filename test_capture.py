import json
import unittest
from unittest.mock import patch

import capture as c
from liquidity import reading


class Capture(unittest.TestCase):
    def test_provider_window_includes_both_edges_and_the_tail(self):
        requests = []

        def limited(*args):
            if args[0] == "keccak":
                return "0x01"
            left = args[args.index("--from-block") + 1]
            right = args[args.index("--to-block") + 1]
            if right - left + 1 > 100:
                raise ValueError("provider limit")
            requests.append((left, right))
            return json.dumps([{
                "blockNumber": hex(n), "removed": False, "address": c.TOKENIZED,
                "topics": ["0x01", "0x00", f"0x{n:064x}"],
            } for n in {left, right}])

        with patch.object(c, "BEFORE_LAUNCH", 10), patch.object(c, "cast", limited):
            with self.assertRaisesRegex(ValueError, "provider limit"):
                c.candidates(211, c.TOKENIZED, None)
            addresses = c.candidates(211, c.TOKENIZED, None, log_window=100)
            self.assertEqual(requests, [(11, 110), (111, 210), (211, 211)])
            self.assertEqual({int(a, 16) for a in addresses}, {11, 110, 111, 210, 211})
            for invalid in (0, -1, True):
                with self.assertRaises(ValueError):
                    c.candidates(211, c.TOKENIZED, None, log_window=invalid)

    def test_credit_owner_not_caller(self):
        a, b = "a"*40, "b"*40
        e = {"topics": ["0x00", "0x01", "0x"+"0"*24+a, "0x"+"0"*24+b],
             "data": "0x"+"0"*24+a+"0"*64}
        self.assertEqual(c.recipient(e, "Supply"), "0x"+b)
        self.assertEqual(c.recipient(e, "LiquidationCall"), "0x"+a)
        self.assertEqual(c.recipient(e, "Transfer"), "0x"+a)
        with self.assertRaises(ValueError):
            c.recipient(dict(e, data="0x"), "LiquidationCall")

    def test_round_trip(self):
        a, b = "0x"+"a"*40, "0x"+"b"*40
        source = [(a, "direct", 20, {"x": 3, "y": 17}),
                  (b, "tokenized", 10, {"x": 10, "z": 0}),
                  (c.TREASURY, "treasury", 1, {})]
        original = repr(source)
        snap = c.normalise(123, "0x"+"1"*64, 30, 31, 31, source)
        self.assertEqual(repr(source), original)
        self.assertEqual(reading(snap)["ownerCount"], 2)
        self.assertEqual(reading(snap)["ownerClaims"], "30")
        self.assertEqual(reading(snap)["colour"], "green")
        self.assertEqual(c.normalise(123, "0x"+"1"*64, 30, 31, 31, source[::-1]), snap)
        with self.assertRaises(ValueError):
            c.normalise(123, "0x"+"1"*64, 30, 31, 31, source[:2])

    def test_reject_partial_multicall(self):
        with patch.object(c, "rpc", return_value=[[ [True, "0x"+"0"*64] ]]):
            with self.assertRaises(ValueError):
                c.balances(123, c.TOKENIZED, None, {"0x"+"1"*40, "0x"+"2"*40})
        with patch.object(c, "rpc", return_value=[[ [False, "0x"] ]]):
            with self.assertRaises(ValueError):
                c.balances(123, c.TOKENIZED, None, {"0x"+"1"*40})
