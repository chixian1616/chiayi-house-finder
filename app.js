/**
 * 沈爸爸的嘉義找房網站 — 前端互動邏輯 (app.js)
 * 無需編譯框架，純原生 JavaScript，專為長輩清晰閱讀與流暢操作設計。
 */

(function () {
  "use strict";

  const PAGE_SIZE = 16;
  const FALLBACK_IMG =
    "data:image/svg+xml;charset=UTF-8," +
    encodeURIComponent(
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400">
        <rect width="640" height="400" fill="#EFE9DD"/>
        <path d="M220 215L320 135L420 215" stroke="#C95A2B" stroke-width="14" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
        <rect x="255" y="205" width="130" height="95" rx="8" fill="#FFFDF9" stroke="#1B6B49" stroke-width="10"/>
        <rect x="303" y="245" width="34" height="55" rx="4" fill="#1B6B49"/>
        <text x="320" y="348" text-anchor="middle" font-family="sans-serif" font-size="24" font-weight="700" fill="#5F584E">點擊下方按鈕查看房屋照片</text>
      </svg>`
    );

  let allListings = [];
  let currentFilter = "all";
  let visibleCount = PAGE_SIZE;

  const els = {
    greetingText: document.getElementById("greetingText"),
    lastUpdatedText: document.getElementById("lastUpdatedText"),
    filterButtons: document.querySelectorAll(".filter-btn"),
    filterSummary: document.getElementById("filterSummary"),
    countAll: document.getElementById("countAll"),
    countNew: document.getElementById("countNew"),
    countSunny: document.getElementById("countSunny"),
    countRear: document.getElementById("countRear"),
    loadingBox: document.getElementById("loadingBox"),
    errorBox: document.getElementById("errorBox"),
    errorMessage: document.getElementById("errorMessage"),
    emptyBox: document.getElementById("emptyBox"),
    listingGrid: document.getElementById("listingGrid"),
    loadMoreWrap: document.getElementById("loadMoreWrap"),
    loadMoreBtn: document.getElementById("loadMoreBtn"),
    retryBtn: document.getElementById("retryBtn"),
    resetFilterBtn: document.getElementById("resetFilterBtn"),
    sourcesNote: document.getElementById("sourcesNote"),
    backToTop: document.getElementById("backToTop"),
  };

  /** 依據目前台灣時間回傳貼心問候語 */
  function getTimeGreeting() {
    const now = new Date();
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Taipei",
      hour: "numeric",
      hourCycle: "h23",
    }).formatToParts(now);
    const hourPart = parts.find((p) => p.type === "hour");
    const twHour = hourPart ? parseInt(hourPart.value, 10) : now.getHours();
    if (twHour >= 5 && twHour < 11) return "早安沈爸爸";
    if (twHour >= 11 && twHour < 14) return "午安沈爸爸";
    if (twHour >= 14 && twHour < 18) return "下午好沈爸爸";
    return "晚安沈爸爸";
  }

  function updateGreeting(totalCount) {
    const greet = getTimeGreeting();
    els.greetingText.innerHTML = `${greet}，<span class="nowrap">最新幫您找到 <span class="greeting-count">${totalCount}</span> 間房子</span>`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatMoney(num) {
    const n = Number(num) || 0;
    return n.toLocaleString("zh-TW");
  }

  function matchesFilter(item, filterKey) {
    switch (filterKey) {
      case "new":
        return Boolean(item.is_new);
      case "sunny":
        return Boolean(item.has_balcony || item.has_floor_window);
      case "rear":
        return Boolean(item.is_rear_station);
      case "all":
      default:
        return true;
    }
  }

  function updateFilterCounts() {
    els.countAll.textContent = allListings.length;
    els.countNew.textContent = allListings.filter((x) => matchesFilter(x, "new")).length;
    els.countSunny.textContent = allListings.filter((x) => matchesFilter(x, "sunny")).length;
    els.countRear.textContent = allListings.filter((x) => matchesFilter(x, "rear")).length;
  }

  function updateFilterSummary(filteredCount) {
    const labels = {
      all: "目前顯示「全部房子」，已把今日新房、有落地窗/陽台、近嘉義後站優先排在最前面",
      new: `目前顯示「今日新房」，共有 ${filteredCount} 間今天剛更新的房子`,
      sunny: `目前顯示「有陽台 / 落地窗」，共有 ${filteredCount} 間採光通風好房`,
      rear: `目前顯示「近嘉義後站」，共有 ${filteredCount} 間後站生活圈套房`,
    };
    els.filterSummary.textContent = labels[currentFilter] || labels.all;
  }

  function buildBadgesHtml(item) {
    const badges = [];
    if (item.is_new) {
      badges.push('<span class="badge badge-new">🔥 今日新房</span>');
    }
    if (item.has_floor_window) {
      badges.push('<span class="badge badge-window">🪟 有落地窗</span>');
    }
    if (item.has_balcony) {
      badges.push('<span class="badge badge-balcony">☀️ 有陽台</span>');
    }
    if (item.is_rear_station) {
      badges.push('<span class="badge badge-area">🚉 近嘉義後站</span>');
    } else if (item.is_west_district) {
      badges.push('<span class="badge badge-area">📍 嘉義西區</span>');
    }
    return badges.join("");
  }

  function createCardHtml(item) {
    const imgSrc = item.image ? escapeHtml(item.image) : FALLBACK_IMG;
    const title = escapeHtml(item.title);
    const rentStr = formatMoney(item.rent);
    const sizeFloor = [item.size, item.floor]
      .filter((v) => v && v !== "依現場為主")
      .join(" · ") || "坪數樓層依現場為主";

    let locationStr = escapeHtml(item.address || item.district || "嘉義市");
    if (item.landmark) {
      locationStr += `（${escapeHtml(item.landmark)}）`;
    }

    let sourceStr = escapeHtml(item.source || "租屋網");
    if (item.updated_text) {
      sourceStr += ` · ${escapeHtml(item.updated_text)}`;
    }

    const mapQuery = encodeURIComponent(item.map_query || `嘉義市 ${item.address || item.title}`);
    const mapUrl = `https://www.google.com/maps/search/?api=1&query=${mapQuery}`;
    const detailUrl = escapeHtml(item.url || "#");
    const badgesHtml = buildBadgesHtml(item);
    const topPickClass = item.has_floor_window && item.has_balcony ? " is-top-pick" : "";

    return `
      <article class="house-card${topPickClass}">
        <div class="card-photo-wrap">
          <img
            class="card-photo"
            src="${imgSrc}"
            alt="${title}"
            loading="lazy"
            referrerpolicy="no-referrer"
            onerror="this.onerror=null;this.src='${FALLBACK_IMG}';"
          />
          ${item.is_new ? '<span class="photo-new-ribbon">🔥 今日新房</span>' : ""}
        </div>

        <div class="card-body">
          ${badgesHtml ? `<div class="badge-row">${badgesHtml}</div>` : ""}

          <h2 class="card-title">${title}</h2>

          <div class="rent-row">
            <span class="rent-prefix">月租</span>
            <span class="rent-amount">${rentStr}</span>
            <span class="rent-unit">元 / 月</span>
          </div>

          <ul class="info-list">
            <li class="info-item">
              <span class="info-icon" aria-hidden="true">📐</span>
              <span class="info-label">坪數/樓層：</span>
              <span class="info-value">${escapeHtml(sizeFloor)}</span>
            </li>
            <li class="info-item">
              <span class="info-icon" aria-hidden="true">📍</span>
              <span class="info-label">位置：</span>
              <span class="info-value">${locationStr}</span>
            </li>
            <li class="info-item">
              <span class="info-icon" aria-hidden="true">🌐</span>
              <span class="info-label">來源：</span>
              <span class="info-value">${sourceStr}</span>
            </li>
          </ul>

          <div class="card-actions">
            <a class="btn-primary" href="${detailUrl}" target="_blank" rel="noopener noreferrer">
              📸 查看房屋照片與聯絡方式
            </a>
            <a class="btn-map" href="${mapUrl}" target="_blank" rel="noopener noreferrer">
              🗺️ 在地圖上看位置
            </a>
          </div>
        </div>
      </article>
    `;
  }

  function renderListings() {
    const filtered = allListings.filter((item) => matchesFilter(item, currentFilter));
    updateFilterSummary(filtered.length);

    if (filtered.length === 0) {
      els.listingGrid.innerHTML = "";
      els.emptyBox.hidden = false;
      els.loadMoreWrap.hidden = true;
      return;
    }

    els.emptyBox.hidden = true;
    const slice = filtered.slice(0, visibleCount);
    els.listingGrid.innerHTML = slice.map(createCardHtml).join("");

    const remaining = filtered.length - slice.length;
    if (remaining > 0) {
      els.loadMoreBtn.textContent = `顯示更多房子（還有 ${remaining} 間）`;
      els.loadMoreWrap.hidden = false;
    } else {
      els.loadMoreWrap.hidden = true;
    }
  }

  function setFilter(filterKey) {
    currentFilter = filterKey;
    visibleCount = PAGE_SIZE;

    els.filterButtons.forEach((btn) => {
      const isActive = btn.dataset.filter === filterKey;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-pressed", String(isActive));
    });

    renderListings();
  }

  function updateSourcesFooter(sourcesStatus) {
    if (!sourcesStatus || typeof sourcesStatus !== "object") return;
    const parts = Object.entries(sourcesStatus).map(([name, info]) => {
      if (info && info.ok) {
        return `${name}（${info.count} 間）`;
      }
      return `${name}（本次暫無）`;
    });
    if (parts.length > 0) {
      els.sourcesNote.textContent = `本次資料來源：${parts.join("、")}`;
    }
  }

  async function loadData() {
    els.loadingBox.hidden = false;
    els.errorBox.hidden = true;
    els.emptyBox.hidden = true;

    try {
      // 加上時間戳避免瀏覽器快取舊的 data.json
      const res = await fetch(`data.json?t=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      allListings = Array.isArray(data.listings) ? data.listings : [];

      updateGreeting(allListings.length);
      els.lastUpdatedText.textContent = `最後更新時間：${data.last_updated || "剛剛"}（台灣時間）`;
      updateSourcesFooter(data.sources_status);
      updateFilterCounts();

      els.loadingBox.hidden = true;
      renderListings();
    } catch (err) {
      console.error("讀取 data.json 失敗:", err);
      els.loadingBox.hidden = true;
      els.errorMessage.textContent = "目前無法讀取房源資料，請確認網路連線後點擊下方按鈕重試。";
      els.errorBox.hidden = false;
      updateGreeting(0);
      els.lastUpdatedText.textContent = "最後更新時間：暫時無法讀取";
    }
  }

  // 綁定分類按鈕點擊事件
  els.filterButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      setFilter(btn.dataset.filter || "all");
    });
  });

  els.loadMoreBtn.addEventListener("click", () => {
    visibleCount += PAGE_SIZE;
    renderListings();
  });

  els.retryBtn.addEventListener("click", loadData);
  els.resetFilterBtn.addEventListener("click", () => setFilter("all"));

  // 捲動時顯示「回上面選分類」按鈕
  window.addEventListener(
    "scroll",
    () => {
      els.backToTop.hidden = window.scrollY < 450;
    },
    { passive: true }
  );

  // 啟動載入
  loadData();
})();
