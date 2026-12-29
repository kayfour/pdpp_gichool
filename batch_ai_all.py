# C:\gichool\batch_ai_all.py
import json
import sqlite3
import time
from pathlib import Path

from llm_client import analyze_question

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "pdpp.db"
CROPS_DIR = BASE_DIR / "data" / "crops"

TARGET_YEAR = 2027
START_Q = 1
SLEEP_SEC = 3  # API 호출 간 대기 시간 (초)


def ensure_ai_column(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(passages)").fetchall()}
    if "ai_json" not in cols:
        conn.execute("ALTER TABLE passages ADD COLUMN ai_json TEXT")


def collect_inputs(conn, row):
    image_paths = []
    fallback_parts = []

    if row["instruction_group_id"]:
        ig = conn.execute(
            "SELECT image_path, raw_text FROM shared_groups WHERE id = ?",
            (row["instruction_group_id"],),
        ).fetchone()
        if ig:
            if ig["image_path"] and (CROPS_DIR / ig["image_path"]).exists():
                image_paths.append(CROPS_DIR / ig["image_path"])
            if ig["raw_text"]:
                fallback_parts.append(f"[공통 지시문]\n{ig['raw_text'].strip()}")

    if row["shared_passage_group_id"]:
        sg = conn.execute(
            "SELECT image_path, raw_text FROM shared_groups WHERE id = ?",
            (row["shared_passage_group_id"],),
        ).fetchone()
        if sg:
            if sg["image_path"] and (CROPS_DIR / sg["image_path"]).exists():
                image_paths.append(CROPS_DIR / sg["image_path"])
            if sg["raw_text"]:
                fallback_parts.append(f"[공통 지문]\n{sg['raw_text'].strip()}")

    if row["image_path"] and (CROPS_DIR / row["image_path"]).exists():
        image_paths.append(CROPS_DIR / row["image_path"])

    if row["raw_english"]:
        fallback_parts.append(f"[개별 문항]\n{row['raw_english'].strip()}")

    script_image_path = None
    if row["script_image"]:
        cand = CROPS_DIR / row["script_image"]
        if cand.exists():
            script_image_path = cand

    script_text = row["script_text"] or ""
    fallback_text = "\n\n".join(fallback_parts)

    return image_paths, fallback_text, script_image_path, script_text


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    ensure_ai_column(conn)

    rows = conn.execute(
        """
        SELECT * FROM passages
        WHERE exam_year = ?
          AND question_no >= ?
          AND (ai_json IS NULL OR TRIM(ai_json) = '')
        ORDER BY question_no ASC
        """,
        (TARGET_YEAR, START_Q),
    ).fetchall()

    total = len(rows)
    if total == 0:
        print(f"{TARGET_YEAR}년 {START_Q}번 이후 처리할 미완료 문항이 없습니다.")
        conn.close()
        return

    print(f"총 {total}개 문항 추론을 시작합니다: {[r['question_no'] for r in rows]}\n")

    success = []
    failed = []

    for idx, row in enumerate(rows, start=1):
        q_no = row["question_no"]
        image_paths, fallback_text, script_image_path, script_text = collect_inputs(conn, row)
        script_info = script_image_path.name if script_image_path else ("텍스트만" if script_text else "없음")
        print(
            f"[{idx}/{total}] {q_no}번 처리 중... "
            f"이미지={[p.name for p in image_paths]} | 대본={script_info}"
        )

        try:
            result = analyze_question(
                q_no=q_no,
                answer=str(row["answer"]),
                image_paths=image_paths,
                fallback_text=fallback_text,
                script_image_path=script_image_path,
                script_text=script_text,
            )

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
            success.append(q_no)
            print(f"  -> {q_no}번 저장 완료 ({q_type})")
        except Exception as e:
            failed.append((q_no, str(e)))
            print(f"  -> {q_no}번 실패: {e}")

        if idx < total:
            time.sleep(SLEEP_SEC)

    conn.close()

    print("\n=== 배치 작업 완료 ===")
    print(f"성공 ({len(success)}개): {success}")
    if failed:
        print(f"실패 ({len(failed)}개):")
        for q_no, err in failed:
            print(f"  - {q_no}번: {err}")
        print("\n※ 실패한 문항은 잠시 후 `python batch_ai_all.py`를 다시 실행하면 자동으로 이어서 처리됩니다.")


if __name__ == "__main__":
    main()