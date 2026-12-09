#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import copy
import unittest
from compare_frame_cadence import compare, distribution, summarize


def report(intervals):
    return {"source_commit":"fixture", "appearance":"dark", "qt":"6.12.1", "platform":"offscreen",
            "backend_requested":"software","frame_samples_complete":True,
            "trials":[{"selection":str(i),"frame_swaps":len(values)+1,"intervals_ms":values}
                      for i,values in enumerate(intervals)]}


class CadenceTests(unittest.TestCase):
    def test_no_sample_is_hidden_and_terminal_position_is_exact(self):
        a=report([[10,20,50],[20,40,10],[40]])
        s=summarize(a)
        self.assertEqual(s["all"]["samples"],7)
        self.assertEqual(s["nonfinal"]["samples"],4)
        self.assertEqual(s["final"]["samples"],3)
        self.assertEqual(s["all_long_gaps"],3)
        self.assertEqual(s["nonfinal_long_gaps"],1)
        self.assertEqual(s["final_long_gaps"],2)
        self.assertEqual(s["total_frame_swaps"],10)
        self.assertEqual(s["all"]["p95_ms"],50)

    def test_incomplete_and_invalid_values_fail(self):
        for values in [[],[0],[float("nan")],[float("inf")],[-1],[True],["20"]]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                summarize(report([values]))
        a=report([[20,50]])
        a["trials"][0]["frame_swaps"]=5
        with self.assertRaises(ValueError):
            summarize(a)
        a=report([[20]])
        a["frame_samples_complete"]=False
        with self.assertRaises(ValueError):
            summarize(a)
        with self.assertRaises(ValueError):
            summarize(report([[20]]),0)

    def test_compares_only_matching_scenarios(self):
        a=report([[10,20],[20,50]])
        b=copy.deepcopy(a)
        b["trials"][0]["intervals_ms"]=[20,40]
        self.assertEqual(compare(a,b)["candidate"]["all"]["samples"],4)
        for key in ("appearance","qt","platform","backend_requested"):
            c=copy.deepcopy(b)
            c[key]="different"
            with self.subTest(key=key),self.assertRaises(ValueError):
                compare(a,c)
        b["trials"][0]["selection"]="different"
        with self.assertRaises(ValueError):
            compare(a,b)

    def test_nearest_rank_and_no_interior_frames(self):
        self.assertEqual(distribution([]),{"samples":0})
        self.assertEqual(distribution([10,20,30])["p50_ms"],20)
        s=summarize(report([[50],[10]]))
        self.assertEqual(s["nonfinal"],{"samples":0})
        self.assertEqual(s["all"]["samples"],2)


if __name__=="__main__":
    unittest.main()
