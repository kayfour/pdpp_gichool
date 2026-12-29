# PDPP — 수능 영어 기출 저문해력 맞춤 해설 & 오프라인 학습 플랫폼

수능 영어 기출 PDF에서 **공통 지시문·공통 지문·듣기 대본·개별 문항**을 시각적으로 크롭해 로컬 DB(`pdpp.db`)에 구조화하고, **중학교 1학년 수준의 문해력과 상식** 눈높이에 맞춘 AI 상세 해설을 생성·학습하는 Windows 로컬 웹 애플리케이션입니다.

* **현재 버전:** v1.0 (1차 프로토타입 완성)
* **대상 데이터:** 2027학년도 대학수학능력시험 영어 영역 (홀수형, 1~45번 전체 / 총 100점)
* **기술 스택:** Python 3.14, Flask, SQLite, PyMuPDF(`fitz`), Google Gemini API

---

## 주요 기능

1. **PDF 영역 분할 빌더 (`/builder`)**
   * 2단 레이아웃의 시험지 PDF에서 범위 지시문(`[31~34]`)과 개별 문항 위치를 자동 감지하고 드래그·리사이즈로 정밀 편집합니다.
   * 4가지 역할별 박스(`공통 지시문`, `공통 지문`, `듣기 대본`, `개별 문제`)를 지원하며, 여러 조각으로 나뉜 지문/대본은 세로로 자동 병합됩니다.
2. **정답지 연계 (`/answers`)**
   * 정답지 PDF 텍스트 자동 파싱(원문자 기준 매칭으로 배점 오인식 방지), 텍스트 일괄 붙여넣기, 표 단위 수동 수정을 지원합니다.
3. **문제 풀이 & 9단계 AI 상세 해설 (`/solve/<q_no>`)**
   * 1~45번 네비게이션, 배점 배지(2점/3점), 듣기 MP3 재생 및 대본 접이식 뷰어를 제공합니다.
   * AI 해설: ①문제 요약 & 기초 상식 ②단어장 ③표현 및 구문 ④전체 번역 ⑤문장별 풀이 ⑥구문별 끊어읽기 ⑦쉬운 번역 ⑧질문 해석 & 선택지 오답 함정 풀이 ⑨논리 흐름 / 정답 근거 / 실전 공식
   * 화면 하단에서 AI 해설 JSON 직접 수정 및 개별 문항 AI 재생성(`/rerun_ai`)이 가능합니다.

---

## 프로젝트 구조

| 파일 / 폴더 | 역할 |
| :--- | :--- |
| `app.py` | Flask 웹 서버, PDF 렌더링/크롭 API, DB 자동 연결, 정답 파싱, AI 재추론/수정 라우트 |
| `llm_client.py` | Google Gemini API 연동 (`gemini-3.5-flash-lite` 기본값), 9개 섹션 JSON 출력, 듣기 대본 분기 처리 |
| `batch_ai_all.py` | 미완료 문항(`ai_json IS NULL`) 대상 일괄 AI 추론 배치 스크립트 |
| `templates/` | `home.html`, `login.html`, `select.html`, `builder.html`, `answers.html`, `solve.html` |
| `setup.bat` / `start.bat` | Windows 환경 원클릭 초기 설치 및 서버 실행 스크립트 |
| `requirements.txt` | Python 의존성 패키지 목록 |

> **참고:** 보안 및 용량 관리를 위해 `.env`(API 키), `.venv/`, `__pycache__/`, `data/`(원본 PDF, 크롭 이미지, 음원, `pdpp.db`) 폴더는 `.gitignore`로 제외되어 있습니다.

---

## 설치 및 실행 방법 (Windows)

### 1. 간편 설치 및 실행 (`bat` 파일 이용)
1. **최초 1회 설치:** 프로젝트 폴더 안의 `setup.bat`을 더블클릭합니다. (Python 3.14 확인, `.venv` 생성, 패키지 설치 자동 진행)
2. **프로그램 실행:** `start.bat`을 더블클릭하고 검은색 창이 켜진 상태를 유지합니다.
3. **브라우저 접속:** `[http://127.0.0.1:5000/solve/1](http://127.0.0.1:5000/solve/1)`

### 2. PowerShell 직접 실행
```powershell
cd C:\gichool
.\.venv\Scripts\activate
python app.py
```

* **미완료 문항 AI 일괄 추론:**
```powershell
python batch_ai_all.py
```

---

## 환경 변수 설정 (`.env`)
프로젝트 루트 폴더에 `.env` 파일을 만들고 아래 값을 설정하세요.
```env
LLM_PROVIDER=gemini
GEMINI_API_KEY=여기에_API_키_입력
GEMINI_MODEL=gemini-3.5-flash-lite
```

---

## 향후 개선 과제 (v2.0 백로그)
* [ ] `app.py`의 `import fitz`를 `import pymupdf as fitz`로 변경하여 `FutureWarning` 제거
* [ ] `select.html` 및 `answers.html`의 안내 문구를 1~45번 전체 기준으로 현행화
* [ ] `app.py` 내 `update_ai_json`, `rerun_ai`에 하드코딩된 `exam_year = 2027`을 세션 연도 기반으로 동적화
* [ ] `builder.html`의 `ROLE_LABEL` 객체에 `script: '대본'` 라벨 추가
* [ ] 오답노트 / 문항별 풀이 이력(정답률, 소요 시간) DB 기록 기능 추가[cite: 7]
