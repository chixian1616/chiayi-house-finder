# 沈爸爸的嘉義找房網站

專為長輩設計、手機版優先的嘉義租屋資訊站，免編譯框架，可直接部署於 **GitHub Pages**，並透過 **GitHub Actions** 每 30 分鐘自動更新最新房源資料。

## 專案特色

- **長輩友善介面**：淺色溫暖護眼配色、內文 19px 以上、月租金額 32px 加粗醒目顯示、大按鈕好點擊。
- **一鍵快速分類**：頂部四大按鈕（`全部房子`、`🔥 今日新房`、`☀️ 有陽台/落地窗`、`🚉 近嘉義後站`），無複雜下拉選單。
- **智慧優先排序**：
  - 今日新房置頂標記紅標籤。
  - 同時符合「落地窗」與「陽台」評分最高，單獨符合次之。
  - 嘉義西區與嘉義火車站後站生活圈（中興路、友愛路、友忠路、北興街、博愛路、友孝路、雙竹街、自由路等）優先加權。
- **多來源自動容錯**：抓取 591 租屋網、好房網、樂屋網；若單一網站無法存取或啟用防爬蟲驗證，自動記錄 log 並略過，不影響整體更新。
- **自動去重與資料保留**：自動過濾重複刊登物件，保留近 7 天內有效房源於 `data.json`。

## 檔案結構

```text
.
├── index.html                   # 網站主頁（免編譯純靜態網頁）
├── style.css                    # 長輩友善、手機優先樣式表
├── app.js                       # 前端讀取 data.json、問候語與分類篩選邏輯
├── scraper.py                   # 嘉義獨立套房自動爬蟲與評分排序腳本
├── data.json                    # 房源資料（由爬蟲自動產生與更新）
├── requirements.txt             # Python 套件清單
├── .github/workflows/crawl.yml  # GitHub Actions 每 30 分鐘自動排程
└── README.md                    # 說明文件
```

## 本機執行方式

1. 安裝 Python 套件：
   ```bash
   pip install -r requirements.txt
   ```
2. 執行爬蟲更新房源：
   ```bash
   python scraper.py
   ```
3. 啟動本機靜態伺服器預覽網頁：
   ```bash
   python -m http.server 8000
   ```
   接著用瀏覽器開啟 `http://localhost:8000` 即可瀏覽。

## 如何在 GitHub 開啟 GitHub Pages 與自動排程

1. **建立 GitHub 儲存庫並推送程式碼**
   - 在 GitHub 建立一個新的 Repository（建議設為 `Public`，免費版即可使用 GitHub Pages）。
   - 將本專案所有檔案推送至 `main` 分支。

2. **開啟 GitHub Pages**
   - 進入儲存庫頁面，點選上方分頁 **Settings**（設定）。
   - 在左側選單點選 **Pages**。
   - 在 **Build and deployment** → **Source** 選擇 `Deploy from a branch`。
   - 在 **Branch** 選擇 `main`，資料夾選擇 `/ (root)`，點擊 **Save**。
   - 等待約 1～2 分鐘，頁面頂端會顯示網站網址（例如 `https://<你的帳號>.github.io/<儲存庫名稱>/`），即可直接用手機傳給沈爸爸加入主畫面使用！

3. **確認 GitHub Actions 自動更新權限**
   - 進入 **Settings** → **Actions** → **General**。
   - 在 **Workflow permissions** 確認已允許寫入（工作流程檔案內也已宣告 `permissions: contents: write`）。
   - 可至上方 **Actions** 分頁，點選「**自動更新嘉義房源資料**」→ **Run workflow** 手動測試執行一次；之後系統便會每 30 分鐘自動抓最新房源並更新網頁。
