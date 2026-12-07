# community-phone-finder｜社區管委會電話查找 Skill

一個給 Claude Code（或其他支援 Agent Skills 的工具）用的 skill：
把一份台灣社區／大樓清單，補上**管理委員會電話**，每筆附來源、號碼反查結果和信心等級。

核心原則：**寧可查無，也不要給錯號。** 實測最常見的錯號是建商接待中心的銷售專線、名稱相近的別的社區，以及店家電話；這個流程會逐支反查號碼「掛在誰名下」把它們擋下來。

## 它會做什麼

1. **先了解你的環境**：自動檢查有沒有 Python、Playwright、其他 AI 工具，再問你範圍、清單格式、可用額度、交付格式，存成設定檔，下次不用再問。
2. **比對公開來源**：政府管委會名冊、黃頁類目錄，用「名稱相似」和「地址門牌完全相同」兩種方式比對（很多社區用別名登記）。
3. **Google 地圖**：只收住宅類地點（公寓、大廈、社區、管理），店家、建商、房仲一律不收。
4. **初步分級**：A／B／C。
5. **號碼反查**：把號碼本身丟回地圖和網路搜尋，看它真正屬於誰。
6. **交叉驗證**：新號碼或有疑問的號碼，用另一個獨立管道再確認（有第二個 AI 就分工，沒有就換來源）。
7. **交付**：Excel、CSV、Google 試算表或直接列表，依你的選擇。

## 等級

| 等級 | 意思 |
|---|---|
| A 已驗證 | 兩個以上獨立來源一致，反查也指向本社區 |
| B 可用 | 單一來源，名稱與地址相符，反查無衝突 |
| C 存疑 | 證據矛盾或不足（例如建案銷售專線），不放進正式電話欄 |
| 剔除 | 確認是別人的號碼（保留紀錄，避免再抓回來） |
| 查無 | 找不到 |

## 安裝

```bash
git clone https://github.com/Frank05210000/community-phone-finder ~/.claude/skills/community-phone-finder
```

之後在 Claude Code 裡說「幫我找這份清單的管委會電話」即可。

## 檔案

```
SKILL.md                 主流程、等級、紅線、省額度經驗
references/setup.md      第一次使用的環境偵測與提問、設定檔範本
references/sources.md    台灣可用的公開來源與注意事項
references/grading.md    完整分級規則、人工判定表格式
references/briefs.md     派給其他 AI 做號碼反查的工作說明範本
scripts/twaddr.py        台灣地址、社區名稱、電話號碼的正規化與比對
scripts/match.py         清單 × 來源比對，列出電話候選
scripts/maps_lookup.py   Google 地圖查詢（用名稱找地點／用號碼反查）
scripts/grade.py         合併所有證據，產生最終等級（可反覆執行）
```

程式只需要 Python 3 標準函式庫；地圖查詢另需 `pip install playwright && playwright install chromium`。沒有 Python 也能照 SKILL.md 的步驟手動進行。

## 注意

- 請遵守各網站的使用規範，查詢之間保留間隔，不要大量平行抓取。
- 驗證的是「公開網頁上這支號碼掛在誰名下」，不是電信登記戶名；號碼請以實際撥打為準。
- Google 地圖頁面結構可能改變；若查詢結果突然全空，請更新 `scripts/maps_lookup.py` 開頭的 CSS 選擇器。

## 授權

MIT
