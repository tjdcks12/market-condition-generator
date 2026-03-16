---
name: discord-uploader
description: PDF를 원본 비율 그대로 이미지로 변환해서 Discord에 업로드하는 스킬. "디스코드에 업로드해줘", "디코에 올려줘", "Discord 업로드" 등의 요청 시 트리거된다. Threads 포스팅과 달리 4:3 패딩 없이 원본 슬라이드 비율을 유지한다.
---

# Discord 이미지 업로드 스킬

## 트리거 조건
- 사용자가 "디스코드에 업로드해줘", "디코에 올려줘", "Discord 업로드" 등 요청할 때
- PDF 파일이 업로드/저장된 상태에서 Discord 관련 키워드가 있을 때

## 전체 흐름

1. **PDF 확인** — 작업 환경(Workspace) 내 구체적인 PDF 파일 경로 확인
2. **discord_uploader.py 실행** — `run_command` 도구를 사용하여 PDF→원본 이미지→Discord 웹훅 업로드 과정 실행

## Step 1: PDF 확인

현재 작업 환경에 있는 타겟 PDF 파일의 절대 경로 또 상대 경로를 파악한다.

## Step 2: 업로드 실행

Antigravity의 `run_command` 도구를 사용하여 아래와 같이 파이썬 스크립트를 실행한다. 워크스페이스 내의 스크립트 경로에 맞게 적절히 조절한다.

```bash
python3 discord_uploader.py "<PDF_PATH>"
```

## Threads 포스팅과의 차이점
- **패딩 없음**: 4:3 비율 변환 없이 원본 슬라이드 비율(16:9 등) 그대로 업로드
- **텍스트 불필요**: 포스팅 텍스트 생성 과정 없음
- **Discord만**: Threads API 호출 없이 Discord 웹훅만 사용

## 스크립트 위치
- `discord_uploader.py`: 현재 워크스페이스 내에 위치 (`./discord_uploader.py`)
- 선행 확인 패키지: `PyMuPDF` (`fitz`), `requests`
