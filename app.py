# app.py
import io
import json
import re
import sqlite3
import hashlib
from pathlib import Path

import fitz  # PyMuPDF
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)

app = Flask(__name__)
app.secret_key = "pdpp-local-dev-key"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "pdpp.db"
PDF_DIR = DATA_DIR / "pdfs"
CROPS_DIR = DATA_DIR / "crops"
AUDIO_DIR = DATA_DIR / "audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)

PDF_DIR.mkdir(parents=True, exist_ok=True)
CROPS_DIR.mkdir(parents=True, exist_ok=True)

RENDER_ZOOM = 2.0


def get_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_sample_db():
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS shared_groups (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                group_key       TEXT UNIQUE NOT NULL,
                exam_year       INTEGER,
                group_type      TEXT NOT NULL,          -- 'instruction' | 'shared_passage'
                q_start         INTEGER NOT NULL,
                q_end           INTEGER NOT NULL,
                image_path      TEXT,
                raw_text        TEXT,
                one_line_ko     TEXT,
                created_at      TEXT DEFAULT (datetime('now', 'localtime'))
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS passages (
                id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                source_key              TEXT UNIQUE NOT NULL,
                exam_year               INTEGER,
                exam_month              TEXT,
                question_no             INTEGER,
                question_type           TEXT,
                score                   INTEGER,
                image_path              TEXT,
                raw_english             TEXT NOT NULL,
                choices_json            TEXT,
                answer                  TEXT,
                topic_tags_json         TEXT,
                logic_flow              TEXT,
                vocab_map_json          TEXT,
                one_line_ko             TEXT,
                instruction_group_id    INTEGER,
                shared_passage_group_id INTEGER,
                verified                INTEGER DEFAULT 0,
                created_at              TEXT DEFAULT (datetime('now', 'localtime'))
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS builder_boxes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                pdf_name    TEXT NOT NULL,
                page_idx    INTEGER NOT NULL,
                boxes_json  TEXT NOT NULL,
                updated_at  TEXT DEFAULT (datetime('now', 'localtime')),
                UNIQUE(pdf_name, page_idx)
            )
            """
        )

        # 기존에 만들어둔 passages 테이블이 있을 경우 컬럼만 안전하게 추가
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(passages)").fetchall()
        }
        if "instruction_group_id" not in existing_cols:
            conn.execute("ALTER TABLE passages ADD COLUMN instruction_group_id INTEGER")
        if "shared_passage_group_id" not in existing_cols:
            conn.execute("ALTER TABLE passages ADD COLUMN shared_passage_group_id INTEGER")
        if "score" not in existing_cols:
            conn.execute("ALTER TABLE passages ADD COLUMN score INTEGER")            

        # 2027 수능 영어 18번 기본 샘플 (이미 있으면 건너뜀)
        sample_choices = [
            "① 시설 점검으로 인한 도서관 임시 휴관을 안내하려고",
            "② 신규 독서 프로그램 참가 신청 방법을 공지하려고",
            "③ 연체 도서 반납 기한 연장을 요청하려고",
            "④ 도서 기증 행사 일정을 변경하려고",
            "⑤ 자원봉사자 모집 마감을 알리려고",
        ]
        conn.execute(
            """
            INSERT OR IGNORE INTO passages (
                source_key, exam_year, exam_month, question_no, question_type,
                image_path, raw_english, choices_json, answer,
                topic_tags_json, logic_flow, vocab_map_json, one_line_ko, verified
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "2027_수능_18",
                2027,
                "11(수능)",
                18,
                "글의 목적",
                "",
                "Dear Residents,\n\n[여기에 2027학년도 수능 영어 18번 실제 지문을 넣거나, 크롭 이미지 경로를 연결하세요.]\nWe appreciate your understanding and cooperation.",
                json.dumps(sample_choices, ensure_ascii=False),
                "1",
                json.dumps(["안내문", "목적 파악"], ensure_ascii=False),
                "인사 -> 상황 설명 -> 핵심 목적(요청/안내) -> 감사 인사",
                json.dumps({"temporary closure": "잠시 문을 닫는 것"}, ensure_ascii=False),
                "시설 점검 때문에 도서관이 잠깐 문을 닫는다는 안내문.",
                1,
            ),
        )


def link_shared_groups(conn, exam_year: int):
    """
    저장된 모든 shared_groups를 기준으로 exam_year의 passages에
    instruction_group_id / shared_passage_group_id를 자동 매핑합니다.
    """
    groups = conn.execute(
        "SELECT id, group_type, q_start, q_end FROM shared_groups WHERE exam_year = ?",
        (exam_year,),
    ).fetchall()

    for g in groups:
        col = (
            "instruction_group_id"
            if g["group_type"] == "instruction"
            else "shared_passage_group_id"
        )
        conn.execute(
            f"""
            UPDATE passages
            SET {col} = ?
            WHERE exam_year = ? AND question_no BETWEEN ? AND ?
            """,
            (g["id"], exam_year, g["q_start"], g["q_end"]),
        )


def detect_question_boxes(page: fitz.Page):
    """
    초기 자동 감지:
    - [31~34] 같은 범위 지시문 -> instruction (초록)
    - 18.~45. 개별 문항 -> question (파랑)
    """
    rect = page.rect
    w, h = rect.width, rect.height
    mid_x = w * 0.5
    top_margin = h * 0.06
    bottom_margin = h * 0.94

    blocks = page.get_text("blocks")
    q_pattern = re.compile(r"^\s*(0?[1-9]|[1-3]\d|4[0-5])\s*\.")
    range_pattern = re.compile(
    r"^\s*\[\s*(0?[1-9]|[1-3]\d|4[0-5])\s*[~～-]\s*(0?[1-9]|[1-3]\d|4[0-5])\s*\]"
    )

    boxes = []
    anchors = {"left": [], "right": []}

    for b in blocks:
        x0, y0, x1, y1, text, _, btype = b
        if btype != 0 or not text:
            continue
        if y0 < top_margin or y0 > bottom_margin:
            continue

        col = "left" if x0 < mid_x else "right"
        x_start, x_end = (0.04, 0.49) if col == "left" else (0.51, 0.96)

        # 범위 지시문 감지 (예: [31~34] 다음 빈칸에...)
        rm = range_pattern.match(text)
        if rm:
            qs, qe = int(rm.group(1)), int(rm.group(2))
            boxes.append(
                {
                    "role": "instruction",
                    "q_start": qs,
                    "q_end": qe,
                    "x": round(x_start, 4),
                    "y": round(max(0.0, (y0 - 4) / h), 4),
                    "w": round(x_end - x_start, 4),
                    "h": round(max(0.035, min(0.12, (y1 - y0 + 8) / h)), 4),
                }
            )
            continue

        # 개별 문항 번호 감지 (예: 18., 31., 41.)
        qm = q_pattern.match(text)
        if qm:
            q_no = int(qm.group(1))
            anchors[col].append((y0, q_no))

    for col, x_start, x_end in [("left", 0.04, 0.49), ("right", 0.51, 0.96)]:
        items = sorted(anchors[col], key=lambda x: x[0])
        for i, (y_start_pt, q_no) in enumerate(items):
            y_end_pt = items[i + 1][0] - 6 if i + 1 < len(items) else bottom_margin
            if y_end_pt - y_start_pt < 30:
                y_end_pt = min(bottom_margin, y_start_pt + 120)
            boxes.append(
                {
                    "role": "question",
                    "q_start": q_no,
                    "q_end": q_no,
                    "x": round(x_start, 4),
                    "y": round(max(0.0, (y_start_pt - 6) / h), 4),
                    "w": round(x_end - x_start, 4),
                    "h": round(max(0.05, (y_end_pt - y_start_pt + 6) / h), 4),
                }
            )

    return boxes


# 1. 대문
@app.route("/")
def home():
    return render_template("home.html")


# 2. 로그인 (모양만 - 아무거나 쳐도 통과)
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user_id = request.form.get("user_id", "").strip() or "guest"
        session["user_id"] = user_id
        return redirect(url_for("select_exam"))
    return render_template("login.html")


# 3. 실질적 홈 화면 (시험/연도/과목 선택 + 문제풀이 만들기 진입)
@app.route("/select", methods=["GET", "POST"])
def select_exam():
    if "user_id" not in session:
        session["user_id"] = "guest"

    if request.method == "POST":
        exam = request.form.get("exam", "수능")
        year = int(request.form.get("year", 2027))
        subject = request.form.get("subject", "영어")
        action = request.form.get("action", "solve")
        session["selection"] = {"exam": exam, "year": year, "subject": subject}

        if action == "builder":
            return redirect(url_for("builder"))
        return redirect(url_for("solve", q_no=1))

    return render_template("select.html", user_id=session["user_id"])


# 4. 문제풀이 (18번부터 마지막까지 연동)
@app.route("/solve/<int:q_no>", methods=["GET", "POST"])
def solve(q_no):
    sel = session.get("selection", {"exam": "수능", "year": 2027, "subject": "영어"})

    with get_db() as conn:
        q_rows = conn.execute(
            """
            SELECT question_no FROM passages
            WHERE exam_year = ? AND question_no >= 1
            ORDER BY question_no ASC
            """,
            (sel["year"],),
        ).fetchall()
        all_q_nos = [r["question_no"] for r in q_rows]

        row = conn.execute(
            """
            SELECT * FROM passages
            WHERE exam_year = ? AND question_no = ?
            LIMIT 1
            """,
            (sel["year"], q_no),
        ).fetchone()

        instruction_group = None
        shared_passage_group = None

        if row:
            if row["instruction_group_id"]:
                ig = conn.execute(
                    "SELECT * FROM shared_groups WHERE id = ?",
                    (row["instruction_group_id"],),
                ).fetchone()
                instruction_group = dict(ig) if ig else None

            if row["shared_passage_group_id"]:
                sg = conn.execute(
                    "SELECT * FROM shared_groups WHERE id = ?",
                    (row["shared_passage_group_id"],),
                ).fetchone()
                shared_passage_group = dict(sg) if sg else None

    prev_q = next((n for n in reversed(all_q_nos) if n < q_no), None)
    next_q = next((n for n in all_q_nos if n > q_no), None)

    if not row:
        return render_template(
            "solve.html",
            sel=sel,
            q_no=q_no,
            all_q_nos=all_q_nos,
            prev_q=prev_q,
            next_q=next_q,
            question=None,
            ai_data=None,
            instruction_group=None,
            shared_passage_group=None,
            choices=[],
            result=None,
            selected_choice=None,
        )

    # AI 추론 JSON 파싱 (없으면 None)
    ai_data = None
    if "ai_json" in row.keys() and row["ai_json"]:
        try:
            ai_data = json.loads(row["ai_json"])
        except json.JSONDecodeError:
            ai_data = None

    choices = json.loads(row["choices_json"]) if row["choices_json"] else []
    result = None
    selected_choice = None

    if request.method == "POST":
        selected_choice = request.form.get("choice")
        is_correct = str(selected_choice) == str(row["answer"])
        result = "correct" if is_correct else "wrong"

    return render_template(
        "solve.html",
        sel=sel,
        q_no=q_no,
        all_q_nos=all_q_nos,
        prev_q=prev_q,
        next_q=next_q,
        question=dict(row),
        ai_data=ai_data,
        instruction_group=instruction_group,
        shared_passage_group=shared_passage_group,
        choices=choices,
        result=result,
        selected_choice=selected_choice,
    )

@app.route("/solve/<int:q_no>/update_ai", methods=["POST"])
def update_ai_json(q_no):
    import json
    raw = request.form.get("ai_json", "").strip()

    # 비워서 저장하면 NULL 처리 (추후 batch_ai_all.py 재추론 대상)
    if not raw:
        val = None
    else:
        try:
            # JSON 문법 검증 후 보기 좋게 정렬해 저장
            parsed = json.loads(raw)
            val = json.dumps(parsed, ensure_ascii=False, indent=2)
        except json.JSONDecodeError as e:
            return (
                f"<script>alert('JSON 형식이 올바르지 않습니다:\\n{str(e).replace(chr(39), '')}'); history.back();</script>",
                400,
            )

    conn = get_db()  # 기존 app.py의 DB 연결 함수명에 맞추세요
    conn.execute(
        "UPDATE passages SET ai_json = ? WHERE exam_year = 2027 AND question_no = ?",
        (val, q_no),
    )
    conn.commit()
    conn.close()

    return redirect(url_for("solve", q_no=q_no))

@app.route("/solve/<int:q_no>/rerun_ai", methods=["POST"])
def rerun_ai(q_no):
    import json
    from pathlib import Path
    from llm_client import analyze_question

    conn = get_db()
    row = conn.execute(
        "SELECT * FROM passages WHERE exam_year = 2027 AND question_no = ?",
        (q_no,),
    ).fetchone()

    if not row:
        conn.close()
        return f"<script>alert('{q_no}번 문항을 찾을 수 없습니다.'); history.back();</script>", 404

    crops_dir = Path(__file__).resolve().parent / "data" / "crops"
    image_paths = []
    fallback_parts = []

    # 1. 공통 지문(41~42, 43~45 등)이 연결되어 있으면 맨 앞에 자동 첨부
    if row["shared_passage_group_id"]:
        sg = conn.execute(
            "SELECT image_path, raw_text FROM shared_groups WHERE id = ?",
            (row["shared_passage_group_id"],),
        ).fetchone()
        if sg:
            if sg["image_path"] and (crops_dir / sg["image_path"]).exists():
                image_paths.append(crops_dir / sg["image_path"])
            if sg["raw_text"]:
                fallback_parts.append(f"[공통 지문]\n{sg['raw_text'].strip()}")

    # 2. 개별 문항 이미지 수집 (DB image_path 우선, 없을 때만 glob)
    if row["image_path"] and (crops_dir / row["image_path"]).exists():
        image_paths.append(crops_dir / row["image_path"])
    else:
        image_paths.extend(
            sorted(
                p for p in crops_dir.glob(f"*{q_no:02d}*.png")
                if "script_" not in p.name and "pass_" not in p.name
            )
        )

    if row["raw_english"]:
        fallback_parts.append(f"[개별 문항]\n{row['raw_english'].strip()}")

    fallback_text = "\n\n".join(fallback_parts)

    # 3. 듣기 대본 이미지 & 텍스트 수집 (1~17번 등 대본이 있을 경우에만)
    script_image_path = None
    if row["script_image"]:
        cand = crops_dir / row["script_image"]
        if cand.exists():
            script_image_path = cand
    script_text = row["script_text"] or ""

    try:
        result = analyze_question(
            q_no=q_no,
            answer=str(row["answer"]),
            image_paths=image_paths,
            fallback_text=fallback_text,
            script_image_path=script_image_path,
            script_text=script_text,
        )
        ai_str = (
            json.dumps(result, ensure_ascii=False, indent=2)
            if isinstance(result, (dict, list))
            else str(result)
        )
        conn.execute(
            "UPDATE passages SET ai_json = ? WHERE exam_year = 2027 AND question_no = ?",
            (ai_str, q_no),
        )
        conn.commit()
    except Exception as e:
        conn.close()
        msg = str(e).replace("'", "").replace("\n", " ")
        return f"<script>alert('AI 재추론 실패: {msg}'); history.back();</script>", 500

    conn.close()
    return redirect(url_for("solve", q_no=q_no))

# 크롭 이미지 서빙
@app.route("/crops/<path:filename>")
def serve_crop(filename):
    return send_from_directory(CROPS_DIR, filename)

@app.route("/audio/<path:filename>")
def serve_audio(filename):
    return send_from_directory(AUDIO_DIR, filename)

# 5. 문제풀이 만들기 화면
@app.route("/builder")
def builder():
    sel = session.get("selection", {"exam": "수능", "year": 2027, "subject": "영어"})
    pdf_name = session.get("current_pdf")
    page_count = 0

    # 세션에 없더라도 data/pdfs 폴더에 최근 PDF가 있으면 자동으로 잡아줌
    if not pdf_name:
        pdfs = sorted(PDF_DIR.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
        # 정답지(ans_*) 제외하고 시험지 우선
        exam_pdfs = [p for p in pdfs if not p.name.startswith("ans_")]
        if exam_pdfs:
            pdf_name = exam_pdfs[0].name
            session["current_pdf"] = pdf_name

    if pdf_name and (PDF_DIR / pdf_name).exists():
        with fitz.open(PDF_DIR / pdf_name) as doc:
            page_count = len(doc)

    return render_template(
        "builder.html",
        sel=sel,
        current_pdf=pdf_name or "",
        page_count=page_count,
    )

@app.route("/api/pdf/upload", methods=["POST"])
def api_pdf_upload():
    file = request.files.get("pdf")
    if not file or not file.filename.lower().endswith(".pdf"):
        return jsonify({"error": "PDF 파일을 선택해 주세요."}), 400

    # 원본 파일명(한글 포함)으로 고유 해시를 만들어 파일명 충돌 방지
    file_hash = hashlib.md5(file.filename.encode("utf-8")).hexdigest()[:8]
    base_name = re.sub(r"[^a-zA-Z0-9._-]", "_", file.filename)
    safe_name = f"{file_hash}_{base_name}"
    save_path = PDF_DIR / safe_name
    file.save(save_path)

    with fitz.open(save_path) as doc:
        page_count = len(doc)

    session["current_pdf"] = safe_name
    return jsonify({"filename": safe_name, "page_count": page_count})


@app.route("/api/pdf/page/<int:page_idx>/image")
def api_pdf_page_image(page_idx):
    pdf_name = session.get("current_pdf")
    if not pdf_name:
        return "No PDF loaded", 404
    pdf_path = PDF_DIR / pdf_name
    if not pdf_path.exists():
        return "PDF not found", 404

    with fitz.open(pdf_path) as doc:
        if page_idx < 0 or page_idx >= len(doc):
            return "Invalid page", 404
        page = doc[page_idx]
        pix = page.get_pixmap(matrix=fitz.Matrix(RENDER_ZOOM, RENDER_ZOOM))
        img_bytes = pix.tobytes("png")

    return send_file(io.BytesIO(img_bytes), mimetype="image/png")


@app.route("/api/pdf/page/<int:page_idx>/boxes")
def api_pdf_page_boxes(page_idx):
    pdf_name = session.get("current_pdf")
    if not pdf_name:
        return jsonify({"boxes": [], "saved": False})

    # 1. 이미 사용자가 저장해 둔 좌표가 있으면 그걸 그대로 반환
    with get_db() as conn:
        row = conn.execute(
            "SELECT boxes_json FROM builder_boxes WHERE pdf_name = ? AND page_idx = ?",
            (pdf_name, page_idx),
        ).fetchone()
        if row and row["boxes_json"]:
            return jsonify({"boxes": json.loads(row["boxes_json"]), "saved": True})

    # 2. 처음 여는 페이지일 때만 자동 감지
    pdf_path = PDF_DIR / pdf_name
    if not pdf_path.exists():
        return jsonify({"boxes": [], "saved": False})

    with fitz.open(pdf_path) as doc:
        if page_idx < 0 or page_idx >= len(doc):
            return jsonify({"boxes": [], "saved": False})
        boxes = detect_question_boxes(doc[page_idx])

    return jsonify({"boxes": boxes, "saved": False})


@app.route("/api/pdf/save_boxes", methods=["POST"])
def api_pdf_save_boxes():
    data = request.get_json(silent=True) or {}
    pdf_name = session.get("current_pdf")
    if not pdf_name:
        return jsonify({"error": "로드된 PDF가 없습니다."}), 400

    page_idx = int(data.get("page_idx", 0))
    boxes = data.get("boxes", [])
    sel = session.get("selection", {"exam": "수능", "year": 2027, "subject": "영어"})

    if not boxes:
        return jsonify({"error": "저장할 영역이 없습니다."}), 400

    pdf_path = PDF_DIR / pdf_name
    saved_summary = {"instruction": [], "shared_passage": [], "question": [], "script": []}

    def merge_pixmaps_vertically(pix_list):
        """여러 개의 fitz.Pixmap을 위에서 아래로 1장의 이미지로 합칩니다."""
        if len(pix_list) == 1:
            return pix_list[0]
        total_w = max(p.width for p in pix_list)
        total_h = sum(p.height for p in pix_list)
        # RGB (alpha=False) 기준으로 흰 배경 위에 순서대로 이어 붙이기
        merged = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, total_w, total_h), False)
        merged.set_rect(merged.irect, (255, 255, 255))
        y_offset = 0
        for p in pix_list:
            src = fitz.Pixmap(fitz.csRGB, p) if p.n != 3 else p
            src.set_origin(0, y_offset)
            merged.copy(src, src.irect)
            y_offset += src.height
        return merged

    with fitz.open(pdf_path) as doc:
        page = doc[page_idx]
        pw, ph = page.rect.width, page.rect.height

        # 1. 그룹 박스(instruction / shared_passage / script)를 (role, q_start, q_end) 기준으로 묶기
        grouped = {}  # key: (role, q_start, q_end) -> list of (x0, y0, pix, text)
        questions = []

        for b in boxes:
            role = b.get("role", "question")
            q_start = int(b.get("q_start", 0))
            q_end = int(b.get("q_end", q_start))
            if q_start <= 0 or q_end < q_start:
                continue

            x0 = max(0.0, float(b["x"]) * pw)
            y0 = max(0.0, float(b["y"]) * ph)
            x1 = min(pw, (float(b["x"]) + float(b["w"])) * pw)
            y1 = min(ph, (float(b["y"]) + float(b["h"])) * ph)
            if x1 - x0 < 10 or y1 - y0 < 10:
                continue

            clip = fitz.Rect(x0, y0, x1, y1)
            pix = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5), clip=clip)
            extracted_text = page.get_text("text", clip=clip).strip()

            if role in ("instruction", "shared_passage", "script"):
                key = (role, q_start, q_end)
                grouped.setdefault(key, []).append((x0, y0, pix, extracted_text))
            else:
                questions.append((q_start, pix, extracted_text))

        with get_db() as conn:
            # 2. 그룹 박스 저장 (2개 이상이면 왼쪽 단 -> 오른쪽 단 순으로 정렬 후 세로 병합)
            for (role, q_start, q_end), items in grouped.items():
                # x좌표(단 구분) 우선, 같은 단 안에서는 y좌표(위->아래) 순으로 정렬
                items.sort(key=lambda t: (0 if t[0] < pw * 0.5 else 1, t[1]))
                merged_pix = merge_pixmaps_vertically([t[2] for t in items])
                merged_text = "\n\n".join(t[3] for t in items if t[3])

                # 대본(script)은 shared_groups가 아니라 passages 전용 컬럼에만 저장
                if role == "script":
                    script_filename = f"{sel['year']}_{sel['exam']}_script_{q_start}_{q_end}.png"
                    merged_pix.save(CROPS_DIR / script_filename)
                    conn.execute(
                        """
                        UPDATE passages
                        SET script_image = ?, script_text = ?
                        WHERE exam_year = ? AND question_no BETWEEN ? AND ?
                        """,
                        (script_filename, merged_text, sel["year"], q_start, q_end),
                    )
                    saved_summary["script"].append(f"{q_start}~{q_end}({len(items)}조각)")
                    continue

                tag = "inst" if role == "instruction" else "pass"
                crop_filename = f"{sel['year']}_{sel['exam']}_{tag}_{q_start}_{q_end}.png"
                merged_pix.save(CROPS_DIR / crop_filename)
                group_key = f"{sel['year']}_{sel['exam']}_{tag}_{q_start}_{q_end}"

                conn.execute(
                    """
                    INSERT OR REPLACE INTO shared_groups (
                        group_key, exam_year, group_type, q_start, q_end,
                        image_path, raw_text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        group_key,
                        sel["year"],
                        role,
                        q_start,
                        q_end,
                        crop_filename,
                        merged_text,
                    ),
                )
                saved_summary[role].append(f"{q_start}~{q_end}({len(items)}조각)")

            # 3. 개별 문항 저장 (기존 audio_path, script, ai_json, answer, score 보존)
            for q_no, pix, extracted_text in questions:
                crop_filename = f"{sel['year']}_{sel['exam']}_{q_no}.png"
                pix.save(CROPS_DIR / crop_filename)
                source_key = f"{sel['year']}_{sel['exam']}_{q_no}"

                conn.execute(
                    """
                    INSERT INTO passages (
                        source_key, exam_year, exam_month, question_no, question_type,
                        image_path, raw_english, choices_json, answer, verified
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_key) DO UPDATE SET
                        image_path = excluded.image_path,
                        raw_english = excluded.raw_english
                    """,
                    (
                        source_key,
                        sel["year"],
                        "11(수능)",
                        q_no,
                        "미분류",
                        crop_filename,
                        extracted_text or "(크롭 이미지로 등록됨)",
                        json.dumps(["①", "②", "③", "④", "⑤"], ensure_ascii=False),
                        "1",
                        0,
                    ),
                )
                saved_summary["question"].append(str(q_no))

            # 저장 후 지시문/공통지문과 개별 문제 ID 자동 연결
            link_shared_groups(conn, sel["year"])
            # 방금 저장한 박스 좌표도 그대로 기억해 둠
            conn.execute(
                """
                INSERT OR REPLACE INTO builder_boxes (pdf_name, page_idx, boxes_json, updated_at)
                VALUES (?, ?, ?, datetime('now', 'localtime'))
                """,
                (pdf_name, page_idx, json.dumps(boxes, ensure_ascii=False)),
            )

    return jsonify({"saved": saved_summary})

def parse_answers_from_text(raw: str):
    """정답표(문항번호 | ①~⑤ | 배점)에서 배점(2, 3)을 무시하고 1~45번 정답만 추출."""
    circle_map = {"①": "1", "②": "2", "③": "3", "④": "4", "⑤": "5"}
    found = {}

    # 1순위: 원문자(①~⑤) 바로 앞의 문항번호(1~45)만 매칭
    for q_str, ans in re.findall(
        r"(?<!\d)(0?[1-9]|[1-3]\d|4[0-5])\s*[:\.\-\t\r\n ]*([①②③④⑤])", raw
    ):
        q_no = int(q_str)
        if 1 <= q_no <= 45 and q_no not in found:
            found[q_no] = circle_map[ans]

    # 2순위: 원문자가 거의 없을 때만 숫자(1~5) 허용
    if len(found) < 10:
        for q_str, ans in re.findall(
            r"(?<!\d)(0?[1-9]|[1-3]\d|4[0-5])\s*[:\.\-\t ]+([1-5])(?!\d)", raw
        ):
            q_no = int(q_str)
            if 1 <= q_no <= 45 and q_no not in found:
                found[q_no] = ans

    return found


@app.route("/answers", methods=["GET", "POST"])
def manage_answers():
    sel = session.get("selection", {"exam": "수능", "year": 2027, "subject": "영어"})
    message = None

    with get_db() as conn:
        if request.method == "POST":
            mode = request.form.get("mode", "pdf")

            if mode == "pdf":
                file = request.files.get("answer_pdf")
                if not file or not file.filename.lower().endswith(".pdf"):
                    message = "오류: 정답지 PDF 파일을 선택해 주세요."
                else:
                    safe_name = "ans_" + re.sub(r"[^a-zA-Z0-9._-]", "_", file.filename)
                    save_path = PDF_DIR / safe_name
                    file.save(save_path)

                    full_text = []
                    with fitz.open(save_path) as doc:
                        for page in doc:
                            full_text.append(page.get_text("text"))
                    parsed = parse_answers_from_text("\n".join(full_text))

                    updated = 0
                    for q_no, ans_val in parsed.items():
                        cur = conn.execute(
                            "UPDATE passages SET answer = ? WHERE exam_year = ? AND question_no = ?",
                            (ans_val, sel["year"], q_no),
                        )
                        updated += cur.rowcount

                    if parsed:
                        message = f"정답지 PDF 반영 완료: {len(parsed)}개 추출, DB {updated}개 문항 업데이트됨."
                    else:
                        message = "PDF에서 정답 텍스트를 찾지 못했습니다(스캔본 이미지 PDF일 수 있음). 아래 텍스트 붙여넣기나 표 수정을 이용해 주세요."

            elif mode == "bulk":
                raw = request.form.get("bulk_text", "").strip()
                parsed = parse_answers_from_text(raw)
                updated = 0
                for q_no, ans_val in parsed.items():
                    cur = conn.execute(
                        "UPDATE passages SET answer = ? WHERE exam_year = ? AND question_no = ?",
                        (ans_val, sel["year"], q_no),
                    )
                    updated += cur.rowcount
                message = f"일괄 반영 완료: {updated}개 문항의 정답이 업데이트되었습니다."

            elif mode == "table":
                updated = 0
                for key, val in request.form.items():
                    if key.startswith("ans_"):
                        q_no = int(key.replace("ans_", ""))
                        ans_val = val.strip()
                        if ans_val in ("1", "2", "3", "4", "5"):
                            cur = conn.execute(
                                "UPDATE passages SET answer = ? WHERE exam_year = ? AND question_no = ?",
                                (ans_val, sel["year"], q_no),
                            )
                            updated += cur.rowcount
                message = f"개별 저장 완료: {updated}개 문항의 정답이 저장되었습니다."

        rows = conn.execute(
            """
            SELECT question_no, answer, question_type, verified
            FROM passages
            WHERE exam_year = ? AND question_no >= 1
            ORDER BY question_no ASC
            """,
            (sel["year"],),
        ).fetchall()

    return render_template("answers.html", sel=sel, rows=rows, message=message)

if __name__ == "__main__":
    init_sample_db()
    app.run(debug=True, host="127.0.0.1", port=5000)