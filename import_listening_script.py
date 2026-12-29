# C:\gichool\import_listening_script.py
import re
import sqlite3
from pathlib import Path
import fitz  # PyMuPDF

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "pdpp.db"
TARGET_YEAR = 2027

# ▼ 실제 듣기평가 대본 PDF 경로로 수정
SCRIPT_PDF = Path.home() / "Downloads" / "suneung.re.kr" / "2027" / "영어" / "영어영역듣기평가대본.pdf"


def extract_full_text(pdf_path: Path) -> str:
    pages = []
    with fitz.open(pdf_path) as doc:
        for page in doc:
            pages.append(page.get_text("text"))
    return "\n".join(pages)


def split_scripts_by_question(raw: str) -> dict:
    """
    대본에서 문항 머리말 기준으로 텍스트를 잘라 {q_no: script_text} 딕셔너리로 반환합니다.
    인식 패턴 예:
      - '1. 대화를 듣고...' / '12. 다음을 듣고...'
      - '[16~17] 다음을 듣고...' / '[16-17]'
    """
    # 줄 시작 기준으로 "[16~17]" 또는 "1." ~ "17." 형태를 경계로 탐색
    header_pat = re.compile(
        r"(?m)^\s*(?:\[\s*(0?[1-9]|1[0-7])\s*[~～-]\s*(0?[1-9]|1[0-7])\s*\]|(0?[1-9]|1[0-7])\s*[\.\)])"
    )
    matches = list(header_pat.finditer(raw))
    scripts = {}

    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        chunk = raw[start:end].strip()

        if m.group(1) and m.group(2):
            qs, qe = int(m.group(1)), int(m.group(2))
            for q_no in range(qs, qe + 1):
                scripts[q_no] = chunk
        else:
            q_no = int(m.group(3))
            scripts[q_no] = chunk

    return scripts


def main():
    if not SCRIPT_PDF.exists():
        print(f"대본 PDF를 찾을 수 없습니다: {SCRIPT_PDF}")
        return

    raw_text = extract_full_text(SCRIPT_PDF)
    scripts = split_scripts_by_question(raw_text)

    if not scripts:
        print("문항 번호 패턴을 찾지 못했습니다. PDF 텍스트 앞부분 500자를 출력합니다:\n")
        print(raw_text[:500])
        return

    conn = sqlite3.connect(DB_PATH)
    updated = 0

    for q_no in sorted(scripts.keys()):
        cur = conn.execute(
            """
            UPDATE passages
            SET raw_english = ?
            WHERE exam_year = ? AND question_no = ?
            """,
            (scripts[q_no], TARGET_YEAR, q_no),
        )
        if cur.rowcount > 0:
            preview = scripts[q_no].replace("\n", " ")[:45]
            print(f"  [반영] {q_no}번 ({len(scripts[q_no])}자): {preview}...")
            updated += cur.rowcount
        else:
            print(f"  [미등록] DB에 {q_no}번 문항이 없습니다.")

    conn.commit()
    conn.close()
    print(f"\n총 {updated}개 문항에 듣기 대본이 저장되었습니다.")


if __name__ == "__main__":
    main()