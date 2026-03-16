#!/usr/bin/env python3
"""
PDF → 이미지 변환 → Discord CDN 호스팅 → Threads 캐러셀 포스팅
사용법:
  python3 threads_poster.py <pdf_path> [--text "포스팅 텍스트"]
  python3 threads_poster.py slides.pdf
  python3 threads_poster.py slides.pdf --text "3월 8일 시황 브리핑"

텍스트를 지정하지 않으면 PDF 내용 기반으로 자동 생성 (외부에서 주입).
"""

import fitz  # PyMuPDF
import requests
import json
import time
import sys
import os
import argparse
from datetime import datetime
from PIL import Image
from dotenv import load_dotenv

load_dotenv()

# ─── 설정 ───────────────────────────────────────────────
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")

THREADS_USER_ID = "26031518569843788"
THREADS_ACCESS_TOKEN = os.environ.get("THREADS_ACCESS_TOKEN")
THREADS_API_BASE = "https://graph.threads.net/v1.0"

# 이미지 변환 설정
DPI = 200  # 해상도 (200 DPI → 약 1654x2339px for A4)
IMAGE_FORMAT = "png"

# ─── Token 관리 ──────────────────────────────────────────
TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".threads_token.json")


def load_token():
    """저장된 토큰 정보를 로드한다."""
    if os.path.exists(TOKEN_FILE):
        try:
            with open(TOKEN_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    # 초기 토큰 저장
    token_data = {
        "access_token": THREADS_ACCESS_TOKEN,
        "updated_at": datetime.now().isoformat(),
    }
    save_token(token_data)
    return token_data


def save_token(token_data):
    """토큰 정보를 파일에 저장한다."""
    with open(TOKEN_FILE, "w") as f:
        json.dump(token_data, f, indent=2)


def refresh_token_if_needed(token_data):
    """토큰 갱신이 필요하면 (45일 이상 경과) 자동 갱신한다."""
    updated = datetime.fromisoformat(token_data["updated_at"])
    days_since = (datetime.now() - updated).days
    if days_since < 45:
        return token_data["access_token"]

    print(f"  [Threads] 토큰 갱신 중 (마지막 갱신: {days_since}일 전)...")
    try:
        resp = requests.get(
            f"{THREADS_API_BASE}/refresh_access_token",
            params={
                "grant_type": "th_refresh_token",
                "access_token": token_data["access_token"],
            },
            timeout=15,
        )
        if resp.status_code == 200:
            new_token = resp.json().get("access_token")
            if new_token:
                token_data["access_token"] = new_token
                token_data["updated_at"] = datetime.now().isoformat()
                save_token(token_data)
                print("  [Threads] 토큰 갱신 완료")
                return new_token
        print(f"  [Threads] 토큰 갱신 실패: {resp.status_code} {resp.text[:200]}")
    except Exception as e:
        print(f"  [Threads] 토큰 갱신 에러: {e}")
    return token_data["access_token"]


def get_access_token():
    """유효한 액세스 토큰을 반환한다."""
    token_data = load_token()
    return refresh_token_if_needed(token_data)


# ─── PDF → 이미지 변환 ──────────────────────────────────
# Threads 썸네일 비율 설정: "1:1" (정사각형), "4:3" (가로형), "4:5" (세로형)
THREADS_ASPECT_RATIO = "4:3"
# 슬라이드 배경색 (여백 채우기용) — PDF 첫 페이지에서 자동 감지하거나 기본값 사용
DEFAULT_BG_COLOR = (245, 245, 245)  # 연한 회색 (#F5F5F5)


def _detect_bg_color(pix):
    """pixmap 모서리 픽셀들을 샘플링해서 배경색을 추정한다."""
    try:
        samples = pix.pixel(0, 0)[:3]  # 좌상단
        return tuple(samples)
    except Exception:
        return DEFAULT_BG_COLOR


def _add_padding_to_square(img_path, aspect_ratio="1:1", bg_color=None):
    """이미지에 여백을 추가해서 지정 비율로 변환한다.
    16:9 가로 슬라이드 → 1:1 정사각형 또는 4:5 세로형
    원본 슬라이드는 중앙에 배치, 상하 여백 추가.
    """
    img = Image.open(img_path)
    w, h = img.size

    if aspect_ratio == "4:5":
        target_h = int(w * 5 / 4)
    elif aspect_ratio == "4:3":
        target_h = int(w * 3 / 4)
    else:  # 1:1
        target_h = w

    if h >= target_h:
        # 이미 충분히 세로가 긴 경우 그대로 반환
        return

    # 배경색 결정
    if bg_color is None:
        bg_color = DEFAULT_BG_COLOR

    # 새 캔버스 생성 후 원본을 중앙 배치
    new_img = Image.new("RGB", (w, target_h), bg_color)
    y_offset = (target_h - h) // 2
    new_img.paste(img, (0, y_offset))
    new_img.save(img_path)
    img.close()
    new_img.close()


def pdf_to_images(pdf_path, output_dir=None):
    """PDF의 각 페이지를 PNG 이미지로 변환한다.
    Threads 썸네일 크롭 대응: 상하 여백을 추가해서 1:1 비율로 변환.
    Returns: list of image file paths
    """
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF 파일을 찾을 수 없습니다: {pdf_path}")

    if output_dir is None:
        output_dir = os.path.join("/tmp", "_thread_images")
    os.makedirs(output_dir, exist_ok=True)

    doc = fitz.open(pdf_path)
    image_paths = []
    bg_color = None
    print(f"  [PDF] {doc.page_count}페이지 변환 중 (비율: {THREADS_ASPECT_RATIO})...")

    for i, page in enumerate(doc):
        mat = fitz.Matrix(DPI / 72, DPI / 72)
        pix = page.get_pixmap(matrix=mat)

        # 첫 페이지에서 배경색 감지
        if i == 0:
            bg_color = _detect_bg_color(pix)
            print(f"    배경색 감지: RGB{bg_color}")

        img_path = os.path.join(output_dir, f"slide_{i+1:03d}.{IMAGE_FORMAT}")
        pix.save(img_path)

        # 여백 추가 (16:9 → 1:1 또는 4:5)
        _add_padding_to_square(img_path, THREADS_ASPECT_RATIO, bg_color)

        image_paths.append(img_path)
        print(f"    페이지 {i+1}/{doc.page_count} → {os.path.basename(img_path)}")

    doc.close()
    print(f"  [PDF] 변환 완료: {len(image_paths)}장 ({THREADS_ASPECT_RATIO} 패딩 적용)")
    return image_paths


# ─── Discord CDN 업로드 ─────────────────────────────────
def upload_to_discord_cdn(image_paths):
    """이미지들을 Discord 웹훅으로 전송하고 CDN URL을 획득한다.
    Returns: list of public CDN URLs
    """
    cdn_urls = []
    print(f"  [Discord] {len(image_paths)}장 업로드 중...")

    for i, img_path in enumerate(image_paths):
        fname = os.path.basename(img_path)
        with open(img_path, "rb") as f:
            # ?wait=true 로 응답에서 attachment URL 획득
            resp = requests.post(
                f"{DISCORD_WEBHOOK_URL}?wait=true",
                files={"file": (fname, f, "image/png")},
                data={"content": f"📊 Slide {i+1}/{len(image_paths)}"},
                timeout=30,
            )

        if resp.status_code == 200:
            data = resp.json()
            attachments = data.get("attachments", [])
            if attachments:
                url = attachments[0]["url"]
                cdn_urls.append(url)
                print(f"    [{i+1}/{len(image_paths)}] ✓ CDN URL 획득")
            else:
                print(f"    [{i+1}/{len(image_paths)}] ✗ attachment 없음")
        elif resp.status_code == 429:
            retry_after = resp.json().get("retry_after", 2)
            print(f"    Rate limited, {retry_after}s 대기...")
            time.sleep(retry_after + 0.5)
            # 재시도
            with open(img_path, "rb") as f:
                resp = requests.post(
                    f"{DISCORD_WEBHOOK_URL}?wait=true",
                    files={"file": (fname, f, "image/png")},
                    data={"content": f"📊 Slide {i+1}/{len(image_paths)}"},
                    timeout=30,
                )
            if resp.status_code == 200:
                url = resp.json().get("attachments", [{}])[0].get("url", "")
                if url:
                    cdn_urls.append(url)
                    print(f"    [{i+1}/{len(image_paths)}] ✓ CDN URL 획득 (재시도)")
        else:
            print(f"    [{i+1}/{len(image_paths)}] ✗ 실패: {resp.status_code}")

        time.sleep(0.6)  # rate limit 방지

    print(f"  [Discord] 업로드 완료: {len(cdn_urls)}/{len(image_paths)}장")
    return cdn_urls


# ─── Threads 캐러셀 포스팅 ───────────────────────────────
def post_threads_carousel(image_urls, text="", access_token=None):
    """Threads API로 캐러셀 이미지 포스팅을 한다.

    Flow:
    1. 각 이미지별 item container 생성
    2. 캐러셀 container 생성 (children = item IDs)
    3. 발행 (publish)

    Threads 캐러셀은 최대 20장, 최소 2장.
    1장이면 단일 이미지 포스팅으로 전환.
    """
    if access_token is None:
        access_token = get_access_token()

    if not image_urls:
        print("  [Threads] 이미지 URL이 없습니다.")
        return None

    # 20장 제한
    if len(image_urls) > 20:
        print(f"  [Threads] 최대 20장 제한 → {len(image_urls)}장 중 20장만 사용")
        image_urls = image_urls[:20]

    headers = {"Authorization": f"Bearer {access_token}"}

    # 단일 이미지 포스팅 (1장)
    if len(image_urls) == 1:
        print("  [Threads] 단일 이미지 포스팅...")
        resp = requests.post(
            f"{THREADS_API_BASE}/{THREADS_USER_ID}/threads",
            data={
                "media_type": "IMAGE",
                "image_url": image_urls[0],
                "text": text,
            },
            headers=headers,
            timeout=15,
        )
        if resp.status_code != 200:
            print(f"  [Threads] 컨테이너 생성 실패: {resp.status_code} {resp.text[:300]}")
            return None
        container_id = resp.json().get("id")
        time.sleep(3)
        return _publish_container(container_id, headers)

    # 캐러셀 포스팅 (2장 이상)
    print(f"  [Threads] 캐러셀 포스팅 ({len(image_urls)}장)...")

    # Step 1: 각 이미지 item container 생성
    item_ids = []
    for i, url in enumerate(image_urls):
        resp = requests.post(
            f"{THREADS_API_BASE}/{THREADS_USER_ID}/threads",
            data={
                "media_type": "IMAGE",
                "image_url": url,
                "is_carousel_item": "true",
            },
            headers=headers,
            timeout=15,
        )
        if resp.status_code == 200:
            item_id = resp.json().get("id")
            item_ids.append(item_id)
            print(f"    [{i+1}/{len(image_urls)}] ✓ item container: {item_id}")
        else:
            print(f"    [{i+1}/{len(image_urls)}] ✗ 실패: {resp.status_code} {resp.text[:200]}")
        time.sleep(0.5)

    if len(item_ids) < 2:
        print("  [Threads] 캐러셀에 최소 2개 아이템 필요. 단일 이미지로 전환...")
        if item_ids:
            # 단일 이미지로 재시도
            return post_threads_carousel(image_urls[:1], text, access_token)
        return None

    # Step 2: 캐러셀 container 생성
    print(f"  [Threads] 캐러셀 컨테이너 생성 ({len(item_ids)}개 아이템)...")
    resp = requests.post(
        f"{THREADS_API_BASE}/{THREADS_USER_ID}/threads",
        data={
            "media_type": "CAROUSEL",
            "children": ",".join(item_ids),
            "text": text,
        },
        headers=headers,
        timeout=15,
    )
    if resp.status_code != 200:
        print(f"  [Threads] 캐러셀 컨테이너 실패: {resp.status_code} {resp.text[:300]}")
        return None

    carousel_id = resp.json().get("id")
    print(f"  [Threads] 캐러셀 컨테이너: {carousel_id}")

    # Step 3: 미디어 처리 대기 후 발행
    time.sleep(5)  # 미디어 처리 대기
    return _publish_container(carousel_id, headers)


def _publish_container(container_id, headers):
    """컨테이너를 발행(Publish)한다. 상태 확인 후 발행."""
    # 상태 확인 (최대 30초 대기)
    for attempt in range(6):
        resp = requests.get(
            f"{THREADS_API_BASE}/{container_id}",
            params={"fields": "status"},
            headers=headers,
            timeout=10,
        )
        if resp.status_code == 200:
            status = resp.json().get("status")
            if status == "FINISHED":
                break
            elif status == "ERROR":
                error = resp.json().get("error_message", "알 수 없음")
                print(f"  [Threads] 미디어 처리 에러: {error}")
                return None
            print(f"    상태: {status} (대기 {attempt+1}/6)...")
        time.sleep(5)

    # 발행
    resp = requests.post(
        f"{THREADS_API_BASE}/{THREADS_USER_ID}/threads_publish",
        data={"creation_id": container_id},
        headers=headers,
        timeout=15,
    )
    if resp.status_code == 200:
        post_id = resp.json().get("id")
        print(f"  [Threads] ✅ 발행 성공! Post ID: {post_id}")
        return post_id
    else:
        print(f"  [Threads] 발행 실패: {resp.status_code} {resp.text[:300]}")
        return None


# ─── PDF 텍스트 추출 (LLM 텍스트 생성용) ──────────────────
def extract_pdf_text(pdf_path, max_chars=3000):
    """PDF에서 텍스트를 추출한다 (포스팅 텍스트 생성 컨텍스트용)."""
    doc = fitz.open(pdf_path)
    texts = []
    for page in doc:
        texts.append(page.get_text())
    doc.close()
    full_text = "\n".join(texts)
    if len(full_text) > max_chars:
        full_text = full_text[:max_chars] + "..."
    return full_text


# ─── 메인 실행 ──────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="PDF → Threads 캐러셀 포스팅")
    parser.add_argument("pdf_path", help="PDF 파일 경로")
    parser.add_argument("--text", "-t", default="", help="포스팅 텍스트 (없으면 자동 생성 필요)")
    parser.add_argument("--dry-run", action="store_true", help="실제 포스팅 없이 이미지 변환만")
    args = parser.parse_args()

    pdf_path = os.path.abspath(args.pdf_path)
    print(f"\n{'='*60}")
    print(f"  Threads 캐러셀 포스팅")
    print(f"  PDF: {os.path.basename(pdf_path)}")
    print(f"  시각: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"{'='*60}\n")

    # 1. PDF → 이미지
    image_paths = pdf_to_images(pdf_path)
    if not image_paths:
        print("❌ 이미지 변환 실패")
        sys.exit(1)

    if args.dry_run:
        print(f"\n🏁 [Dry Run] {len(image_paths)}장 변환 완료. 포스팅 건너뜀.")
        # 텍스트 추출 결과 출력
        text = extract_pdf_text(pdf_path)
        print(f"\n[PDF 텍스트 추출 (처음 500자)]:\n{text[:500]}")
        return

    # 2. Discord CDN 업로드
    cdn_urls = upload_to_discord_cdn(image_paths)
    if not cdn_urls:
        print("❌ Discord CDN 업로드 실패")
        sys.exit(1)

    # 3. Threads 포스팅
    post_text = args.text
    post_id = post_threads_carousel(cdn_urls, text=post_text)

    if post_id:
        print(f"\n✅ 완료! https://www.threads.net/@noti.a.i/post/{post_id}")
    else:
        print("\n❌ Threads 포스팅 실패")
        sys.exit(1)

    # 정리: 임시 이미지 삭제
    import shutil
    img_dir = os.path.dirname(image_paths[0])
    if "_thread_images" in img_dir:
        shutil.rmtree(img_dir, ignore_errors=True)
        print("  [정리] 임시 이미지 폴더 삭제 완료")


if __name__ == "__main__":
    main()
