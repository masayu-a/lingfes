"""株価ネット接続なしで動く、Forms入力／三段抽選／公開安全性のテスト。"""
import csv
from contextlib import closing
import hashlib
import importlib.util
import json
import pathlib
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("lingfes2027_lottery", ROOT / "lingfes2027_lottery.py")
lottery = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lottery)

HEADERS = [
    "ID", "開始時刻", "完了時刻", "名前", "電子メール",
    "1. 主発表者の氏名", "2. 主発表者のメールアドレス",
    "3. 手続きの種類", "4. 以前の受付番号（申込修正の場合のみ）",
    "5. 発表するコアタイム", "6. 発表題目", "7. 発表概要（200字程度）",
    "8. 主発表者の所属", "9. 共同発表者の氏名（所属）；区切り",
    "10. 発表者全員から同意を得て、発表数の制限と参加申込が別であることを確認した",
    "11. 発表者全員がアンチハラスメントポリシーを確認した",
    "12. 発表者全員が国立国語研究所個人情報保護ポリシーを確認した",
    "13. １日目（3月27日）の国語研からの現地配信・参加を希望する",
    "14. ２日目（3月28日）の現地ポスター発表を希望する",
    "15. １日目のブース発表の抽選に漏れた場合に、フェス・ギャラリーへの資料掲載を希望する",
    "16. １日目のブース発表の抽選に漏れた場合、3月27日のオンライン参加を希望する",
    "17. 次回以降の言語学フェスの運営に参加したい。",
    "18. 発表資料をアップロードしてください (100MB)",
    "19. 以前の受付番号（申込取消の場合のみ）"
]
ONSITE_YES = "はい（国語研内の居室がない and 運営委員でない：【抽選により決定】）"
ONSITE_OUT = "はい（国語研内に居室がある or 運営委員である）"


def form_row(n, slot="A", name=None, coauthors="", action="新規申込", old="", onsite=ONSITE_YES,
             poster="はい", gallery="はい", date="2027-01-31 16:00:00", email=None):
    name = name or f"架空発表者{n}"
    email = email or f"person{n}@example.org"
    values = [n, "2027-01-31 15:00:00", date, "", "", name, email, action,
              old if "修正" in action else "", f"{slot} 試験用", f"発表題目{n}",
              "テスト概要", "架空大学", coauthors, "はい", "はい", "はい",
              onsite, poster, gallery, "はい", "いいえ", "test.pdf",
              old if "取消" in action else ""]
    return dict(zip(HEADERS, values))


def write_test_xlsx(path, rows):
    import openpyxl
    book=openpyxl.Workbook(); sheet=book.active
    sheet.append(HEADERS)
    for row in rows: sheet.append([row.get(x, "") for x in HEADERS])
    book.save(path)


class LotteryTests(unittest.TestCase):
    def test_id_format_and_hash(self):
        self.assertEqual(lottery.fmt_id(1), "0001")
        self.assertEqual(lottery.fmt_id("12"), "0012")
        self.assertEqual(lottery.fmt_id("123"), "0123")
        s, d = lottery.hash_item(["lingfes2027","A","58000.01","0001"])
        self.assertEqual(s, "lingfes2027|A|58000.01|0001")
        self.assertEqual(d, hashlib.sha256(s.encode()).hexdigest())
        with self.assertRaises(ValueError): lottery.fmt_id("A123")

    def test_nikkei_close_date_and_mode(self):
        with self.assertRaisesRegex(ValueError,"16:00"):
            lottery.obtain_nikkei_close("final", now=datetime(2027,2,1,15,59,tzinfo=lottery.JST))
        self.assertEqual(lottery.obtain_nikkei_close("auto",now=datetime(2027,1,20,tzinfo=lottery.JST),override="58,123.456"),
                         ("手入力（予行演習）","58123.46","PREVIEW"))
        with self.assertRaisesRegex(ValueError,"手入力終値"):
            lottery.obtain_nikkei_close("final", now=datetime(2027,2,2,tzinfo=lottery.JST),override="58000.01")

    def test_form_headers_and_xlsx_loading(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"forms.xlsx"
            write_test_xlsx(p,[form_row(1),form_row(2,slot="C")])
            rows=lottery.read_forms_export(p)
            self.assertEqual(len(rows),2)
            self.assertEqual(rows[0]["id"],"0001")
            self.assertEqual(rows[1]["slot"],"C")
            self.assertEqual(rows[0]["onsite"],"SEAT_REQUEST")

    def test_cancel_replaces_record_not_gallery(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            write_test_xlsx(p,[form_row(1,name="同じ人",email="x@example.org"),
                               form_row(2,name="同じ人",email="x@example.org",action="申込取消",old="1")])
            rows=lottery.read_forms_export(p)
            lottery.classify_submissions(rows)
            self.assertEqual([r["status"] for r in rows],["CANCELLED","CANCEL_REQUEST"])

    def test_update_changes_slot_and_keeps_latest(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            write_test_xlsx(p,[form_row(1,name="同じ人",email="x@example.org"),
                               form_row(2,slot="C",name="同じ人",email="x@example.org",action="申込修正（上書き）",old="1")])
            rows=lottery.read_forms_export(p)
            lottery.classify_submissions(rows)
            self.assertEqual([r["status"] for r in rows],["SUPERSEDED","ACTIVE"])
            self.assertEqual(rows[1]["slot"],"C")

    def test_update_wrong_identity_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            write_test_xlsx(p,[form_row(1),form_row(2,action="申込取消",old="1")])
            rows=lottery.read_forms_export(p)
            with self.assertRaisesRegex(ValueError,"一致しません"):
                lottery.classify_submissions(rows)

    def test_test_registration_does_not_overwrite_real_application(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            rows=[form_row(1,name="共通",email="a@example.org"),form_row(2,name="共通",email="t@example.org")]
            write_test_xlsx(p,rows)
            with patch.object(lottery,"TEST_REGISTRATION_REJECT_IDS",[2]):
                r=lottery.read_forms_export(p)
                lottery.classify_submissions(r)
            self.assertEqual([x["status"] for x in r],["ACTIVE","REJECT_TEST"])

    def test_manual_multiple_reject_web_public_not_test(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            write_test_xlsx(p,[form_row(1),form_row(2),form_row(3)])
            r=lottery.read_forms_export(p)
            with patch.multiple(lottery,MULTIPLE_APPLICATION_REJECT_IDS=[2],TEST_REGISTRATION_REJECT_IDS=[3]):
                lottery.classify_submissions(r)
            self.assertEqual(r[1]["status"],"REJECT_MULTIPLE")
            self.assertEqual(r[2]["status"],"REJECT_TEST")

    def test_coauthor_same_slot_gallery_other_slot_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            write_test_xlsx(p,[form_row(1,name="第一",coauthors="共著者（架空大）"),
                               form_row(2,slot="C",name="第三",coauthors="共著者（他大学）"),
                               form_row(3,slot="A",name="第二",coauthors="共著者（架空大）")])
            r=lottery.read_forms_export(p);lottery.classify_submissions(r)
            self.assertEqual([x["status"] for x in r],["GALLERY_COAUTHOR","ACTIVE","ACTIVE"])

    def test_late_cancel_cannot_cancel_before_deadline(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            write_test_xlsx(p,[form_row(1,name="人",email="x@example.org"),
                               form_row(2,name="人",email="x@example.org",action="申込取消",old="1",date="2027-02-01 12:01:00")])
            r=lottery.read_forms_export(p);lottery.classify_submissions(r)
            self.assertEqual([x["status"] for x in r],["ACTIVE","REJECT_LATE"])

    def test_three_draw_capacities_and_poster_priority(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            rows=[form_row(i,slot="A" if i<=48 else ("B" if i<=91 else "C"),
                           onsite=ONSITE_OUT if i in (40,41) else ONSITE_YES)
                  for i in range(1,135)]
            write_test_xlsx(p,rows)
            r=lottery.read_forms_export(p);lottery.classify_submissions(r)
            booth=lottery.assign_booths(r,"58000.01")
            poster=lottery.assign_posters(r,"58000.01")
            onsite=lottery.assign_onsite(r,"58000.01")
            self.assertEqual([sum(x["booth_result"]=="ブース採択" for x in booth[s]) for s in lottery.SLOTS], [36,36,36])
            self.assertEqual([sum(x["poster_result"]=="現地ポスター採択" for x in poster[s]) for s in lottery.SLOTS], [8,8,8])
            self.assertEqual(len(onsite["selected"]),28)
            self.assertEqual(lottery.ONSITE_CAPACITY,28)
            self.assertLessEqual(sum(x["priority_poster"] for x in onsite["selected"]),24)
            self.assertTrue(all(x["priority_poster"] for x in onsite["ranked"][:24]))
            self.assertEqual(len(onsite["outside"]),sum(x["status"]=="BOOTH_SELECTED" and x["onsite"]=="OUTSIDE_CAPACITY" for x in r))
            self.assertEqual(len([x for x in r if x["status"]=="GALLERY_OVERFLOW"]),134-108)
            self.assertTrue(all(x["status"]=="BOOTH_SELECTED" for x in r if x["onsite_result"].startswith("現地配信・参加採択")))
            self.assertFalse(any(x["status"]=="GALLERY_OVERFLOW" and x["onsite_result"].startswith("現地配信・参加採択") for x in r))
            self.assertFalse(any(x["status"]=="GALLERY_OVERFLOW" and x["poster_result"]=="現地ポスター採択" for x in r))

    def test_cross_slot_same_person_only_one_onsite_seat(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            rows=[form_row(1,slot="A",name="共通者",email="same@example.org"),
                  form_row(2,slot="C",name="共通者",email="same@example.org")]
            write_test_xlsx(p,rows)
            r=lottery.read_forms_export(p); lottery.classify_submissions(r)
            lottery.assign_booths(r,"58000.01"); lottery.assign_posters(r,"58000.01")
            onsite=lottery.assign_onsite(r,"58000.01")
            self.assertEqual(len(onsite["people"]),1)
            self.assertEqual(onsite["people"][0]["person_id"],"0001")

    def test_person_onsite_outside_no_seat_consumed(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            rows=[form_row(1,onsite=ONSITE_OUT),form_row(2,onsite=ONSITE_YES)]
            write_test_xlsx(p,rows)
            r=lottery.read_forms_export(p); lottery.classify_submissions(r)
            lottery.assign_booths(r,"58000.01"); lottery.assign_posters(r,"58000.01")
            onsite=lottery.assign_onsite(r,"58000.01")
            self.assertEqual(len(onsite["outside"]),1)
            self.assertEqual(len(onsite["selected"]),1)

    def test_end_to_end_private_public_separation(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d)
            p=root/"forms.xlsx"
            rows=[form_row(i,slot="A" if i<=41 else "B") for i in range(1,55)]
            write_test_xlsx(p,rows)
            with patch.multiple(lottery,MULTIPLE_APPLICATION_REJECT_IDS=[2],TEST_REGISTRATION_REJECT_IDS=[3]):
                report=lottery.run_draw(p,root/"result",mode="preview",manual_price="58,123.45")
            self.assertEqual(report["phase"],"PREVIEW")
            self.assertTrue((root/"result/internal_private/全受付履歴_内部用.csv").exists())
            self.assertTrue((root/"result/web_public/現地配信抽選順位_匿名.csv").exists())
            page=(root/"result/web_public/index.html").read_text(encoding="utf-8")
            self.assertNotIn("person1@example.org",page)
            self.assertNotIn("架空発表者1",page)
            self.assertIn("0002",page)
            self.assertNotIn("0003",page)
            self.assertIn("公開禁止",page)
            self.assertIn("28席",page)
            self.assertNotIn("<script",page.lower())
            self.assertEqual(json.loads((root/"result/web_public/抽選条件_公開用.json").read_text(encoding="utf-8"))["draw_date"],"2027-02-01")
            for item in (root/"result/web_public").iterdir():
                if item.suffix in (".csv",".html"):
                    self.assertNotIn("person1@example.org",item.read_text(encoding="utf-8-sig"))

    def test_no_onsite_eligibility_for_gallery(self):
        """ブース落選・共著重複のギャラリー対象者は所内配信席を取得できない。"""
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            rows=[form_row(i,slot="A",onsite=ONSITE_YES,poster="いいえ") for i in range(1,45)]
            write_test_xlsx(p,rows)
            r=lottery.read_forms_export(p);lottery.classify_submissions(r)
            lottery.assign_booths(r,"58000.01")
            lottery.assign_posters(r,"58000.01")
            onsite=lottery.assign_onsite(r,"58000.01")
            self.assertEqual(len(onsite["ranked"]),36)
            self.assertEqual(len(onsite["selected"]),28)
            self.assertEqual(len([x for x in r if x["status"]=="GALLERY_OVERFLOW"]),8)
            self.assertTrue(all(x["status"]=="BOOTH_SELECTED" for x in r if x["onsite_result"].startswith("現地配信・参加採択")))

    def test_priority_24_and_remaining_four(self):
        """24人のポスター採択者に優先席を付与した後、残席4を抽選する。"""
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"r.xlsx"
            rows=[form_row(i,slot="A" if i<=30 else ("B" if i<=60 else "C")) for i in range(1,91)]
            write_test_xlsx(p,rows)
            r=lottery.read_forms_export(p);lottery.classify_submissions(r)
            lottery.assign_booths(r,"58000.01")
            lottery.assign_posters(r,"58000.01")
            onsite=lottery.assign_onsite(r,"58000.01")
            self.assertEqual(len(onsite["selected"]),28)
            self.assertEqual(sum(x["priority_poster"] for x in onsite["selected"]),24)
            self.assertEqual(sum(not x["priority_poster"] for x in onsite["selected"]),4)

    def test_powerautomate_notice_codes_and_safe_queue_defaults(self):
        """Forms元Excel1個から4参加区分＋ギャラリー通知と承認待ち台帳を作る。"""
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            p = root / "MicrosoftForms.xlsx"
            forms = [form_row(i,
                              slot="A" if i<=40 else ("B" if i<=70 else "C"),
                              onsite="いいえ" if i<=40 else ONSITE_YES,
                              poster="はい") for i in range(1,98)]
            forms[95] = form_row(96,slot="C",coauthors="架空共著者（架空大学）")
            forms[96] = form_row(97,slot="C",coauthors="架空共著者（架空研究所）")
            write_test_xlsx(p, forms)
            # 095は手動ギャラリー移動により通知文面の分岐が必要。
            with patch.object(lottery,"COAUTHOR_GALLERY_MOVE_IDS",[95]):
                report=lottery.run_draw(p,root/"out",mode="preview",manual_price="58123.45")
            self.assertEqual(report["phase"],"PREVIEW")
            folder=root/"out"/"internal_private"/"powerautomate"
            selection=folder/"01_採択通知_管理台帳.xlsx"
            badge=folder/"02_参加証配信_管理台帳.xlsx"
            self.assertTrue(selection.is_file())
            self.assertTrue(badge.is_file())
            with closing(load_workbook(selection,read_only=False,data_only=True)) as wb:
                ws=wb["採択通知"]
                self.assertIn("SelectionQueue",ws.tables)
                names=[c.value for c in ws[1]]
                data=[dict(zip(names,rr)) for rr in ws.iter_rows(min_row=2,values_only=True)]
                notices={r["NoticeCode"] for r in data}
                for code in ("ONLINE","DAY1","DAY2","BOTH","GALLERY_OVERFLOW","GALLERY_COAUTHOR","GALLERY_MANUAL"):
                    self.assertIn(code,notices)
                self.assertEqual(report["notification_queues"]["selection_rows"],len(data))
                self.assertTrue(all(r["DrawPhase"]=="PREVIEW" and r["IsDummy"]=="YES" and
                                    r["SendStatus"]=="HOLD" and r["AdminApproved"]=="NO" and
                                    r["PDFVerified"]=="NO" for r in data))
                self.assertTrue(all(len(str(r["ApplicationID"]))==4 for r in data))
            with closing(load_workbook(badge,read_only=False,data_only=True)) as wb:
                ws=wb["参加証配信"]
                self.assertIn("BadgeQueue",ws.tables)
                names=[c.value for c in ws[1]]
                data=[dict(zip(names,rr)) for rr in ws.iter_rows(min_row=2,values_only=True)]
                self.assertTrue(all(r["BadgeType"] in ("DAY1","DAY2","BOTH") for r in data))
                self.assertEqual(len(data),len({r["PersonKey"] for r in data}))
                self.assertTrue(all(r["SendStatus"]=="HOLD" and r["AdminApproved"]=="NO" and not r["PDFPath"] for r in data))
                self.assertEqual(report["notification_queues"]["badge_rows"],len(data))
            for output in (root/"out"/"web_public").iterdir():
                self.assertNotIn("person1@example.org",output.read_text(encoding="utf-8-sig"))

    def test_A_B_C_same_presenter_one_badge_and_onsite_seat(self):
        """Three independent presentations, but only one person-level badge."""
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"forms.xlsx"
            write_test_xlsx(p,[form_row(i,slot=slot,name="同一主発表者",
                                       email="same@example.org",onsite=ONSITE_YES)
                               for i,slot in ((1,"A"),(2,"B"),(3,"C"))])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            lottery.validate_presenter_consistency(r)
            lottery.assign_booths(r,"58123.45")
            lottery.assign_posters(r,"58123.45")
            onsite=lottery.assign_onsite(r,"58123.45")
            notices,badges=lottery.build_notification_rows(r,onsite,"PREVIEW")
            self.assertEqual(len(notices),3)
            self.assertEqual(len(onsite["people"]),1)
            self.assertEqual(len(badges),1)
            self.assertEqual(badges[0]["PersonKey"],"P0001")
            self.assertEqual(badges[0]["RepresentativeID"],"0001")
            self.assertEqual(badges[0]["Poster28Slot"],"A,B,C")
            self.assertEqual(badges[0]["BadgeType"],"BOTH")

    def test_same_person_cross_slot_onsite_yes_no_is_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"forms.xlsx"
            write_test_xlsx(p,[form_row(1,slot="A",name="同一主発表者",
                                       email="same@example.org",onsite=ONSITE_YES),
                               form_row(2,slot="B",name="同一主発表者",
                                       email="same@example.org",onsite="いいえ")])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            with self.assertRaisesRegex(ValueError,"3月27日所内配信希望に矛盾"):
                lottery.validate_presenter_consistency(r)
            lottery.assign_booths(r,"58123.45")
            lottery.assign_posters(r,"58123.45")
            with self.assertRaisesRegex(ValueError,"3月27日所内配信希望に矛盾"):
                lottery.assign_onsite(r,"58123.45")

    def test_same_person_outside_and_seat_request_is_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"forms.xlsx"
            write_test_xlsx(p,[form_row(1,slot="A",name="同一主発表者",
                                       email="same@example.org",onsite=ONSITE_OUT),
                               form_row(2,slot="C",name="同一主発表者",
                                       email="same@example.org",onsite=ONSITE_YES)])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            with self.assertRaisesRegex(ValueError,"3月27日所内配信希望に矛盾"):
                lottery.validate_presenter_consistency(r)

    def test_same_email_different_presenter_names_is_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"forms.xlsx"
            write_test_xlsx(p,[form_row(1,slot="A",name="山田太郎",
                                       email="shared@example.org"),
                               form_row(2,slot="B",name="山田花子",
                                       email="shared@example.org")])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            with self.assertRaisesRegex(ValueError,"主発表者名が一致しません"):
                lottery.validate_presenter_consistency(r)

    def test_poster_wishes_remain_independent_for_each_slot(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"forms.xlsx"
            write_test_xlsx(p,[form_row(1,slot="A",name="同一主発表者",
                                       email="same@example.org",onsite=ONSITE_YES,
                                       poster="はい"),
                               form_row(2,slot="B",name="同一主発表者",
                                       email="same@example.org",onsite=ONSITE_YES,
                                       poster="いいえ")])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            lottery.validate_presenter_consistency(r)
            lottery.assign_booths(r,"58123.45")
            lottery.assign_posters(r,"58123.45")
            onsite=lottery.assign_onsite(r,"58123.45")
            notices,badges=lottery.build_notification_rows(r,onsite,"PREVIEW")
            self.assertEqual(len(notices),2)
            self.assertEqual(len(badges),1)
            self.assertEqual(badges[0]["Poster28Slot"],"A")
            self.assertEqual(badges[0]["BadgeType"],"BOTH")

    def test_cancelled_history_does_not_trigger_person_consistency(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"forms.xlsx"
            write_test_xlsx(p,[form_row(1,slot="A",name="同一主発表者",
                                       email="same@example.org",onsite=ONSITE_YES),
                               form_row(2,slot="B",name="同一主発表者",
                                       email="same@example.org",onsite="いいえ",
                                       action="申込修正（上書き）",old="1")])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            self.assertEqual([x["status"] for x in r],["SUPERSEDED","ACTIVE"])
            lottery.validate_presenter_consistency(r)

    def test_person_multiple_slots_uses_one_badge_type(self):
        """同じ主発表者の複数採択は1枚の参加証にまとめる。"""
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"Forms.xlsx"
            write_test_xlsx(p,[form_row(1,slot="A",name="共同主発表者",email="same@example.org",onsite=ONSITE_YES),
                               form_row(2,slot="C",name="共同主発表者",email="same@example.org",onsite=ONSITE_YES)])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            lottery.assign_booths(r,"58123.45")
            lottery.assign_posters(r,"58123.45")
            o=lottery.assign_onsite(r,"58123.45")
            sel,badges=lottery.build_notification_rows(r,o,"PREVIEW")
            self.assertEqual(len(sel),2)
            self.assertEqual(len(badges),1)
            self.assertEqual(badges[0]["RepresentativeID"],"0001")
            self.assertEqual({s["BadgeType"] for s in sel},{badges[0]["BadgeType"]})

    def test_corrected_history_does_not_notify_superseded_or_cancelled(self):
        """Forms修正・取消履歴は残すが採択通知の対象から外す。"""
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"Forms.xlsx"
            write_test_xlsx(p,[form_row(1,name="変更前",email="a@example.org"),
                               form_row(2,name="変更前",email="a@example.org",old="1",action="申込修正",slot="B"),
                               form_row(3,name="別の人",email="b@example.org"),
                               form_row(4,name="別の人",email="b@example.org",old="3",action="申込取消")])
            r=lottery.read_forms_export(p)
            lottery.classify_submissions(r)
            lottery.assign_booths(r,"58123.45")
            lottery.assign_posters(r,"58123.45")
            onsite=lottery.assign_onsite(r,"58123.45")
            selection,badges=lottery.build_notification_rows(r,onsite,"FINAL")
            self.assertEqual([s["ApplicationID"] for s in selection],["0002"])
            self.assertEqual(selection[0]["DrawPhase"],"FINAL")
            self.assertEqual(selection[0]["IsDummy"],"NO")
            self.assertEqual(selection[0]["SendStatus"],"HOLD")

    def test_all_excluded_writes_held_placeholder_without_address(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);p=root/"Forms.xlsx"
            write_test_xlsx(p,[form_row(1),form_row(2)])
            with patch.object(lottery,"TEST_REGISTRATION_REJECT_IDS",[1,2]):
                report=lottery.run_draw(p,root/"out",mode="preview",manual_price="58123.45")
            self.assertEqual(report["notification_queues"],{"selection_rows":0,"badge_rows":0})
            for filename in ("01_採択通知_管理台帳.xlsx","02_参加証配信_管理台帳.xlsx"):
                with closing(load_workbook(root/"out"/"internal_private"/"powerautomate"/filename,read_only=False)) as book:
                    ws=book.worksheets[1]
                    headings=[c.value for c in ws[1]]
                    row=dict(zip(headings,[c.value for c in ws[2]]))
                    self.assertEqual(row["SendStatus"],"HOLD")
                    self.assertTrue(not row.get("Email"))

if __name__ == "__main__": unittest.main()
