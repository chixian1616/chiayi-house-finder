#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
沈爸爸的嘉義找房網站 — 自動租屋爬蟲 (scraper.py)
目標網站：591 租屋網、好房網 HouseFun、樂屋網 Rakuya
篩選條件：嘉義市（優先嘉義西區 / 嘉義火車站後站）、獨立套房、月租 10,000 元（含）以下
輸出檔案：data.json（保留近 7 天物件、自動去重、依長輩需求智慧評分排序）
"""

import base64
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, unquote

import requests
from bs4 import BeautifulSoup

# 台灣時區 (UTC+8)
TW_TZ = timezone(timedelta(hours=8))

# 輸出路徑
BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "data.json"

# 篩選與排序設定
MAX_RENT = 10000
MIN_RENT = 2000
RETENTION_DAYS = 7

# 嘉義火車站後站生活圈關鍵字
REAR_STATION_KEYWORDS = [
    "後站",
    "車站後",
    "轉運中心",
    "嘉義轉運站",
    "中興路",
    "友愛路",
    "友忠路",
    "北興街",
    "博愛路",
    "友孝路",
    "雙竹街",
    "自由路",
    "友竹街",
    "興達路",
    "北香湖",
    "嘉義醫院",
    "德安路",
    "八德路",
]

# 排除非獨立套房關鍵字
EXCLUDE_KEYWORDS = [
    "雅房",
    "分租雅房",
    "共用衛浴",
    "車位",
    "停車位",
    "店面",
    "辦公室",
    "廠房",
    "倉庫",
    "地下室",
    "土地",
    "攤位",
]

# 陽台與落地窗偵測關鍵字
BALCONY_KEYWORDS = ["陽台", "獨立陽台", "個人陽台", "小陽台", "大陽台", "露台"]
FLOOR_WINDOW_KEYWORDS = ["落地窗", "大落地窗", "景觀落地窗", "陽台落地窗"]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("chiayi_house_scraper")


def now_tw() -> datetime:
    return datetime.now(TW_TZ)


def clean_text(text: Optional[str]) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def parse_int(text: str) -> int:
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0


def is_excluded_listing(title: str, room_type: str = "", extra_text: str = "") -> bool:
    combined = f"{title} {room_type} {extra_text}"
    for kw in EXCLUDE_KEYWORDS:
        if kw in combined:
            return True
    # 若明確標示為「分租套房」以外的其他非套房（如整層住家且無套房字樣），過濾掉
    if room_type and ("整層住家" in room_type or "雅房" in room_type):
        return True
    return False


def detect_is_new_from_text(updated_text: str, tags: List[str], now: datetime) -> bool:
    """依據網站回傳的更新/上架時間文字與標籤，判斷是否為今日新房。"""
    if any("新上架" in t or "今日" in t for t in tags):
        return True
    txt = updated_text or ""
    if any(k in txt for k in ["剛剛", "今天", "今日", "秒前", "分鐘內", "分鐘前"]):
        return True
    m_hr = re.search(r"(\d+)\s*小時", txt)
    if m_hr:
        hours_ago = int(m_hr.group(1))
        # 避免舊物件例行自動刷新導致過多紅標，首次抓取僅將 3 小時內且屬今日者標為新房
        if hours_ago <= min(3, max(1, now.hour)):
            return True
    return False


def build_map_query(district: str, address: str) -> str:
    addr = address.replace("西區-", "嘉義市西區").replace("東區-", "嘉義市東區")
    if "嘉義" not in addr:
        prefix = district if "嘉義" in district else f"嘉義市{district}"
        addr = f"{prefix}{addr}"
    return addr.strip()


def compute_features_and_score(item: Dict[str, Any]) -> Dict[str, Any]:
    """計算物件特徵旗標與智慧優先權重分數。"""
    text_pool = " ".join(
        [
            item.get("title", ""),
            item.get("address", ""),
            item.get("district", ""),
            item.get("landmark", ""),
            " ".join(item.get("tags", [])),
            item.get("description_snippet", ""),
        ]
    )

    has_balcony = bool(item.get("has_balcony")) or any(
        kw in text_pool for kw in BALCONY_KEYWORDS
    )
    has_floor_window = bool(item.get("has_floor_window")) or any(
        kw in text_pool for kw in FLOOR_WINDOW_KEYWORDS
    )
    is_west_district = (
        "西區" in item.get("district", "")
        or "西區" in item.get("address", "")
        or "西區" in item.get("title", "")
    )
    is_rear_station = any(kw in text_pool for kw in REAR_STATION_KEYWORDS)
    is_new = bool(item.get("is_new"))

    # 評分權重計算（分數越高排越上面）
    score = 0

    # 1. 新鮮度加權：今日新房置頂
    if is_new:
        score += 120

    # 2. 落地窗與陽台加權（同時符合最高分，單獨符合次之）
    if has_floor_window and has_balcony:
        score += 100
    elif has_floor_window:
        score += 55
    elif has_balcony:
        score += 50

    # 3. 地區加權（後站生活圈與嘉義西區）
    if is_rear_station:
        score += 45
    if is_west_district:
        score += 30

    # 4. 額外長輩友善微加分（有電梯、一樓免爬樓梯、近車站）
    floor_txt = item.get("floor", "")
    if any("電梯" in t for t in item.get("tags", [])) or "電梯" in item.get("title", ""):
        score += 8
    if floor_txt.startswith("1F") or floor_txt.startswith("1/"):
        score += 6
    if "嘉義火車站" in item.get("landmark", ""):
        score += 10

    item["has_balcony"] = has_balcony
    item["has_floor_window"] = has_floor_window
    item["is_west_district"] = is_west_district
    item["is_rear_station"] = is_rear_station
    item["is_new"] = is_new
    item["score"] = score
    return item


# ==============================================================================
# 網站 1：591 租屋網（SSR HTML 列表頁 + 選擇性詳情頁補充落地窗/陽台資訊）
# 確認真實網址：https://rent.591.com.tw/list?region=12&kind=2&price=$_10000$&sort=posttime_desc
# region=12 為嘉義市、kind=2 為獨立套房
# ==============================================================================
def scrape_591(existing_map: Dict[str, Dict[str, Any]], now: datetime) -> Tuple[List[Dict[str, Any]], str]:
    session = requests.Session()
    session.headers.update(HEADERS)
    results: List[Dict[str, Any]] = []
    seen_ids = set()

    max_pages = 4
    for page in range(1, max_pages + 1):
        url = (
            f"https://rent.591.com.tw/list"
            f"?region=12&kind=2&price=$_10000$&sort=posttime_desc&page={page}"
        )
        logger.info("[591] 抓取第 %d 頁: %s", page, url)
        resp = session.get(url, timeout=20)
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.select("div.item[data-id]")
        if not cards:
            logger.info("[591] 第 %d 頁無更多物件，結束翻頁。", page)
            break

        page_new_count = 0
        for card in cards:
            raw_id = card.get("data-id", "").strip()
            if not raw_id or raw_id in seen_ids:
                continue
            seen_ids.add(raw_id)
            listing_id = f"591_{raw_id}"

            title_el = card.select_one(".item-info-title a.link")
            if not title_el:
                continue
            title = clean_text(title_el.get("title") or title_el.get_text())
            href = title_el.get("href", "").strip()
            if href.startswith("//"):
                href = "https:" + href
            elif href.startswith("/"):
                href = "https://rent.591.com.tw" + href

            # 價格
            price_el = card.select_one(".item-info-price strong")
            rent = parse_int(price_el.get_text() if price_el else "")
            if rent < MIN_RENT or rent > MAX_RENT:
                continue

            # 圖片
            img_el = card.select_one(".item-img img")
            image_url = ""
            if img_el:
                image_url = (img_el.get("src") or img_el.get("data-src") or "").strip()
                if image_url.startswith("//"):
                    image_url = "https:" + image_url

            # 標籤
            tags = [clean_text(t.get_text()) for t in card.select(".item-info-tag .tag")]
            tags = [t for t in tags if t]
            # 標題列上的額外標籤（例如「新上架」）
            for extra_tag in card.select(".item-info-title .tag"):
                et = clean_text(extra_tag.get_text())
                if et and et not in tags and et != "優選好屋":
                    tags.append(et)

            # 資訊列：房型/坪數/樓層、路段位置、地標距離、更新時間
            room_type = "獨立套房"
            size_text = ""
            floor_text = ""
            address = ""
            landmark = ""
            updated_text = ""

            for row in card.select(".item-info-txt"):
                row_text = clean_text(row.get_text(" ", strip=True))
                if row.select_one("i.house-home"):
                    parts = [clean_text(s.get_text()) for s in row.find_all("span", recursive=False)]
                    for p in parts:
                        if "套房" in p or "雅房" in p or "住家" in p:
                            room_type = p
                        elif "坪" in p:
                            size_text = p
                        elif "F" in p or "樓" in p:
                            floor_text = p
                elif row.select_one("i.house-place"):
                    address = row_text
                elif row.select_one("i.house-bus-line"):
                    landmark = row_text
                elif "role-name" in (row.get("class") or []):
                    for sp in row.find_all("span"):
                        st = clean_text(sp.get_text())
                        if "更新" in st or "前" in st or "天" in st or "小時" in st or "分鐘" in st:
                            updated_text = st
                            break

            if is_excluded_listing(title, room_type, " ".join(tags)):
                continue

            district = "嘉義市西區" if "西區" in address else ("嘉義市東區" if "東區" in address else "嘉義市")

            # 保留既有的詳情頁快取資訊（避免每次 30 分鐘重抓已檢查過的詳情頁）
            prev = existing_map.get(listing_id)
            detail_checked = bool(prev.get("detail_checked")) if prev else False
            desc_snippet = prev.get("description_snippet", "") if prev else ""
            prev_floor_win = bool(prev.get("has_floor_window")) if prev else False
            prev_balcony = bool(prev.get("has_balcony")) if prev else False

            is_new_site = detect_is_new_from_text(updated_text, tags, now)
            today_str = now.strftime("%Y-%m-%d")
            if prev:
                first_seen_date = prev.get("first_seen_date", today_str)
                # 若先前已存在，只有「今天首次發現」或網站標註今日更新才算 is_new
                is_new = (first_seen_date == today_str and bool(prev.get("is_new"))) or is_new_site
            else:
                first_seen_date = today_str
                # 若已有歷史資料，全新出現的物件即為今日新房；若是首次建立資料，則以網站時間判斷
                is_new = True if existing_map else is_new_site

            item: Dict[str, Any] = {
                "id": listing_id,
                "source": "591租屋網",
                "title": title,
                "url": href,
                "image": image_url,
                "rent": rent,
                "size": size_text or "依現場為主",
                "floor": floor_text or "依現場為主",
                "room_type": room_type,
                "district": district,
                "address": address or district,
                "map_query": build_map_query(district, address or title),
                "landmark": landmark,
                "tags": tags[:6],
                "updated_text": updated_text,
                "has_balcony": prev_balcony or any("陽台" in t for t in tags),
                "has_floor_window": prev_floor_win,
                "is_new": is_new,
                "first_seen_date": first_seen_date,
                "last_seen_at": now.isoformat(),
                "detail_checked": detail_checked,
                "description_snippet": desc_snippet,
            }
            compute_features_and_score(item)
            results.append(item)
            page_new_count += 1

        if page_new_count == 0 or len(cards) < 30:
            break
        time.sleep(0.6)

    # 對尚未檢查詳情頁的物件（優先西區與後站），抽檢詳情頁以精準辨識「落地窗」與「陽台」
    unchecked = [x for x in results if not x["detail_checked"]]
    # 西區與後站物件最優先檢查
    unchecked.sort(key=lambda x: (not x["is_rear_station"], not x["is_west_district"], -x["score"]))
    max_detail_checks = 35
    checked_now = 0
    for item in unchecked[:max_detail_checks]:
        try:
            r_det = session.get(item["url"], timeout=12)
            if r_det.status_code == 200:
                det_soup = BeautifulSoup(r_det.text, "html.parser")
                # 1. 檢查設備清單中「非刪除線 (class != del)」的陽台項目
                for dl in det_soup.select("dl"):
                    dl_classes = dl.get("class") or []
                    if "del" not in dl_classes and "陽台" in dl.get_text():
                        item["has_balcony"] = True

                # 2. 僅檢查屋主/代理人真實填寫的「屋況介紹」內容（避免誤判頁尾/設備未勾選字樣）
                cond_els = det_soup.select(".house-condition-content, .article.t5-rich-editor")
                cond_text = clean_text(" ".join(el.get_text(" ", strip=True) for el in cond_els))
                if "共用衛浴" in cond_text and "獨立衛浴" not in cond_text:
                    item["_exclude"] = True
                if any(kw in cond_text for kw in FLOOR_WINDOW_KEYWORDS):
                    item["has_floor_window"] = True
                if any(kw in cond_text for kw in BALCONY_KEYWORDS):
                    # 排除明確寫「無陽台 / 沒有陽台」
                    if not re.search(r"(無|沒有|沒附)陽台", cond_text):
                        item["has_balcony"] = True
                item["detail_checked"] = True
                compute_features_and_score(item)
                checked_now += 1
            time.sleep(0.3)
        except Exception as exc:
            logger.debug("[591] 詳情頁略過 %s: %s", item["url"], exc)

    results = [x for x in results if not x.pop("_exclude", False)]
    logger.info("[591] 完成：共取得 %d 筆獨立套房（本次補充詳情檢查 %d 筆）", len(results), checked_now)
    return results, f"成功抓取 {len(results)} 筆"


# ==============================================================================
# 網站 2：好房網 HouseFun（真實後端 API：/ashx/search/search.ashx）
# CityId="0014" 為嘉義市、PurposeID="2" 為獨立套房、PriceH="10000"
# ==============================================================================
def _hf_b64_enc(val: str) -> str:
    return quote(base64.b64encode(str(val).encode("utf-8")).decode("ascii"), safe="")


def _hf_b64_dec(val: Any) -> str:
    if not val:
        return ""
    return base64.b64decode(unquote(str(val))).decode("utf-8", errors="replace")


def scrape_housefun(existing_map: Dict[str, Dict[str, Any]], now: datetime) -> Tuple[List[Dict[str, Any]], str]:
    session = requests.Session()
    session.headers.update(HEADERS)

    page_url = "https://rent.housefun.com.tw/region/%E5%98%89%E7%BE%A9%E5%B8%82_%E8%A5%BF%E5%8D%80/"
    logger.info("[好房網] 初始化搜尋頁取得 VID 與 Session")
    r0 = session.get(page_url, timeout=20)
    r0.raise_for_status()

    m_vid = re.search(r'id="hidjsVID"[^>]*value="([^"]+)"', r0.text)
    vid = m_vid.group(1) if m_vid else ""
    if vid and len(vid) >= 4:
        f_part = vid[0:2]
        e_val = int(vid[1:3])
        o_val = int(vid[2:4])
        if o_val != 0:
            ratio = e_val / o_val
            ratio_str = str(int(ratio)) if ratio.is_integer() else str(ratio)
            api_url = f"https://rent.housefun.com.tw/ashx/search/search.ashx?VID={f_part}{ratio_str}"
        else:
            api_url = "https://rent.housefun.com.tw/ashx/search/search.ashx"
    else:
        api_url = "https://rent.housefun.com.tw/ashx/search/search.ashx"

    results: List[Dict[str, Any]] = []
    seen_ids = set()
    method_b64 = base64.b64encode(b"INQUIRE").decode("ascii")

    for page in range(1, 4):
        req_input = {
            "DataUnit": "1",
            "DataType": "1",
            "DataTab": "1",
            "OrderBy": "ByUpdate",
            "OrderType": "Desc",
            "CityId": "0014",
            "CityId2": "",
            "CityId3": "",
            "CityName": "嘉義市",
            "CityName2": "",
            "CityName3": "",
            "AreaId": "",
            "AreaId2": "",
            "AreaId3": "",
            "AreaName": "",
            "AreaName2": "",
            "AreaName3": "",
            "PurposeID": "2",  # 獨立套房
            "PriceRental": "",
            "PriceL": "",
            "PriceH": str(MAX_RENT),
            "MRTLine": "",
            "MRTLine2": "",
            "MRTLine3": "",
            "MRTLineName": "",
            "MRTLineName2": "",
            "MRTLineName3": "",
            "MRTStation": "",
            "MRTStation2": "",
            "MRTStation3": "",
            "MRTStationName": "",
            "MRTStationName2": "",
            "MRTStationName3": "",
            "SchoolType": "",
            "SchoolTypeName": "",
            "SchoolId": "",
            "SchoolName": "",
            "BuildingID": "",
            "BuildingName": "",
            "KeyWord": "",
            "KWkind": "",
            "KWID": "",
            "KWCounty": "",
            "KWDistrict": "",
            "NotRequiredOtherFeeID": "",
            "NotRequiredEquipmentID": "",
            "NotRequiredBaseMent": "",
            "Room": "",
            "LevelGroundID": "",
            "CaseTypeID": "",
            "AgentPositionID": "",
            "CaseFromFloor": "",
            "CaseToFloor": "",
            "BuildYear": "",
            "BuildYearL": "",
            "BuildYearH": "",
            "chkOTLimSex": "",
            "OTLimSex": "",
            "OTParkingSpace": "",
            "OTLimWithLandlord": "",
            "OTLimPet": "",
            "TGType": "",
            "EquipmentID": "",
            "PMPage": str(page),
            "BrowseMode": "",
            "CenterLat": "",
            "CenterLng": "",
            "SID": "",
            "Distance": "",
            "SearchList": "",
            "MemberID": "",
            "MainShopID": "",
            "AgentName": "",
            "LandlordNo": "",
        }
        encoded_data = {k: _hf_b64_enc(v) for k, v in req_input.items()}
        body = f'RequestPackage={{"Method":"{method_b64}","Data":{json.dumps(encoded_data, separators=(",", ":"))}}}'

        resp = session.post(
            api_url,
            data=body.encode("utf-8"),
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Referer": page_url,
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=20,
        )
        resp.raise_for_status()
        payload = resp.json()
        if _hf_b64_dec(payload.get("Status")) != "1":
            raise RuntimeError(f"好房網 API 回傳錯誤: {_hf_b64_dec(payload.get('StatusMessage'))}")

        raw_data = payload.get("Data") or {}
        search_html = _hf_b64_dec(raw_data.get("SearchContent", ""))
        page_count_str = _hf_b64_dec(raw_data.get("PageCount", "1/1"))
        soup = BeautifulSoup(search_html, "html.parser")
        articles = soup.select("article.DataList")
        if not articles:
            break

        for art in articles:
            a_el = art.select_one("h3.title a")
            if not a_el:
                continue
            href = a_el.get("href", "").strip()
            m_id = re.search(r"/rent/house/(\d+)", href)
            if not m_id:
                continue
            raw_id = m_id.group(1)
            if raw_id in seen_ids:
                continue
            seen_ids.add(raw_id)
            listing_id = f"hf_{raw_id}"

            full_url = href if href.startswith("http") else f"https://rent.housefun.com.tw{href}"
            title = clean_text(a_el.get("title") or a_el.get_text())
            addr_el = art.select_one("address.addr")
            address = clean_text(addr_el.get_text() if addr_el else "")
            if "嘉義市" not in address:
                continue

            # 解析租金、坪數、更新時間
            rent = 0
            size_text = ""
            updated_text = ""
            for li in art.select(".info li.InfoList"):
                li_txt = clean_text(li.get_text(" ", strip=True))
                if "租金" in li_txt:
                    rent = parse_int(li_txt)
                elif "坪數" in li_txt:
                    m_ping = re.search(r"([\d.]+\s*坪)", li_txt)
                    if m_ping:
                        size_text = m_ping.group(1).replace(" ", "")
                elif "更新" in li_txt:
                    updated_text = li_txt.replace("更新：", "").strip()

            if rent < MIN_RENT or rent > MAX_RENT:
                continue

            # 樓層與格局
            pattern_el = art.select_one(".sectionList .pattern")
            floor_raw = clean_text(pattern_el.get_text() if pattern_el else "")
            floor_text = floor_raw.replace("樓層：", "").replace(" ", "")
            if "/" in floor_text and "F" not in floor_text:
                parts = floor_text.split("/")
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    floor_text = f"{parts[0]}F/{parts[1]}F"

            level_el = art.select_one(".sectionList .level")
            level_text = clean_text(level_el.get_text() if level_el else "")
            if is_excluded_listing(title, level_text, address):
                continue

            # 圖片（將縮圖 150/110 升級為 450/330 清晰大圖）
            img_el = art.select_one(".photoWrap img")
            image_url = ""
            if img_el:
                image_url = (img_el.get("src") or "").strip()
                image_url = image_url.replace("/ShowPic/150/110/", "/ShowPic/450/330/")

            district = "嘉義市西區" if "西區" in address else ("嘉義市東區" if "東區" in address else "嘉義市")
            prev = existing_map.get(listing_id)
            detail_checked = bool(prev.get("detail_checked")) if prev else False
            prev_floor_win = bool(prev.get("has_floor_window")) if prev else False
            prev_balcony = bool(prev.get("has_balcony")) if prev else False

            is_new_site = detect_is_new_from_text(updated_text, [], now)
            today_str = now.strftime("%Y-%m-%d")
            if prev:
                first_seen_date = prev.get("first_seen_date", today_str)
                is_new = (first_seen_date == today_str and bool(prev.get("is_new"))) or is_new_site
            else:
                first_seen_date = today_str
                is_new = True if existing_map else is_new_site

            item: Dict[str, Any] = {
                "id": listing_id,
                "source": "好房網",
                "title": title,
                "url": full_url,
                "image": image_url,
                "rent": rent,
                "size": size_text or "依現場為主",
                "floor": floor_text or "依現場為主",
                "room_type": "獨立套房",
                "district": district,
                "address": address,
                "map_query": build_map_query(district, address),
                "landmark": "",
                "tags": ["獨立衛浴"] if "1衛" in level_text else [],
                "updated_text": updated_text,
                "has_balcony": prev_balcony,
                "has_floor_window": prev_floor_win,
                "is_new": is_new,
                "first_seen_date": first_seen_date,
                "last_seen_at": now.isoformat(),
                "detail_checked": detail_checked,
                "description_snippet": "",
            }
            compute_features_and_score(item)
            results.append(item)

        # 檢查總頁數
        m_pg = re.search(r"(\d+)\s*/\s*(\d+)", page_count_str)
        if not m_pg or page >= int(m_pg.group(2)):
            break
        time.sleep(0.5)

    # 抽檢尚未檢查的好房網詳情頁（最多 10 筆）
    for item in [x for x in results if not x["detail_checked"]][:10]:
        try:
            rd = session.get(item["url"], timeout=12)
            if rd.status_code == 200:
                ds = BeautifulSoup(rd.text, "html.parser")
                # 僅檢查特色說明區塊，避免誤抓未勾選的設施圖示
                desc_els = ds.select(".feature, .house-desc, .desc, .detail-info, #HouseFeature, .m-house-info")
                if desc_els:
                    txt = clean_text(" ".join(el.get_text(" ", strip=True) for el in desc_els))
                else:
                    for junk in ds.select("header, footer, script, style, .disabled, .none"):
                        junk.decompose()
                    txt = clean_text(ds.get_text(" ", strip=True))
                if any(kw in txt for kw in FLOOR_WINDOW_KEYWORDS):
                    item["has_floor_window"] = True
                if any(kw in txt for kw in BALCONY_KEYWORDS) and not re.search(r"(無|沒有)陽台", txt):
                    item["has_balcony"] = True
                item["detail_checked"] = True
                compute_features_and_score(item)
            time.sleep(0.3)
        except Exception as exc:
            logger.debug("[好房網] 詳情頁略過 %s: %s", item["url"], exc)

    logger.info("[好房網] 完成：共取得 %d 筆獨立套房", len(results))
    return results, f"成功抓取 {len(results)} 筆"


# ==============================================================================
# 網站 3：樂屋網 Rakuya（真實網址：https://www.rakuya.com.tw/rent/search?city=18&section=179）
# 註：樂屋網目前前端掛載 Cloudflare 防爬蟲挑戰，若回傳 403 將禮貌略過並寫入 log
# ==============================================================================
def scrape_rakuya(existing_map: Dict[str, Dict[str, Any]], now: datetime) -> Tuple[List[Dict[str, Any]], str]:
    session = requests.Session()
    session.headers.update(HEADERS)

    # city=18 為嘉義市、section=179 為嘉義市西區
    url = "https://www.rakuya.com.tw/rent/search?city=18&section=179"
    logger.info("[樂屋網] 嘗試抓取: %s", url)
    resp = session.get(url, timeout=15)

    if resp.status_code == 403 or "Just a moment" in resp.text or "cf-browser-verification" in resp.text:
        raise RuntimeError(f"樂屋網啟用 Cloudflare 防護挑戰 (HTTP {resp.status_code})，遵循規範略過")

    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    results: List[Dict[str, Any]] = []
    today_str = now.strftime("%Y-%m-%d")

    cards = soup.select("section.list__info, div.block__info, article.rent-item, .list-item")
    for card in cards:
        a_el = card.select_one("a[href*='/rent_item/'], a[href*='/rent/']")
        if not a_el:
            continue
        href = a_el.get("href", "").strip()
        full_url = href if href.startswith("http") else f"https://www.rakuya.com.tw{href}"
        m_id = re.search(r"ehid=([A-Za-z0-9]+)|/(\d{5,})", full_url)
        raw_id = (m_id.group(1) or m_id.group(2)) if m_id else str(abs(hash(full_url)))
        listing_id = f"rakuya_{raw_id}"

        title = clean_text(a_el.get("title") or a_el.get_text())
        card_text = clean_text(card.get_text(" ", strip=True))
        if is_excluded_listing(title, "", card_text):
            continue

        # 只收獨立套房
        if "套房" not in card_text:
            continue

        m_rent = re.search(r"([\d,]+)\s*元", card_text)
        rent = parse_int(m_rent.group(1)) if m_rent else 0
        if rent < MIN_RENT or rent > MAX_RENT:
            continue

        m_size = re.search(r"([\d.]+\s*坪)", card_text)
        size_text = m_size.group(1).replace(" ", "") if m_size else "依現場為主"
        m_floor = re.search(r"(\d+F/\d+F|\d+樓/\d+樓)", card_text)
        floor_text = m_floor.group(1) if m_floor else "依現場為主"

        addr_el = card.select_one(".list__address, .address, address")
        address = clean_text(addr_el.get_text() if addr_el else "嘉義市西區")
        district = "嘉義市西區" if "西區" in address else ("嘉義市東區" if "東區" in address else "嘉義市")

        img_el = card.select_one("img")
        image_url = (img_el.get("data-src") or img_el.get("src") or "").strip() if img_el else ""

        prev = existing_map.get(listing_id)
        is_new = (prev.get("first_seen_date") == today_str) if prev else bool(existing_map)

        item: Dict[str, Any] = {
            "id": listing_id,
            "source": "樂屋網",
            "title": title,
            "url": full_url,
            "image": image_url,
            "rent": rent,
            "size": size_text,
            "floor": floor_text,
            "room_type": "獨立套房",
            "district": district,
            "address": address,
            "map_query": build_map_query(district, address),
            "landmark": "",
            "tags": [],
            "updated_text": "",
            "has_balcony": False,
            "has_floor_window": False,
            "is_new": is_new,
            "first_seen_date": prev.get("first_seen_date", today_str) if prev else today_str,
            "last_seen_at": now.isoformat(),
            "detail_checked": False,
            "description_snippet": "",
        }
        compute_features_and_score(item)
        results.append(item)

    logger.info("[樂屋網] 完成：共取得 %d 筆獨立套房", len(results))
    return results, f"成功抓取 {len(results)} 筆"


# ==============================================================================
# 合併、去重、保留近 7 天資料與寫入 data.json
# ==============================================================================
def load_existing_data() -> Dict[str, Dict[str, Any]]:
    if not DATA_FILE.exists():
        return {}
    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        listings = data.get("listings", [])
        return {item["id"]: item for item in listings if isinstance(item, dict) and item.get("id")}
    except Exception as exc:
        logger.warning("讀取舊 data.json 失敗，將重新建立: %s", exc)
        return {}


def normalize_dedup_key(item: Dict[str, Any]) -> str:
    """建立跨來源/重複刊登的近似去重鍵值。"""
    title_norm = re.sub(r"[\W_]+", "", item.get("title", "")).lower()[:18]
    addr_norm = re.sub(r"[\W_]+", "", item.get("address", "")).replace("嘉義市", "")
    return f"{addr_norm}|{item.get('rent', 0)}|{title_norm}"


def merge_and_save(
    existing_map: Dict[str, Dict[str, Any]],
    fresh_items: List[Dict[str, Any]],
    sources_status: Dict[str, Dict[str, Any]],
    now: datetime,
) -> Dict[str, Any]:
    cutoff = now - timedelta(days=RETENTION_DAYS)
    today_str = now.strftime("%Y-%m-%d")

    merged_by_id: Dict[str, Dict[str, Any]] = {}

    # 1. 先放入 7 天內仍有見過的舊資料
    for lid, old_item in existing_map.items():
        try:
            seen_dt = datetime.fromisoformat(old_item.get("last_seen_at", ""))
            if seen_dt.tzinfo is None:
                seen_dt = seen_dt.replace(tzinfo=TW_TZ)
        except Exception:
            seen_dt = now
        if seen_dt < cutoff:
            continue
        # 跨日後自動取消舊物件的「今日新房」標記
        if old_item.get("first_seen_date") != today_str:
            old_item["is_new"] = False
        compute_features_and_score(old_item)
        merged_by_id[lid] = old_item

    # 2. 寫入本次最新抓到的物件（同 ID 覆蓋更新）
    for item in fresh_items:
        merged_by_id[item["id"]] = item

    # 3. 依分數排序後，去除同標題/同路段/同租金的重複刊登
    candidates = list(merged_by_id.values())
    candidates.sort(key=lambda x: (-x["score"], x["rent"], x["id"]))

    deduped: List[Dict[str, Any]] = []
    seen_fingerprints = set()
    for item in candidates:
        fp = normalize_dedup_key(item)
        if fp in seen_fingerprints:
            continue
        seen_fingerprints.add(fp)
        # 輸出到前端前清理內部暫存欄位
        clean_item = {
            "id": item["id"],
            "source": item["source"],
            "title": item["title"],
            "url": item["url"],
            "image": item["image"],
            "rent": item["rent"],
            "size": item["size"],
            "floor": item["floor"],
            "room_type": item["room_type"],
            "district": item["district"],
            "address": item["address"],
            "map_query": item["map_query"],
            "landmark": item.get("landmark", ""),
            "tags": item.get("tags", []),
            "updated_text": item.get("updated_text", ""),
            "has_balcony": item["has_balcony"],
            "has_floor_window": item["has_floor_window"],
            "is_west_district": item["is_west_district"],
            "is_rear_station": item["is_rear_station"],
            "is_new": item["is_new"],
            "score": item["score"],
            "first_seen_date": item["first_seen_date"],
            "last_seen_at": item["last_seen_at"],
            "detail_checked": item.get("detail_checked", False),
        }
        deduped.append(clean_item)

    output = {
        "last_updated": now.strftime("%Y/%m/%d %H:%M"),
        "total_count": len(deduped),
        "sources_status": sources_status,
        "listings": deduped,
    }

    with DATA_FILE.open("w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    logger.info(
        "已寫入 %s：共 %d 筆（今日新房 %d、有陽台/落地窗 %d、近後站 %d、西區 %d）",
        DATA_FILE.name,
        len(deduped),
        sum(1 for x in deduped if x["is_new"]),
        sum(1 for x in deduped if x["has_balcony"] or x["has_floor_window"]),
        sum(1 for x in deduped if x["is_rear_station"]),
        sum(1 for x in deduped if x["is_west_district"]),
    )
    return output


def main() -> None:
    now = now_tw()
    logger.info("===== 開始執行「沈爸爸的嘉義找房網站」爬蟲 (%s 台灣時間) =====", now.strftime("%Y/%m/%d %H:%M"))
    existing_map = load_existing_data()

    scrapers = [
        ("591租屋網", scrape_591),
        ("好房網", scrape_housefun),
        ("樂屋網", scrape_rakuya),
    ]

    all_fresh: List[Dict[str, Any]] = []
    sources_status: Dict[str, Dict[str, Any]] = {}

    for source_name, fn in scrapers:
        try:
            items, note = fn(existing_map, now)
            all_fresh.extend(items)
            sources_status[source_name] = {
                "ok": True,
                "count": len(items),
                "note": note,
            }
        except Exception as exc:
            logger.warning("[%s] 抓取失敗，已略過（不影響其他網站）: %s", source_name, exc)
            sources_status[source_name] = {
                "ok": False,
                "count": 0,
                "note": str(exc),
            }

    merge_and_save(existing_map, all_fresh, sources_status, now)
    logger.info("===== 爬蟲執行完畢 =====")


if __name__ == "__main__":
    main()
