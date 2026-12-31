"""降順貪欲法の本番実装を人工データで検証。ネット接続不要。"""
import csv
import pathlib
import tempfile
import unittest
from unittest.mock import patch
from test_lottery import lottery, form_row, HEADERS

def classify(rows, **overrides):
    settings = dict(MULTIPLE_APPLICATION_REJECT_IDS=[], COAUTHOR_GALLERY_MOVE_IDS=[],
                    TEST_REGISTRATION_REJECT_IDS=[], LAST_PRESENTER_ID=0)
    settings.update(overrides)
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d)/"synthetic.csv"
        with p.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=HEADERS)
            w.writeheader()
            w.writerows(rows)
        records = lottery.read_forms_export(p)
        with patch.multiple(lottery, **settings):
            lottery.classify_submissions(records)
        return records

def check_greedy_invariants(records):
    """残った集合に重複がなく、除外理由が実際に残った上位IDを指す。"""
    active = [r for r in records if r["status"] == "ACTIVE"]
    for r in active:
        for t in active:
            if r["id"] != t["id"] and r["slot"] == t["slot"]:
                assert not (r["author_keys"] & t["author_keys"])
    for r in records:
        if r["status"] == "GALLERY_COAUTHOR":
            blockers = sorted(t["id"] for t in active
                if t["slot"] == r["slot"] and t["no"] > r["no"]
                and r["author_keys"] & t["author_keys"])
            # 後から復活した下位申込ではなく、既に残っていた上位申込が根拠。
            assert blockers
            assert r["reason"].endswith("="+",".join(blockers))
    return tuple(sorted(r["id"] for r in active))

def ids(*numbers):
    return tuple(f"{n:04d}" for n in numbers)

def chain():
    return [form_row(1, name="X", email="x@example.org"),
            form_row(2, name="X", email="x@example.org", coauthors="Y"),
            form_row(3, name="Y", email="y@example.org")]

class GreedyOverlapTests(unittest.TestCase):
    def check(self, rows, expected, **overrides):
        r = classify(rows, **overrides)
        self.assertEqual(check_greedy_invariants(r), expected)
        return r

    def test_direct_overlap(self):
        self.check(chain()[:2], ids(2))

    def test_chain(self):
        r = self.check(chain(), ids(1,3))
        self.assertEqual([x["status"] for x in r],
                         ["ACTIVE", "GALLERY_COAUTHOR", "ACTIVE"])
        self.assertEqual(r[0]["reason"], "新規")
        self.assertIn("0003", r[1]["reason"])
        self.assertFalse(r[0]["author_keys"] & r[2]["author_keys"])

    def test_branch_old_hub(self):
        rows = [form_row(1, name="X", coauthors="Y;Z"),
                form_row(2, name="X"), form_row(3, name="Y"), form_row(4, name="Z")]
        self.check(rows, ids(2,3,4))

    def test_branch_new_hub(self):
        rows = [form_row(1, name="X"), form_row(2, name="Y"), form_row(3, name="Z"),
                form_row(4, name="X", coauthors="Y;Z")]
        self.check(rows, ids(4))

    def test_long_chain(self):
        rows = [form_row(1, name="A", coauthors="B"),
                form_row(2, name="B", coauthors="C"),
                form_row(3, name="C", coauthors="D"),
                form_row(4, name="D", coauthors="E")]
        self.check(rows, ids(2,4))

    def test_update_breaks_bridge(self):
        rows = chain() + [form_row(4, name="X", email="x@example.org",
                                   action="申込修正", old="2")]
        r = self.check(rows, ids(3,4))
        self.assertEqual(r[1]["status"], "SUPERSEDED")

    def test_update_moves_bridge_to_B(self):
        rows = chain() + [form_row(4, name="X", email="x@example.org", coauthors="Y",
                                   slot="B", action="申込修正", old="2")]
        r = self.check(rows, ids(1,3,4))
        self.assertEqual(r[1]["status"], "SUPERSEDED")

    def test_update_new_number_changes_priority(self):
        rows = chain() + [form_row(4, name="X", email="x@example.org",
                                   action="申込修正", old="1")]
        self.check(rows, ids(3,4))

    def test_cancel_bridge(self):
        rows = chain() + [form_row(4, name="X", email="x@example.org",
                                   action="申込取消", old="2")]
        r = self.check(rows, ids(1,3))
        self.assertEqual([r[1]["status"], r[3]["status"]], ["CANCELLED","CANCEL_REQUEST"])

    def test_cancel_latest(self):
        rows = chain() + [form_row(4, name="Y", email="y@example.org",
                                   action="申込取消", old="3")]
        self.check(rows, ids(2))

    def test_late_cancel_bridge(self):
        rows = chain() + [form_row(4, name="X", email="x@example.org",
                                   action="申込取消", old="2", date="2027-02-01 12:00:00")]
        r = self.check(rows, ids(1,3))
        self.assertEqual(r[3]["status"], "REJECT_LATE")

    def test_cross_slot(self):
        rows = chain()
        rows[1] = form_row(2, slot="B", name="X", coauthors="Y")
        self.check(rows, ids(1,2,3))

    def test_reject_bridge(self):
        for key,status in [("MULTIPLE_APPLICATION_REJECT_IDS","REJECT_MULTIPLE"),
                           ("TEST_REGISTRATION_REJECT_IDS","REJECT_TEST")]:
            with self.subTest(key=key):
                r = self.check(chain(), ids(1,3), **{key:[2]})
                self.assertEqual(r[1]["status"], status)

    def test_manual_gallery_does_not_block_earlier(self):
        r = classify(chain(), COAUTHOR_GALLERY_MOVE_IDS=[3])
        self.assertEqual([x["status"] for x in r],
                         ["GALLERY_COAUTHOR","ACTIVE","GALLERY_MANUAL"])

    def test_no_gallery_permission_is_not_booth_eligibility(self):
        rows = chain()
        rows[0] = form_row(1, name="X", gallery="いいえ", email="x@example.org")
        r = self.check(rows, ids(1,3))
        self.assertFalse(r[0]["gallery_allowed"])

    def test_downstream_booth_poster_onsite(self):
        r = classify(chain())
        booth = lottery.assign_booths(r, "58123.45")
        poster = lottery.assign_posters(r, "58123.45")
        onsite = lottery.assign_onsite(r, "58123.45")
        self.assertEqual({x["id"] for x in booth["A"]}, {"0001","0003"})
        self.assertEqual({x["id"] for x in poster["A"]}, {"0001","0003"})
        self.assertEqual(len(onsite["selected"]), 2)
        self.assertFalse(r[1]["booth_hash"])

    def test_manual_bridge(self):
        r = self.check(chain(), ids(1,3), COAUTHOR_GALLERY_MOVE_IDS=[2])
        self.assertEqual(r[1]["status"], "GALLERY_MANUAL")

    def test_manual_already_superseded_fails(self):
        rows = chain() + [form_row(4, name="X", email="x@example.org",
                                   action="申込修正", old="2")]
        with self.assertRaisesRegex(ValueError, "手動リスト"):
            classify(rows, COAUTHOR_GALLERY_MOVE_IDS=[2])

    def test_cancelled_manual_fails(self):
        rows = chain() + [form_row(4, name="X", email="x@example.org",
                                   action="申込取消", old="2")]
        with self.assertRaisesRegex(ValueError, "手動リスト"):
            classify(rows, COAUTHOR_GALLERY_MOVE_IDS=[2])

    def test_reason_multiple_retained_conflicts(self):
        rows = [form_row(1, name="X", coauthors="Y;Z"),
                form_row(2, name="X"), form_row(3, name="Y"), form_row(4, name="Z")]
        r = self.check(rows, ids(2,3,4))
        self.assertTrue(r[0]["reason"].endswith("0002,0003,0004"))

    def test_legacy_and_new_audit_outputs(self):
        import json
        from test_lottery import write_test_xlsx
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            p = root/"synthetic.xlsx"
            write_test_xlsx(p, chain())
            report = lottery.run_draw(p, root/"out", mode="preview", manual_price="58123.45")
            internal = root/"out"/"internal_private"
            def read_csv(name):
                with (internal/name).open(encoding="utf-8-sig", newline="") as f:
                    return {(r["slot"],r["author_key"]):r for r in csv.DictReader(f)}
            old = read_csv("共著者別_最後の発表者ID_内部用.csv")
            new = read_csv("共著者別_ブース抽選対象ID_内部用.csv")
            self.assertEqual(old[("A","x")]["last_id"], "0002")
            self.assertEqual(new[("A","x")]["candidate_id"], "0001")
            self.assertEqual(new[("A","y")]["candidate_id"], "0003")
            self.assertEqual(report["coauthor_policy"], "descending_greedy_same_slot_v1")
            meta = json.loads((root/"out"/"web_public"/"抽選条件_公開用.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["coauthor_manual_gallery_preexcluded"])
            self.assertFalse((root/"out"/"web_public"/"共著者別_ブース抽選対象ID_内部用.csv").exists())

    def test_colab_embedded_program_matches_python(self):
        import json
        root = pathlib.Path(__file__).resolve().parents[1]
        nb = json.loads((root/"lingfes2027_lottery.ipynb").read_text(encoding="utf-8"))
        cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"]=="code"]
        embedded = [s for s in cells if s.startswith("%%writefile lingfes2027_lottery.py\n")]
        self.assertEqual(len(embedded), 1)
        self.assertEqual(embedded[0].split("\n",1)[1],
                         (root/"lingfes2027_lottery.py").read_text(encoding="utf-8"))

    def test_manual_designation_audit_and_notification(self):
        r = classify(chain(), COAUTHOR_GALLERY_MOVE_IDS=[3])
        lottery.assign_booths(r, "58123.45")
        lottery.assign_posters(r, "58123.45")
        onsite = lottery.assign_onsite(r, "58123.45")
        notices,_ = lottery.build_notification_rows(r, onsite, "PREVIEW")
        self.assertEqual({n["ApplicationID"]:n["NoticeCode"] for n in notices},
                         {"0001":"GALLERY_COAUTHOR","0002":"BOTH","0003":"GALLERY_MANUAL"})

if __name__ == "__main__":
    unittest.main()
