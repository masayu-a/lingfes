# 言語学フェス2027｜抽選結果からPower Automateへの引継ぎ

## 大前提

**元データはMicrosoft Formsの「回答をExcelで開く」から出力した発表申込Excel（.xlsx）1個です。**
元のExcelに新規申込・申込修正・申込取消が混在していて構いません。手作りの抽選結果Excelは不要です。

## 1. GitHubの公開抽選プログラムを実行

GitHubから抽選プログラムをダウンロードし、**個人用PC**かColabで元のForms Excelを指定します。

```sh
python -m pip install -r lottery/requirements.txt
python lottery/lingfes2027_lottery.py \
  --input "Microsoft Formsから出力した発表申込.xlsx" \
  --output "lingfes2027_lottery_results" \
  --mode preview --preview-close 58123.45
```

`58123.45` は架空の検証用終値です。予行演習結果は実際の採択結果ではありません。本番では締切後、2027年2月1日16:00 JST以降に正式な株価取得・照合を経て実行してください。`MODE=auto` は条件を満たさない限り PREVIEW になります。株価検算は元コードのルールどおりです。

### 抽選の3段階

1. **3/27 オンラインブース**：A/B/C各36件。採択後でなければ、後段の抽選に進みません。
2. **3/28 現地ポスター**：オンラインブース採択者の希望者からA/B/C各8件（合計最大24件）。
3. **3/27 国語研所内配信**：希望する主発表者から一般枠最大28席。ポスター採択者の希望者を優先し、残席を抽選。国語研に居室がある方・実行委員は定員外で、1人1席。

## 2. 新しく自動生成されるExcel（手作業不要）

`lingfes2027_lottery_results/internal_private/powerautomate/` に以下が生成されます。

| ファイル | Excelテーブル | 1行の意味 | 通知分岐欄 |
|---|---|---|---|
| `01_採択通知_管理台帳.xlsx` | `SelectionQueue` | 有効な発表申込1件 | `NoticeCode` |
| `02_参加証配信_管理台帳.xlsx` | `BadgeQueue` | 現地参加のある主発表者1人 | `BadgeType` |

採択通知の `NoticeCode` は `ONLINE`、`DAY1`、`DAY2`、`BOTH`、`GALLERY_OVERFLOW`、`GALLERY_COAUTHOR`、`GALLERY_MANUAL` のいずれかです。

- `ONLINE`：ブース採択。3/27は国語研外から配信。3/28現地ポスターなし
- `DAY1`：ブース採択。3/27国語研所内配信。3/28現地ポスターなし
- `DAY2`：ブース採択。3/27は国語研外から配信、3/28現地ポスターあり
- `BOTH`：ブース採択。3/27国語研所内配信、3/28現地ポスターあり
- `GALLERY_OVERFLOW`：ブース定員超過
- `GALLERY_COAUTHOR`：同一コアタイムの共著者重複
- `GALLERY_MANUAL`：事務局指定のギャラリー移動

`PosterResult`、`OnsiteResult` の原文も残します。**希望の「はい」を採択とみなしていません**。発表申込の修正前、取消、試験登録、Reject、締切後の回答は通知台帳に含みません。未選定・非採択者のギャラリー資料掲載には別途 `GalleryAllowed=YES` 等の確認が必要です。

`BadgeQueue` は `DAY1`、`DAY2`、`BOTH` のみ。`ONLINE` に所内現地参加証はありません。一般参加のみの3/28来場者は**一般参加フォームから別途処理**します。採択通知は申込単位、参加証は主発表者単位です。同じ主発表者の複数採択は参加証を1件にまとめます。

## 3. Power Automateに渡す前の確認

Excelは生成直後、次の設定になっています。

| 列 | 初期値 | 理由 |
|---|---|---|
| `SendStatus` | `HOLD` | Excelをアップロードしただけでは送信されない |
| `AdminApproved` | `NO` | 事務局承認前の実送信を防止 |
| `PDFVerified`（採択通知台帳） | `NO` | 提出PDFの実在・締切内受領はForms回答だけでは判定できない |
| `IsDummy` | PREVIEWなら `YES` | PREVIEWの行は実際の申込者が含まれていてもテスト扱いに固定 |
| `DrawPhase` | `PREVIEW` または `FINAL` | 本番と予行演習を区別する |
| `PDFPath`（参加証台帳） | 空欄 | 参加証PDFの生成・保存後に設定する |

PDF提出チェックと申込の本人照合を終えるまで、本番用に `UNSENT` や `AdminApproved=YES` に変更しないでください。**送信テストは宛先を運営者のテストメールに固定**し、対象の1行だけ `SendStatus=UNSENT` に変更します。テスト後の状態は `TESTED` 等に変更して本番の送信管理と区別します。

**注意：抽選プログラムの再実行は通知Excelを新規生成し直すため、既存の `SendStatus` を引き継ぎません。** 本番送信台帳は別名・別フォルダーへ固定し、送信履歴を保管してください。

## 4. Power Automateのフロー設計

### フロー1：発表採択通知

- 手動トリガー → Excel Online (Business)「表内に存在する行を一覧表示する」（`SelectionQueue`）。
- Apply to each 内で送信条件を評価。**本番**は `DrawPhase=FINAL`、`SendStatus=UNSENT`、`AdminApproved=YES`、`PDFVerified=YES` などで制限。
- 「スイッチ」を `NoticeCode` に対して使う。上の7種類のメール本文から選択。
- **Office 365 Outlook「メールの送信 (V2)」** を使う。テストは宛先固定。
- 成功した場合だけ `ApplicationID` をキーとして `SendStatus=SENT` と `SentAt` を更新。

### フロー2：現地参加証PDF配信

- 手動トリガー → `BadgeQueue`。
- `DrawPhase=FINAL`、`SendStatus=UNSENT`、`AdminApproved=YES`、`PDFPath` あり、`BadgeType` が `DAY1/DAY2/BOTH` のいずれかを確認。
- 参加証PDFの保存ファイルから内容を取得して Outlook V2 で添付送信。
- 成功時のみ `PersonKey` をキーに `SendStatus=SENT`、`SentAt` を更新。
- Excel行の並列更新はオフ。ページネーションを有効化して全行取得。

※ Power Automateフローの実環境への反映・送信はこのZIPでは行われません。

## 5. ダミー6件の扱い

2026年11月30日〜12月1日に提示された例では、回答ID1の氏名が漢字表記、回答ID2の取消がカタカナ表記であり、**同一名と自動照合できません**。さらに取消後の回答ID1を修正しようとする回答ID3があります。公式プログラムはこのような矛盾を検出して停止する仕様です（勝手に同一人物とみなしません）。

テスト回答の番号は `TEST_REGISTRATION_REJECT_IDS` に設定して除外してください。ただし、全件を除外すれば通知対象は0件となります。メール分岐テストには、別途矛盾のない架空の申込を入力する必要があります。氏名や旧受付番号を無断で補正しないでください。

**この手順書とGitHubに含めるのはプログラム・テスト・案内だけです。実際のForms Excel、通知台帳、氏名・メールを含む抽選出力は含めません。**
