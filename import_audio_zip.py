# C:\gichool\import_audio_zip.py
import re
import sqlite3
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "pdpp.db"
AUDIO_DIR = DATA_DIR / "audio"

TARGET_YEAR = 2027
ZIP_PATH = Path.home() / "Downloads" / "suneung.re.kr" / "2027" / "영어" / "영어영역듣기평가음원.zip"

def ensure_audio_column(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(passages)").fetchall()}
    if "audio_path" not in cols:
        conn.execute("ALTER TABLE passages ADD COLUMN audio_path TEXT")


def parse_q_numbers_from_filename(filename: str):
    """
    예시:
      - '2027_01.mp3', '01번.mp3', '1.mp3'      -> [1]
      - '16-17.mp3', '16_17.mp3', '16~17.mp3'  -> [16, 17]
    """
    stem = Path(filename).stem

    # 1) 범위 패턴 우선 탐지 (예: 16-17, 16_17, 16~17)
    rm = re.search(r"(?<!\d)(0?[1-9]|1[0-7])\s*[-_~～]\s*(0?[1-9]|1[0-7])(?!\d)", stem)
    if rm:
        qs, qe = int(rm.group(1)), int(rm.group(2))
        if qs <= qe:
            return list(range(qs, qe + 1))

    # 2) 단일 문항 번호 (1~17)
    # 연도(2027 등)가 파일명에 섞여 있으면 제외하고 마지막 1~2자리 숫자를 우선 사용
    nums = re.findall(r"(?<!\d)(0?[1-9]|1[0-7])(?!\d)", stem)
    if nums:
        return [int(nums[-1])]

    return []


def main():
    if not ZIP_PATH.exists():
        print(f"ZIP 파일을 찾을 수 없습니다: {ZIP_PATH}")
        return

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)

    # 1. ZIP 안의 mp3/m4a/wav 파일만 data/audio/에 평탄하게 추출
    extracted = []
    with zipfile.ZipFile(ZIP_PATH, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            ext = Path(info.filename).suffix.lower()
            if ext not in (".mp3", ".m4a", ".wav"):
                continue

            # 하위 폴더가 있어도 파일명만 뽑아 data/audio/에 저장
            out_name = Path(info.filename).name
            out_path = AUDIO_DIR / out_name
            with zf.open(info) as src, open(out_path, "wb") as dst:
                dst.write(src.read())
            extracted.append(out_name)

    print(f"추출 완료: {len(extracted)}개 오디오 파일 -> {AUDIO_DIR}")

    # 2. 파일명 기반으로 DB의 passages.audio_path 자동 매핑
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    ensure_audio_column(conn)

    mapped = 0
    for fname in sorted(extracted):
        q_nos = parse_q_numbers_from_filename(fname)
        if not q_nos:
            print(f"  [건너뜀] 번호 인식 실패: {fname}")
            continue

        for q_no in q_nos:
            cur = conn.execute(
                """
                UPDATE passages
                SET audio_path = ?
                WHERE exam_year = ? AND question_no = ?
                """,
                (fname, TARGET_YEAR, q_no),
            )
            if cur.rowcount > 0:
                print(f"  [연결] {q_no}번 <- {fname}")
                mapped += cur.rowcount
            else:
                print(f"  [미등록] DB에 {q_no}번 문항이 없습니다 ({fname})")

    conn.commit()
    conn.close()
    print(f"\n총 {mapped}개 문항에 오디오가 연결되었습니다.")


if __name__ == "__main__":
    main()