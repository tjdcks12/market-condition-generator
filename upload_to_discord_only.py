import requests
import os
import sys
from dotenv import load_dotenv

load_dotenv()
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL")
IMG_DIR = "/tmp/_thread_images"

text = """트럼프가 시장 혼란을 진정시켰음 📉📈

최근 시장 변동성이 컸지만, 트럼프의 리더십으로 다시 안정을 찾는 분위기야.
관련 흐름과 포인트를 정리해봤어.

#시황 #미국증시 #트럼프 #투자 #오늘시황"""

print("텍스트 메시지 전송 중...")
resp = requests.post(DISCORD_WEBHOOK_URL, json={"content": text})
print(f"응답: {resp.status_code}")

images = sorted([f for f in os.listdir(IMG_DIR) if f.endswith(".png")])
for i, img in enumerate(images):
    img_path = os.path.join(IMG_DIR, img)
    print(f"이미지 전송 중: {img_path}")
    with open(img_path, "rb") as f:
        resp2 = requests.post(
            f"{DISCORD_WEBHOOK_URL}?wait=true",
            files={"file": (img, f, "image/png")},
            data={"content": f"📊 Slide {i+1}/{len(images)} (Threads 4:3 패딩 적용)"}
        )
    print(f"  응답: {resp2.status_code}")

print("모두 전송 완료!")
