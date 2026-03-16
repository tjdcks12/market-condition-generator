#!/usr/bin/env python3
"""
매일 아침 시황 데이터 자동 수집 및 NotebookLM용 .txt 파일 생성 스크립트
실행: python3 morning_briefing.py

수집 소스:
  [시세] yfinance (미국/유럽/아시아 지수, 환율, 금리, 원자재, 암호화폐)
  [뉴스] 연합인포맥스 오늘의 마켓뷰, 한경 글로벌마켓
  [뉴스] CNBC RSS, MarketWatch RSS, Investing.com RSS
  [뉴스] 이데일리 마켓in
  [리포트] 네이버 증권 리서치 (PDF 다운로드 포함)
  [캘린더] Investing.com 경제 캘린더
"""

import yfinance as yf
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
import json
import time
import os
import sys

# ─── 설정 ───────────────────────────────────────────────
OUTPUT_DIR = os.path.dirname(os.path.abspath(__file__))
DATE_STR = datetime.now().strftime("%Y%m%d")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, f"시황_{DATE_STR}.txt")
PDF_DIR = os.path.join(OUTPUT_DIR, f"리포트_{DATE_STR}")

# ─── 날짜 기반 필터링 설정 ────────────────────────────────
import argparse

parser = argparse.ArgumentParser()
parser.add_argument("--hours", type=int, default=None, help="Limit news to last N hours")
args = parser.parse_args()

# 월요일: 금요일 00:00 ~ 현재 (주말 전체 커버)
# 화~금: 전일 12:00 ~ 현재 (전일 오후 ~ 당일 아침)
_now = datetime.now()
IS_MONDAY = _now.weekday() == 0  # 0=월요일
NEWS_MULTIPLIER = 2.5 if IS_MONDAY else 1.0  # 월요일: 2.5배 수집

if args.hours is not None:
    CUTOFF_DT = _now - timedelta(hours=args.hours)
elif IS_MONDAY:
    CUTOFF_DT = (_now - timedelta(days=3)).replace(hour=0, minute=0, second=0, microsecond=0)
else:
    CUTOFF_DT = (_now - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)

print(f"  [필터] 컷오프 시각: {CUTOFF_DT.strftime('%Y-%m-%d %H:%M')} ~ 현재", file=sys.stderr)

# ─── URL 캐시 (중복 수집 방지) ────────────────────────────
CACHE_FILE = os.path.join(OUTPUT_DIR, f".cache_{DATE_STR}.json")

def load_cache():
    """당일 캐시 파일에서 이미 수집된 URL 목록을 로드한다."""
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return set(data.get("urls", []))
        except Exception:
            pass
    return set()

def save_cache(urls):
    """수집된 URL 목록을 캐시 파일에 저장한다."""
    try:
        with open(CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump({"date": DATE_STR, "urls": list(urls), "updated": _now.isoformat()}, f, ensure_ascii=False)
    except Exception as e:
        print(f"  [WARN] 캐시 저장 실패: {e}", file=sys.stderr)

CACHED_URLS = load_cache()
NEW_URLS = set()  # 이번 실행에서 새로 수집된 URL

def check_url(url):
    """URL이 신규인지 확인하고 등록한다. 신규면 True, 기존이면 False."""
    if url in CACHED_URLS:
        return False
    NEW_URLS.add(url)
    return True

from dotenv import load_dotenv
load_dotenv()

# Discord 웹훅 URL
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

EINFOMAX_BASE = "https://news.einfomax.co.kr"
NAVER_RESEARCH_BASE = "https://finance.naver.com/research"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 1. 시세 데이터 수집 (yfinance)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def fetch_quote(ticker, name):
    """단일 종목/지수 시세를 가져온다. 월요일에는 금요일 대비 변동폭을 정확히 잡기 위해 5d 조회."""
    try:
        t = yf.Ticker(ticker)
        period = "5d" if IS_MONDAY else "2d"
        hist = t.history(period=period)
        if len(hist) < 2:
            hist = t.history(period="5d")
        if len(hist) < 2:
            return None
        today_close = hist['Close'].iloc[-1]
        prev_close = hist['Close'].iloc[-2]
        change = today_close - prev_close
        pct = (change / prev_close) * 100
        return {"name": name, "price": today_close, "change": change, "pct": pct}
    except Exception as e:
        print(f"  [WARN] {name}({ticker}) 수집 실패: {e}", file=sys.stderr)
        return None


def format_quote(q, decimals=2, unit=""):
    if q is None:
        return None
    sign = "+" if q["change"] >= 0 else ""
    return f"- {q['name']}: {q['price']:,.{decimals}f}{unit} ({sign}{q['change']:,.{decimals}f}, {sign}{q['pct']:.2f}%)"


# ─── 티커 목록 ──────────────────────────────────────────

US_INDICES = [
    ("^DJI",    "DOW"),
    ("^GSPC",   "S&P500"),
    ("^IXIC",   "NASDAQ"),
    ("^RUT",    "러셀2000"),
    ("^SOX",    "필라델피아 반도체"),
    ("^VIX",    "VIX (공포지수)"),
]

EU_INDICES = [
    ("^STOXX50E", "유로스톡스50"),
    ("^FTSE",     "영국 FTSE100"),
    ("^GDAXI",    "독일 DAX"),
    ("^FCHI",     "프랑스 CAC40"),
]

ASIA_INDICES = [
    ("^N225",     "니케이225"),
    ("^HSI",      "항셍지수"),
    ("000001.SS", "상해종합"),
    ("^KS11",     "코스피"),
    ("^KQ11",     "코스닥"),
]

FUTURES = [
    ("ES=F",   "S&P500 선물"),
    ("NQ=F",   "나스닥 선물"),
    ("YM=F",   "다우 선물"),
]

FX = [
    ("DX-Y.NYB",  "달러인덱스"),
    ("EURUSD=X",  "유로/달러"),
    ("JPY=X",     "달러/엔"),
    ("KRW=X",     "달러/원"),
    ("CNY=X",     "달러/위안"),
]

BONDS = [
    ("^IRX",   "미 3개월물"),
    ("^FVX",   "미 5년물"),
    ("^TNX",   "미 10년물"),
    ("^TYX",   "미 30년물"),
]

ENERGY = [
    ("CL=F",   "WTI 원유"),
    ("BZ=F",   "브렌트유"),
    ("NG=F",   "천연가스"),
]

METALS = [
    ("GC=F",   "금"),
    ("SI=F",   "은"),
    ("HG=F",   "구리"),
]

AGRICULTURE = [
    ("ZC=F",   "옥수수"),
    ("ZW=F",   "밀"),
    ("ZS=F",   "대두"),
]

CRYPTO = [
    ("BTC-USD",  "비트코인"),
    ("ETH-USD",  "이더리움"),
    ("SOL-USD",  "솔라나"),
]


def collect_section(title, tickers, decimals=2, unit=""):
    """섹션별 데이터 수집 및 포맷팅."""
    print(f"  수집 중: {title}...")
    lines = [f"\n★ {title}"]
    for ticker, name in tickers:
        q = fetch_quote(ticker, name)
        formatted = format_quote(q, decimals, unit)
        if formatted:
            lines.append(formatted)
        else:
            lines.append(f"- {name}: 데이터 없음")
    return "\n".join(lines)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 2. 뉴스/시황 크롤링 (링크 포함)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# ─── 날짜 파싱 헬퍼 ──────────────────────────────────────

from email.utils import parsedate_to_datetime
import re

def parse_pub_date(date_str):
    """RSS pubDate 또는 다양한 날짜 형식을 파싱한다. 실패 시 None."""
    if not date_str:
        return None
    try:
        # RFC 2822 형식 (RSS 표준: "Mon, 07 Mar 2026 12:00:00 GMT")
        return parsedate_to_datetime(date_str).replace(tzinfo=None)
    except Exception:
        pass
    # 한국 뉴스 사이트 형식들
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y.%m.%d %H:%M",
                "%Y.%m.%d", "%Y-%m-%d", "%m.%d", "%m/%d"):
        try:
            dt = datetime.strptime(date_str.strip(), fmt)
            # 연도가 없는 형식이면 올해로 가정
            if dt.year == 1900:
                dt = dt.replace(year=_now.year)
            return dt
        except ValueError:
            continue
    return None


def is_after_cutoff(date_str):
    """날짜 문자열이 CUTOFF_DT 이후인지 확인. 파싱 실패 시 True(포함)."""
    dt = parse_pub_date(date_str)
    if dt is None:
        return True  # 날짜 파싱 실패 시 안전하게 포함
    return dt >= CUTOFF_DT


# ─── RSS 기반 크롤링 (CNBC, MarketWatch, Investing.com) ──

def crawl_rss(feed_url, source_name, max_items=10):
    """RSS 피드에서 기사 제목+링크를 수집한다. pubDate 기반 필터링 + 신규/기존 태깅."""
    print(f"  수집 중: {source_name} (RSS)...")
    results = []
    skipped_date = 0
    try:
        resp = requests.get(feed_url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.text, 'xml')
        for item in soup.select("item")[:max_items * 3]:
            title_el = item.select_one("title")
            link_el = item.select_one("link")
            if title_el and link_el:
                title = title_el.get_text(strip=True)
                link = link_el.get_text(strip=True)
                if not link:
                    link = link_el.next_sibling
                    if link:
                        link = str(link).strip()
                if not (title and link):
                    continue

                # 날짜 필터링: pubDate가 컷오프 이전이면 스킵
                pub_date_el = item.select_one("pubDate")
                pub_date_str = pub_date_el.get_text(strip=True) if pub_date_el else ""
                if pub_date_str and not is_after_cutoff(pub_date_str):
                    skipped_date += 1
                    continue

                is_new = check_url(link)
                results.append({"title": title[:100], "url": link, "is_new": is_new})
                if len(results) >= max_items:
                    break
    except Exception as e:
        print(f"  [WARN] {source_name} RSS 크롤링 실패: {e}", file=sys.stderr)
    new_count = sum(1 for r in results if r.get("is_new"))
    print(f"    → {source_name}: {len(results)}건 ({new_count}건 신규, {skipped_date}건 날짜필터)")
    return results


def crawl_cnbc():
    """CNBC World Markets RSS"""
    return crawl_rss(
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
        "CNBC World Markets",
        max_items=int(10 * NEWS_MULTIPLIER)
    )


def crawl_marketwatch():
    """MarketWatch Top Stories RSS"""
    return crawl_rss(
        "https://feeds.marketwatch.com/marketwatch/topstories/",
        "MarketWatch",
        max_items=int(10 * NEWS_MULTIPLIER)
    )


def crawl_investing_news():
    """Investing.com 한국어 뉴스 RSS"""
    return crawl_rss(
        "https://kr.investing.com/rss/news.rss",
        "Investing.com 뉴스",
        max_items=int(10 * NEWS_MULTIPLIER)
    )


# ─── 연합인포맥스 오늘의 마켓뷰 ─────────────────────────

def crawl_einfomax_marketview():
    """연합인포맥스 '오늘의 마켓뷰'에서 기사 제목+링크를 수집한다."""
    print("  수집 중: 연합인포맥스 오늘의 마켓뷰...")
    results = []
    max_items = int(15 * NEWS_MULTIPLIER)
    try:
        url = f"{EINFOMAX_BASE}/index.html?editcode=MAIN_35"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.encoding = 'utf-8'
        soup = BeautifulSoup(resp.text, 'html.parser')

        seen = set()
        for a in soup.select("a[href*='articleView.html']"):
            href = a.get("href", "")
            text = a.get_text(strip=True)

            if not text or len(text) < 8 or text.startswith("#"):
                continue
            if href in seen:
                continue
            seen.add(href)

            if href.startswith("/"):
                full_url = f"{EINFOMAX_BASE}{href}"
            elif href.startswith("http"):
                full_url = href
            else:
                full_url = f"{EINFOMAX_BASE}/{href}"

            is_new = check_url(full_url)

            headline = text.split("\n")[0].strip()
            if len(headline) > 80:
                headline = headline[:80] + "…"

            results.append({"title": headline, "url": full_url, "is_new": is_new})
            if len(results) >= max_items:
                break
    except Exception as e:
        print(f"  [WARN] 연합인포맥스 크롤링 실패: {e}", file=sys.stderr)
    new_count = sum(1 for r in results if r.get("is_new"))
    print(f"    → 연합인포맥스: {len(results)}건 ({new_count}건 신규)")
    return results


def crawl_einfomax_latest():
    """연합인포맥스 최신 기사 목록을 수집한다."""
    print("  수집 중: 연합인포맥스 최신기사...")
    results = []
    max_items = int(15 * NEWS_MULTIPLIER)
    try:
        url = f"{EINFOMAX_BASE}/news/articleList.html?view_type=sm"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.encoding = 'utf-8'
        soup = BeautifulSoup(resp.text, 'html.parser')

        seen = set()
        for a in soup.select("a[href*='articleView.html']"):
            href = a.get("href", "")
            text = a.get_text(strip=True)

            if not text or len(text) < 8 or text.startswith("#"):
                continue
            if href in seen:
                continue
            seen.add(href)

            if href.startswith("/"):
                full_url = f"{EINFOMAX_BASE}{href}"
            elif href.startswith("http"):
                full_url = href
            else:
                full_url = f"{EINFOMAX_BASE}/{href}"

            is_new = check_url(full_url)

            headline = text.split("\n")[0].strip()
            if len(headline) > 80:
                headline = headline[:80] + "…"

            results.append({"title": headline, "url": full_url, "is_new": is_new})
            if len(results) >= max_items:
                break
    except Exception as e:
        print(f"  [WARN] 연합인포맥스 최신기사 크롤링 실패: {e}", file=sys.stderr)
    new_count = sum(1 for r in results if r.get("is_new"))
    print(f"    → 연합인포맥스 최신기사: {len(results)}건 ({new_count}건 신규)")
    return results

# ─── 이데일리 마켓in ─────────────────────────────────────

def crawl_edaily_marketin():
    """이데일리 마켓in에서 주요 뉴스+링크를 수집한다."""
    print("  수집 중: 이데일리 마켓in...")
    results = []
    max_items = int(10 * NEWS_MULTIPLIER)
    try:
        url = "https://marketin.edaily.co.kr/"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.text, 'html.parser')

        seen = set()
        for a in soup.select("a[href*='News/Read']"):
            href = a.get("href", "")
            text = a.get_text(strip=True)

            if not text or len(text) < 10 or href in seen:
                continue
            seen.add(href)

            full_url = href if href.startswith("http") else f"https://marketin.edaily.co.kr{href}"
            is_new = check_url(full_url)

            headline = text.split("\n")[0].strip()
            if len(headline) > 80:
                headline = headline[:80] + "…"

            results.append({"title": headline, "url": full_url, "is_new": is_new})
            if len(results) >= max_items:
                break
    except Exception as e:
        print(f"  [WARN] 이데일리 마켓in 크롤링 실패: {e}", file=sys.stderr)
    new_count = sum(1 for r in results if r.get("is_new"))
    print(f"    → 이데일리: {len(results)}건 ({new_count}건 신규)")
    return results


# ─── 한경 글로벌마켓 ─────────────────────────────────────

def crawl_hankyung_global():
    """한경 글로벌마켓 주요 뉴스+링크를 수집한다."""
    print("  수집 중: 한경 글로벌마켓...")
    results = []
    max_items = int(10 * NEWS_MULTIPLIER)
    try:
        url = "https://www.hankyung.com/globalmarket/news"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        soup = BeautifulSoup(resp.text, 'html.parser')

        seen = set()
        for a in soup.select("a[href*='/article/']"):
            href = a.get("href", "")
            text = a.get_text(strip=True)
            if text and len(text) > 10 and href not in seen:
                seen.add(href)
                full_url = href if href.startswith("http") else f"https://www.hankyung.com{href}"
                is_new = check_url(full_url)

                results.append({"title": text[:80], "url": full_url, "is_new": is_new})
                if len(results) >= max_items:
                    break
    except Exception as e:
        print(f"  [WARN] 한경 글로벌마켓 크롤링 실패: {e}", file=sys.stderr)
    new_count = sum(1 for r in results if r.get("is_new"))
    print(f"    → 한경: {len(results)}건 ({new_count}건 신규)")
    return results


# ─── 네이버 증권 리서치 (리포트 + PDF) ───────────────────

def crawl_naver_research():
    """네이버 증권 리서치에서 모닝브리핑 + PDF 링크를 수집한다. 날짜 필터링 + 신규/기존 태깅."""
    print("  수집 중: 네이버 증권 리서치...")
    results = []
    skipped_date = 0
    try:
        url = f"{NAVER_RESEARCH_BASE}/market_info_list.naver"
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.encoding = 'euc-kr'
        soup = BeautifulSoup(resp.text, 'html.parser')

        rows = soup.select("table.type_1 tr")
        for row in rows[:int(15 * NEWS_MULTIPLIER)]:
            cols = row.select("td")
            if len(cols) < 3:
                continue
            title_tag = cols[0].select_one("a[href]")
            if not title_tag:
                continue
            title = title_tag.get_text(strip=True)
            if not title:
                continue

            href = title_tag.get("href", "")
            page_url = f"{NAVER_RESEARCH_BASE}/{href}" if href else ""
            company = cols[1].get_text(strip=True) if len(cols) > 1 else ""
            date = cols[2].get_text(strip=True) if len(cols) > 2 else ""

            # 날짜 필터링 (네이버 리서치는 "YY.MM.DD" 형식)
            if date and not is_after_cutoff(date):
                skipped_date += 1
                continue

            is_new = check_url(page_url) if page_url else True

            pdf_tag = row.select_one("a[href*='.pdf']")
            pdf_url = pdf_tag.get("href", "") if pdf_tag else ""

            results.append({
                "title": title, "company": company, "date": date,
                "page_url": page_url, "pdf_url": pdf_url, "pdf_path": "",
                "is_new": is_new
            })
    except Exception as e:
        print(f"  [WARN] 네이버 리서치 크롤링 실패: {e}", file=sys.stderr)
    new_count = sum(1 for r in results if r.get("is_new"))
    print(f"    → 네이버 리서치: {len(results)}건 ({new_count}건 신규, {skipped_date}건 날짜필터)")
    return results


def download_pdfs(naver_results):
    """증권사 리포트 PDF를 다운로드한다."""
    pdfs_to_download = [r for r in naver_results if r["pdf_url"]]
    if not pdfs_to_download:
        return

    os.makedirs(PDF_DIR, exist_ok=True)
    print(f"  PDF 다운로드 중 → {PDF_DIR}")

    for r in pdfs_to_download:
        try:
            safe_title = r["title"].replace("/", "_").replace("\\", "_")[:50]
            safe_company = r["company"].replace("/", "_")
            filename = f"[{safe_company}] {safe_title}.pdf"
            filepath = os.path.join(PDF_DIR, filename)

            # 이미 다운로드된 PDF는 스킵
            if os.path.exists(filepath):
                r["pdf_path"] = filepath
                print(f"    ⏭ {filename} (이미 다운로드됨)")
                continue

            resp = requests.get(r["pdf_url"], headers=HEADERS, timeout=30)
            if resp.status_code == 200 and len(resp.content) > 1000:
                with open(filepath, 'wb') as f:
                    f.write(resp.content)
                r["pdf_path"] = filepath
                print(f"    ✓ {filename} ({len(resp.content)//1024}KB)")
            else:
                print(f"    ✗ {filename} (다운로드 실패)", file=sys.stderr)
        except Exception as e:
            print(f"    ✗ PDF 다운로드 실패: {e}", file=sys.stderr)


# ─── Investing.com 경제 캘린더 ───────────────────────────

def crawl_investing_calendar():
    """Investing.com 경제 캘린더에서 주요 이벤트를 수집한다."""
    print("  수집 중: 경제 캘린더...")
    events = []
    try:
        url = "https://kr.investing.com/economic-calendar/"
        h = {**HEADERS, "Accept-Language": "ko-KR,ko;q=0.9"}
        resp = requests.get(url, headers=h, timeout=10)
        soup = BeautifulSoup(resp.text, 'html.parser')

        rows = soup.select("tr.js-event-item")
        for row in rows[:int(15 * NEWS_MULTIPLIER)]:
            time_el = row.select_one("td.time")
            event_el = row.select_one("td.event a")
            stars = row.select("i.grayFullBullishIcon")
            if event_el:
                importance = len(stars)
                if importance >= 2:
                    time_text = time_el.get_text(strip=True) if time_el else ""
                    event_text = event_el.get_text(strip=True)
                    star_str = "★" * importance
                    events.append(f"  {star_str} [{time_text}] {event_text}")
    except Exception as e:
        print(f"  [WARN] 경제 캘린더 크롤링 실패: {e}", file=sys.stderr)
    return events


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 3. 출력 포맷팅 헬퍼
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def format_link_section(title, results, show_source=False):
    """링크가 포함된 뉴스 섹션을 포맷팅한다. 신규/기존 구분선 포함."""
    if not results:
        return ""
    new_items = [r for r in results if r.get("is_new", True)]
    old_items = [r for r in results if not r.get("is_new", True)]

    lines = [f"\n▣ {title}"]
    if new_items:
        for r in new_items:
            lines.append(f"  ▶ {r['title']}")
            lines.append(f"    {r['url']}")
    if old_items:
        lines.append(f"  ─── 이전 수집 ({len(old_items)}건) ───")
        for r in old_items:
            lines.append(f"  ▷ {r['title']}")
            lines.append(f"    {r['url']}")
    return "\n".join(lines)


def format_naver_section(results):
    """네이버 증권 리서치 섹션을 포맷팅한다 (PDF 링크 포함). 신규/기존 구분선 포함."""
    if not results:
        return ""
    new_items = [r for r in results if r.get("is_new", True)]
    old_items = [r for r in results if not r.get("is_new", True)]

    def _fmt_item(r, marker="▶"):
        item_lines = []
        item_lines.append(f"  {marker} [{r['company']}] {r['title']}")
        if r.get("page_url"):
            item_lines.append(f"    웹: {r['page_url']}")
        if r.get("pdf_url"):
            item_lines.append(f"    PDF: {r['pdf_url']}")
        if r.get("pdf_path"):
            item_lines.append(f"    로컬: {r['pdf_path']}")
        return item_lines

    lines = ["\n▣ 증권사 모닝브리핑 (네이버 리서치)"]
    for r in new_items:
        lines.extend(_fmt_item(r, "▶"))
    if old_items:
        lines.append(f"  ─── 이전 수집 ({len(old_items)}건) ───")
        for r in old_items:
            lines.extend(_fmt_item(r, "▷"))
    return "\n".join(lines)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 4. Discord 웹훅 전송
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def send_discord(payload, files=None):
    """Discord 웹훅으로 메시지를 전송한다. Rate limit 대응 포함.
    files: list of (filename, filepath) 튜플. 파일 첨부 시 사용.
    """
    try:
        if files:
            multipart_files = {}
            for i, (fname, fpath) in enumerate(files):
                multipart_files[f"file{i}"] = (fname, open(fpath, "rb"))
            data = {}
            if "content" in payload:
                data["payload_json"] = json.dumps(payload)
            elif "embeds" in payload:
                data["payload_json"] = json.dumps(payload)
            resp = requests.post(DISCORD_WEBHOOK_URL, data=data, files=multipart_files, timeout=30)
            for f in multipart_files.values():
                f[1].close()
        else:
            resp = requests.post(
                DISCORD_WEBHOOK_URL,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )

        if resp.status_code == 429:
            retry_after = resp.json().get("retry_after", 1)
            print(f"    [Discord] Rate limited, {retry_after}s 대기...")
            time.sleep(retry_after + 0.5)
            if files:
                multipart_files = {}
                for i, (fname, fpath) in enumerate(files):
                    multipart_files[f"file{i}"] = (fname, open(fpath, "rb"))
                resp = requests.post(DISCORD_WEBHOOK_URL, data=data, files=multipart_files, timeout=30)
                for f in multipart_files.values():
                    f[1].close()
            else:
                resp = requests.post(DISCORD_WEBHOOK_URL, json=payload,
                                     headers={"Content-Type": "application/json"}, timeout=10)

        if resp.status_code not in (200, 204):
            print(f"    [Discord] 전송 실패: {resp.status_code} {resp.text[:200]}", file=sys.stderr)
            return False
        time.sleep(0.5)
        return True
    except Exception as e:
        print(f"    [Discord] 전송 오류: {e}", file=sys.stderr)
        return False


def format_quote_emoji(q):
    """시세 변동에 따라 이모지를 붙인다."""
    if q is None:
        return ""
    if q["pct"] >= 2:
        return "🔴🔺"
    elif q["pct"] >= 0.5:
        return "🔺"
    elif q["pct"] > 0:
        return "▲"
    elif q["pct"] <= -2:
        return "🔵🔻"
    elif q["pct"] <= -0.5:
        return "🔻"
    else:
        return "▼"


def send_discord_briefing(collected_data):
    """수집된 데이터를 Discord 3개 메시지로 전송한다.
    1) 주요지수 + 환율·금리·원자재 (Embed 1개)
    2) NotebookLM URL 리스트 (신규/이전 구분)
    3) 전체 txt 파일 첨부
    """
    now = datetime.now()
    print("\n  Discord 웹훅 전송 중...")

    quotes = collected_data["quotes"]
    naver = collected_data["naver"]

    # ─── 메시지 1: 주요지수 + 환율·금리·원자재 ─────────────
    def _q(q_dict, dec=2, unit=""):
        if not q_dict:
            return None
        sign = "+" if q_dict["pct"] >= 0 else ""
        emoji = format_quote_emoji(q_dict)
        return f"{emoji} **{q_dict['name']}** {q_dict['price']:,.{dec}f}{unit} ({sign}{q_dict['pct']:.2f}%)"

    def _join(q_list, dec=2, unit=""):
        lines = [_q(q, dec, unit) for q in q_list if q]
        return "\n".join(l for l in lines if l) or "없음"

    if IS_MONDAY:
        title_str = f"☆ 오전시황 ({now.strftime('%y.%m.%d')}) — 🗓️ 주말 종합"
    else:
        title_str = f"☆ 오전시황 ({now.strftime('%y.%m.%d')})"

    embed_market = {
        "embeds": [{
            "title": f"📊 {title_str}",
            "color": 0x2F3136,
            "fields": [
                {"name": "🇺🇸 미국", "value": _join(quotes.get("us", [])), "inline": False},
                {"name": "📈 야간선물", "value": _join(quotes.get("futures", [])), "inline": False},
                {"name": "🇪🇺 유럽", "value": _join(quotes.get("eu", [])), "inline": True},
                {"name": "🌏 아시아", "value": _join(quotes.get("asia", [])), "inline": True},
                {"name": "\u200b", "value": "\u200b", "inline": False},
                {"name": "💵 환율", "value": _join(quotes.get("fx", []), 4), "inline": True},
                {"name": "📉 국채금리", "value": _join(quotes.get("bonds", []), 4, "%"), "inline": True},
                {"name": "\u200b", "value": "\u200b", "inline": False},
                {"name": "🛢️ 에너지", "value": _join(quotes.get("energy", [])), "inline": True},
                {"name": "🥇 귀금속", "value": _join(quotes.get("metals", [])), "inline": True},
                {"name": "\u200b", "value": "\u200b", "inline": False},
                {"name": "🌾 농산물", "value": _join(quotes.get("agriculture", [])), "inline": True},
                {"name": "₿ 암호화폐", "value": _join(quotes.get("crypto", [])), "inline": True},
            ],
            "footer": {"text": f"수집 시각: {now.strftime('%Y-%m-%d %H:%M:%S')}"}
        }]
    }
    send_discord(embed_market)

    # ─── 메시지 2: NotebookLM URL 리스트 (신규/이전 구분) ──
    NOTEBOOKLM_EXCLUDE = {"CNBC", "MarketWatch"}
    all_news_sources = [
        ("연합인포맥스", collected_data["einfomax"]),
        ("이데일리", collected_data["edaily"]),
        ("한경", collected_data["hankyung"]),
        ("CNBC", collected_data["cnbc"]),
        ("MarketWatch", collected_data["mw"]),
        ("Investing.com", collected_data["inv_news"]),
    ]

    new_urls = []
    old_urls = []
    for source_name, items in all_news_sources:
        if source_name in NOTEBOOKLM_EXCLUDE:
            continue
        for r in items:
            if r.get("is_new", True):
                new_urls.append(r["url"])
            else:
                old_urls.append(r["url"])
    if naver:
        for r in naver:
            if r.get("pdf_url"):
                if r.get("is_new", True):
                    new_urls.append(r["pdf_url"])
                else:
                    old_urls.append(r["pdf_url"])

    # Discord 메시지 2000자 제한 대응 + 코드블록으로 OG 미리보기 차단
    def _send_url_block(header_text, urls, chunk_size=12):
        """URL 목록을 ```코드블록```으로 감싸서 전송. 2000자 넘으면 분할."""
        if not urls:
            send_discord({"content": f"{header_text}\n없음"})
            return
        code_block = "```\n" + "\n".join(urls) + "\n```"
        msg = f"{header_text}\n{code_block}"
        if len(msg) <= 2000:
            send_discord({"content": msg})
        else:
            for i in range(0, len(urls), chunk_size):
                chunk = urls[i:i+chunk_size]
                block = "```\n" + "\n".join(chunk) + "\n```"
                label = header_text if i == 0 else ""
                send_discord({"content": f"{label}\n{block}" if label else block})

    _send_url_block(f"## 📋 NotebookLM 소스 URL\n**🆕 신규 ({len(new_urls)}건)**", new_urls)
    if old_urls:
        _send_url_block(f"**📁 이전 수집 ({len(old_urls)}건)**", old_urls)

    # ─── 메시지 3: 전체 txt 파일 첨부 ─────────────────────
    total = sum(len(items) for _, items in all_news_sources)
    pdf_count = sum(1 for r in naver if r.get("pdf_url"))
    new_count = len(new_urls)

    txt_path = collected_data.get("output_file", "")
    if txt_path and os.path.exists(txt_path):
        txt_filename = os.path.basename(txt_path)
        send_discord(
            {"content": f"✅ **수집 완료** | 뉴스 {total}건 (신규 {new_count}건) · 리포트 PDF {pdf_count}건\n"
                        f"📎 전체 시황 파일"},
            files=[(txt_filename, txt_path)]
        )
    else:
        send_discord({
            "content": f"✅ **수집 완료** | 뉴스 {total}건 (신규 {new_count}건) · 리포트 PDF {pdf_count}건"
        })

    print("  Discord 전송 완료!")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# 5. 메인 실행
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def main():
    now = datetime.now()
    print(f"=== 시황 데이터 수집 시작: {now.strftime('%Y-%m-%d %H:%M:%S')} ===\n")

    sections = []

    # ─── 헤더 ────────────────────────────────────────────
    if IS_MONDAY:
        # 월요일: 금요일~일요일 주말 뉴스 포함 표시
        fri = now - timedelta(days=3)
        weekend_range = f"{fri.strftime('%m.%d')}(금)~{now.strftime('%m.%d')}(월)"
        header = f"""{'='*60}
☆ 오전시황 ({now.strftime('%y.%m.%d')}) — 주말 종합
{'='*60}
수집 시각: {now.strftime('%Y-%m-%d %H:%M:%S')}
※ 월요일 확장판: {weekend_range} 주말 동안의 주요 소식을 포함합니다.
  (뉴스 수집량 {NEWS_MULTIPLIER:.1f}배 확대)
"""
    else:
        header = f"""{'='*60}
☆ 오전시황 ({now.strftime('%y.%m.%d')})
{'='*60}
수집 시각: {now.strftime('%Y-%m-%d %H:%M:%S')}
"""
    sections.append(header)

    # ─── PART 1: 시세 데이터 ─────────────────────────────
    quote_data = {}

    print("  수집 중: 시세 데이터...")
    quote_data["us"] = [fetch_quote(t, n) for t, n in US_INDICES]
    quote_data["eu"] = [fetch_quote(t, n) for t, n in EU_INDICES]
    quote_data["asia"] = [fetch_quote(t, n) for t, n in ASIA_INDICES]
    quote_data["futures"] = [fetch_quote(t, n) for t, n in FUTURES]
    quote_data["fx"] = [fetch_quote(t, n) for t, n in FX]
    quote_data["bonds"] = [fetch_quote(t, n) for t, n in BONDS]
    quote_data["energy"] = [fetch_quote(t, n) for t, n in ENERGY]
    quote_data["metals"] = [fetch_quote(t, n) for t, n in METALS]
    quote_data["agriculture"] = [fetch_quote(t, n) for t, n in AGRICULTURE]
    quote_data["crypto"] = [fetch_quote(t, n) for t, n in CRYPTO]

    def _fmt_section(title, q_list, decimals=2, unit=""):
        lines = [f"\n★ {title}"]
        for q in q_list:
            f = format_quote(q, decimals, unit)
            lines.append(f if f else f"- 데이터 없음")
        return "\n".join(lines)

    sections.append(_fmt_section("미국 주요 지수", quote_data["us"]))
    sections.append(_fmt_section("유럽 주요 지수", quote_data["eu"]))
    sections.append(_fmt_section("아시아 주요 지수", quote_data["asia"]))
    sections.append(_fmt_section("선물 (야간)", quote_data["futures"]))
    sections.append(_fmt_section("환율", quote_data["fx"], 4))
    sections.append(_fmt_section("미국 국채금리", quote_data["bonds"], 4, "%"))
    sections.append(_fmt_section("원유 & 에너지", quote_data["energy"]))
    sections.append(_fmt_section("귀금속 & 산업금속", quote_data["metals"]))
    sections.append(_fmt_section("농산물", quote_data["agriculture"]))
    sections.append(_fmt_section("암호화폐", quote_data["crypto"]))

    # ─── PART 2: 뉴스 & 리서치 (링크 포함) ───────────────
    sections.append(f"\n{'='*60}")
    sections.append("★ 시황 뉴스 & 리서치 (NotebookLM 소스용 링크 포함)")
    sections.append(f"{'='*60}")

    einfomax_mv = crawl_einfomax_marketview()
    einfomax_latest = crawl_einfomax_latest()
    einfomax = einfomax_mv + einfomax_latest
    sections.append(format_link_section("연합인포맥스 오늘의 마켓뷰", einfomax_mv))
    sections.append(format_link_section("연합인포맥스 최신기사", einfomax_latest))

    edaily = crawl_edaily_marketin()
    sections.append(format_link_section("이데일리 마켓in", edaily))

    hankyung = crawl_hankyung_global()
    sections.append(format_link_section("한경 글로벌마켓", hankyung))

    naver = crawl_naver_research()
    if naver:
        download_pdfs(naver)
        sections.append(format_naver_section(naver))

    sections.append(f"\n{'-'*40}")
    sections.append("  [글로벌 뉴스 소스]")
    sections.append(f"{'-'*40}")

    cnbc = crawl_cnbc()
    sections.append(format_link_section("CNBC World Markets", cnbc))

    mw = crawl_marketwatch()
    sections.append(format_link_section("MarketWatch Top Stories", mw))

    inv_news = crawl_investing_news()
    sections.append(format_link_section("Investing.com 뉴스", inv_news))

    # ─── PART 3: 경제 캘린더 ─────────────────────────────
    calendar_events = crawl_investing_calendar()
    if calendar_events:
        sections.append(f"\n{'='*60}")
        sections.append("★ 오늘의 주요 경제 이벤트 (Investing.com)")
        sections.append(f"{'='*60}")
        sections.append("\n".join(calendar_events))

    # ─── NotebookLM 붙여넣기용 URL 목록 ─────────────────
    # CNBC, MarketWatch는 페이월로 NotebookLM 소스 등록 불가 → 제외
    NOTEBOOKLM_EXCLUDE = {"CNBC", "MarketWatch"}
    all_sources = [
        ("연합인포맥스", einfomax),
        ("이데일리", edaily),
        ("한경", hankyung),
        ("CNBC", cnbc),
        ("MarketWatch", mw),
        ("Investing.com", inv_news),
    ]

    # 신규/기존 URL 분리 (도메인 구분 없이 한 덩어리로)
    new_urls_list = []
    old_urls_list = []
    for source_name, items in all_sources:
        if source_name in NOTEBOOKLM_EXCLUDE:
            continue
        for r in items:
            if r.get("is_new", True):
                new_urls_list.append(r['url'])
            else:
                old_urls_list.append(r['url'])
    if naver:
        for r in naver:
            if r.get("pdf_url"):
                if r.get("is_new", True):
                    new_urls_list.append(r['pdf_url'])
                else:
                    old_urls_list.append(r['pdf_url'])

    sections.append(f"\n{'='*60}")
    sections.append("★ NotebookLM 붙여넣기용 URL (아래 URL을 그대로 복사)")
    sections.append(f"{'='*60}")

    sections.append(f"\n[신규 {len(new_urls_list)}건]\n")
    if new_urls_list:
        for u in new_urls_list:
            sections.append(u)
    else:
        sections.append("(신규 소식 없음)")

    if old_urls_list:
        sections.append(f"\n[이전 수집 {len(old_urls_list)}건]\n")
        for u in old_urls_list:
            sections.append(u)

    sections.append(f"\n→ 총 {len(new_urls_list) + len(old_urls_list)}건")

    # ─── 파일 저장 ───────────────────────────────────────
    content = "\n".join(s for s in sections if s)

    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        f.write(content)

    print(f"\n=== 파일 저장 완료! ===")
    print(f"파일: {OUTPUT_FILE}")
    print(f"크기: {os.path.getsize(OUTPUT_FILE):,} bytes")
    if os.path.exists(PDF_DIR):
        pdf_count = len([f for f in os.listdir(PDF_DIR) if f.endswith('.pdf')])
        print(f"PDF: {PDF_DIR} ({pdf_count}개)")

    # ─── Discord 웹훅 전송 ───────────────────────────────
    if DISCORD_WEBHOOK_URL:
        collected_data = {
            "quotes": quote_data,
            "einfomax": einfomax,
            "edaily": edaily,
            "hankyung": hankyung,
            "naver": naver,
            "cnbc": cnbc,
            "mw": mw,
            "inv_news": inv_news,
            "calendar_events": calendar_events,
            "output_file": OUTPUT_FILE,
        }
        send_discord_briefing(collected_data)

    # ─── 캐시 저장 (중복 수집 방지용) ─────────────────────
    all_urls = CACHED_URLS | NEW_URLS
    save_cache(all_urls)
    print(f"  캐시 저장: {len(NEW_URLS)}건 신규, 총 {len(all_urls)}건 ({CACHE_FILE})")

    print(f"\n=== 모든 작업 완료! ===")
    return OUTPUT_FILE


if __name__ == "__main__":
    main()
