# Market Condition Generator (시황 자동 수집 및 포스팅 시스템)

매일 아침 다양한 소스의 시황 데이터를 자동으로 수집하여 종합하고, 이를 기반으로 시황 브리핑/슬라이드 자료를 생성하여 Discord 및 Threads에 자동 포스팅하는 Python 스크립트 모음입니다.

## 기능 (Features)

1. **시황 및 뉴스 자동 수집 (`morning_briefing.py`)**
   - **시세**: yfinance (미국/유럽/아시아 지수, 환율, 국채금리, 원자재, 암호화폐 등)
   - **주요 뉴스 크롤링 및 RSS 연동**:
     - 연합인포맥스 오늘의 마켓뷰, 최신 기사 (크롤링)
     - 이데일리 마켓in (크롤링)
     - 한경 글로벌마켓 (크롤링)
     - CNBC, MarketWatch, Investing.com (RSS 피드 자동 파싱)
   - **리포트 수집**: 네이버 증권 리서치 모닝브리핑 내 PDF 다운로드 지원
   - **경제 캘린더**: Investing.com 일정 파싱

2. **자동 업로드 및 포스팅 (Discord & Threads)**
   - **`discord_uploader.py`**: 생성/다운로드된 PDF를 썸네일(이미지)로 변환 후 Discord 웹훅으로 업로드
   - **`upload_to_discord_only.py`**: 특정 텍스트 및 로컬 이미지 폴더를 읽어 Discord에 일괄 전송
   - **`threads_poster.py`**: Threads API를 연동해 시황 요약과 함께 카드 슬라이드 뉴스/갤러리를 캐러셀 포맷으로 발행

3. **프롬프트 템플릿 제공 (`prompt/` 폴더)**
   - NotebookLM용 시황 분석/요약 슬라이드 템플릿 포함
   - 인포그래픽 제작 및 시장 흐름 해석용 시스템 프롬프트 가이드

## 사전 요구 사항 (Requirements)

- Python 3.8 이상 권장
- [yfinance](https://pypi.org/project/yfinance/), [beautifulsoup4](https://pypi.org/project/beautifulsoup4/), [requests](https://pypi.org/project/requests/), [python-dotenv](https://pypi.org/project/python-dotenv/), [PyMuPDF (fitz)](https://pypi.org/project/PyMuPDF/)
- API 연동을 위해 Discord Webhook URL 및 Meta Threads Access Token 필요

\`\`\`bash
pip install yfinance beautifulsoup4 requests python-dotenv PyMuPDF Pillow
\`\`\`

## 설치 및 설정 (Setup)

1. 레포지토리 복제:
   \`\`\`bash
   git clone https://github.com/tjdcks12/market-condition-generator.git
   cd market-condition-generator
   \`\`\`

2. 환경 변수 셋업:
   프로젝트 루트에서 \`.env.example\` 파일을 참고하여 \`.env\` 파일을 생성하세요.
   \`\`\`env
   DISCORD_WEBHOOK_URL="your_discord_webhook_url"
   THREADS_ACCESS_TOKEN="your_threads_access_token"
   \`\`\`

## 사용 방법 (Usage)

데이터 수집 및 디스코드 종합 포스팅:
\`\`\`bash
python3 morning_briefing.py
\`\`\`

생성된 PDF를 개별 이미지로 잘라 Discord에 전송:
\`\`\`bash
python3 discord_uploader.py 리포트_이름.pdf
\`\`\`

Threads 캐러셀 슬라이드 뉴스 포스팅:
\`\`\`bash
python3 threads_poster.py 분석슬라이드.pdf --text "오늘의 마켓 요약 📉📈"
\`\`\`

## 라이선스
MIT License (또는 소유자의 규정에 따름)
