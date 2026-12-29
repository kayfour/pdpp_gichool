# C:\gichool\test_ai_18.py
import json
import sqlite3
from pathlib import Path

from llm_client import analyze_question

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "pdpp.db"
CROPS_DIR = BASE_DIR / "data" / "crops"

TARGET_YEAR = 2027
TARGET_Q = 18


def ensure_ai_column(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(passages)").fetchall()}
    if "ai_json" not in cols:
        conn.execute("ALTER TABLE passages ADD COLUMN ai_json TEXT")


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    ensure_ai_column(conn)

    row = conn.execute(
        "SELECT * FROM passages WHERE exam_year = ? AND question_no = ? LIMIT 1",
        (TARGET_YEAR, TARGET_Q),
    ).fetchone()

    if not row:
        print(f"{TARGET_YEAR}년 {TARGET_Q}번 문항이 DB에 없습니다.")
        return

    # 1. 지시문 / 공통 지문 / 개별 문항 크롭 이미지 수집
    image_paths = []
    if row["instruction_group_id"]:
        ig = conn.execute(
            "SELECT image_path FROM shared_groups WHERE id = ?",
            (row["instruction_group_id"],),
        ).fetchone()
        if ig and ig["image_path"]:
            image_paths.append(CROPS_DIR / ig["image_path"])

    if row["shared_passage_group_id"]:
        sg = conn.execute(
            "SELECT image_path FROM shared_groups WHERE id = ?",
            (row["shared_passage_group_id"],),
        ).fetchone()
        if sg and sg["image_path"]:
            image_paths.append(CROPS_DIR / sg["image_path"])

    if row["image_path"]:
        image_paths.append(CROPS_DIR / row["image_path"])

    print(f"[전송 이미지] {[p.name for p in image_paths]}")
    print("[Gemini 추론 중...]")

    result = analyze_question(
        q_no=TARGET_Q,
        answer=str(row["answer"]),
        image_paths=image_paths,
        fallback_text=row["raw_english"] or "",
    )

    # 2. JSON 통째로 DB에 저장 + 유형명만 별도 컬럼 동기화
    ai_json_str = json.dumps(result, ensure_ascii=False, indent=2)
    q_type = result.get("question_type", row["question_type"])

    conn.execute(
        """
        UPDATE passages
        SET ai_json = ?, question_type = ?
        WHERE id = ?
        """,
        (ai_json_str, q_type, row["id"]),
    )
    conn.commit()
    conn.close()

    print("\n=== 저장 완료! 추론 결과 미리보기 ===")
    print(ai_json_str[:1200])
    print("...")


if __name__ == "__main__":
    main()