#!/usr/bin/env python3
"""
PDF → 원본 이미지 변환 → Discord 웹훅 업로드 (패딩 없이 원본 비율 유지)

사용법:
  python3 discord_uploader.py <pdf_path>
  python3 discord_uploader.py slides.pdf --dpi 150
"""

import fitz  # PyMuPDF
import requests
import time
import sys
import os
import argparse
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# ─── 설정 ───────────────────────────────────────────────
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")

DPI = 200
IMAGE_FORMAT = "png"


# ─── PDF → 이미지 변환 (원본 비율, 패딩 없음) ─────────────
def pdf_to_images(pdf_path, output_dir=None, dpi=DPI):
    """PDF의 각 페이지를 PNG 이미지로 변환한다. (원본 비율 유지, 패딩 없음)"""
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF 파일을 찾을 수 없습니다: {pdf_path}")

    if output_dir is None:
        output_dir = os.path.join("/tmp", "_discord_images")
    os.makedirs(output_dir, exist_ok=True)

    doc = fitz.open(pdf_path)
    image_paths = []
    print(f"  [PDF] {doc.page_count}페이지 변환 중 (원본 비율, {dpi} DPI)...")

    for i, page in enumerate(doc):
        mat = fitz.Matrix(dpi / 72, dpi / 72)
        pix = page.get_pixmap(matrix=mat)
        img_path = os.path.join(output_dir, f"slide_{i+1:03d}.{IMAGE_FORMAT}")
        pix.save(img_path)
        image_paths.append(img_path)
        print(f"    페이지 {i+1}/{doc.page_count} → {os.path.basename(img_path)} ({pix.width}x{pix.height})")

    doc.close()
    print(f"  [PDF] 변환 완료: {len(image_paths)}장")
    return image_paths


# ─── Discord 웹훅 업로드 ─────────────────────────────────
def upload_to_discord(image_paths, pdf_name=""):
    """이미지들을 Discord 웹훅으로 전송한다."""
    print(f"  [Discord] {len(image_paths)}장 업로드 중...")
    success = 0
    fail = 0

    for i, img_path in enumerate(image_paths):
        fname = os.path.basename(img_path)
        label = f"📊 {pdf_name} - Slide {i+1}/{len(image_paths)}" if pdf_name else f"📊 Slide {i+1}/{len(image_paths)}"

        with open(img_path, "rb") as f:
            resp = requests.post(
                f"{DISCORD_WEBHOOK_URL}?wait=true",
                files={"file": (fname, f, "image/png")},
                data={"content": label},
                timeout=30,
            )

        if resp.status_code == 200:
            success += 1
            print(f"    [{i+1}/{len(image_paths)}] ✓ 업로드 완료")
        elif resp.status_code == 429:
            retry_after = resp.json().get("retry_after", 2)
            print(f"    Rate limited, {retry_after}s 대기...")
            time.sleep(retry_after + 0.5)
            # 재시도
            with open(img_path, "rb") as f:
                resp = requests.post(
                    f"{DISCORD_WEBHOOK_URL}?wait=true",
                    files={"file": (fname, f, "image/png")},
                    data={"content": label},
                    timeout=30,
                )
            if resp.status_code == 200:
                success += 1
                print(f"    [{i+1}/{len(image_paths)}] ✓ 업로드 완료 (재시도)")
            else:
                fail += 1
                print(f"    [{i+1}/{len(image_paths)}] ✗ 재시도 실패: {resp.status_code}")
        else:
            fail += 1
            print(f"    [{i+1}/{len(image_paths)}] ✗ 실패: {resp.status_code}")

        time.sleep(0.6)  # rate limit 방지

    print(f"  [Discord] 업로드 완료: {success}장 성공, {fail}장 실패")
    return success, fail


# ─── 메인 ──────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="PDF → Discord 이미지 업로드 (원본 비율)")
    parser.add_argument("pdf_path", help="PDF 파일 경로")
    parser.add_argument("--dpi", type=int, default=DPI, help=f"해상도 (기본: {DPI})")
    args = parser.parse_args()

    pdf_path = os.path.abspath(args.pdf_path)
    pdf_name = os.path.splitext(os.path.basename(pdf_path))[0]

    print(f"\n{'='*60}")
    print(f"  Discord 이미지 업로드")
    print(f"  PDF: {pdf_name}")
    print(f"  시각: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"{'='*60}\n")

    # 1. PDF → 이미지 (원본 비율)
    image_paths = pdf_to_images(pdf_path, dpi=args.dpi)
    if not image_paths:
        print("❌ 이미지 변환 실패")
        sys.exit(1)

    # 2. Discord 업로드
    success, fail = upload_to_discord(image_paths, pdf_name)

    if success > 0:
        print(f"\n✅ 완료! {success}장 Discord에 업로드됨")
    else:
        print("\n❌ 업로드 실패")
        sys.exit(1)

    # 정리: 임시 이미지 삭제
    import shutil
    img_dir = os.path.dirname(image_paths[0])
    if "_discord_images" in img_dir:
        shutil.rmtree(img_dir, ignore_errors=True)
        print("  [정리] 임시 이미지 폴더 삭제 완료")


if __name__ == "__main__":
    main()
