import json
import os
import time
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from PIL import Image

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
PROMPT_PATH = BASE_DIR / "prompts.txt"
EXAMPLE_PROMPT_PATH = BASE_DIR / "prompts.example.txt"


def _load_system_prompt() -> str:
    if PROMPT_PATH.exists():
        return PROMPT_PATH.read_text(encoding="utf-8").strip()
    if EXAMPLE_PROMPT_PATH.exists():
        return EXAMPLE_PROMPT_PATH.read_text(encoding="utf-8").strip()
    raise FileNotFoundError(
        "prompts.txt 파일이 없습니다. prompts.example.txt를 복사해 prompts.txt로 이름을 바꾼 뒤 내용을 채워 주세요."
    )


SYSTEM_PROMPT = _load_system_prompt()

def _analyze_with_gemini(
    q_no: int,
    answer: str,
    image_paths: List[Path],
    fallback_text: str = "",
    script_image_path: Optional[Path] = None,
    script_text: str = "",
) -> dict:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or "여기에_" in api_key:
        raise ValueError(".env 파일의 GEMINI_API_KEY를 설정해 주세요.")

    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(api_key=api_key)

    contents = []
    for p in image_paths:
        if p and p.exists():
            contents.append(Image.open(p))

    has_script_image = bool(script_image_path and script_image_path.exists())
    if has_script_image:
        contents.append(Image.open(script_image_path))

    user_prompt = (
        f"문항 번호: {q_no}번\n"
        f"확정 정답: {answer}번\n"
        "위 이미지(공통 지시문/공통 지문/개별 문제)를 꼼꼼히 읽고, "
        "특히 sentence_by_sentence(한 문장씩)와 chunk_by_chunk(의미 단위 한 구문씩)를 "
        "지문(또는 듣기 대본) 처음부터 끝까지 빠짐없이 순서대로 나누어 JSON으로 반환하세요.\n"
    )

    if has_script_image or script_text:
        user_prompt += (
            "\n[중요: 듣기 평가 문항]\n"
            "이 문항에는 듣기 영어 대본이 포함되어 있습니다. "
            "마지막에 첨부된 대본 이미지(및 아래 대본 텍스트)를 반드시 본문 지문으로 삼아 "
            "어휘, 표현, 번역, 한 문장씩/의미 단위 끊어읽기, 정답 근거(evidence_en/ko)를 모두 작성하세요.\n"
        )
        if script_text:
            user_prompt += f"\n[듣기 대본 텍스트]\n{script_text.strip()}\n"

    if fallback_text:
        user_prompt += f"\n[참고용 텍스트(이미지 판독 보조)]\n{fallback_text}\n"

    contents.append(user_prompt)

    response = None
    for attempt in range(1, 4):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            break
        except errors.ServerError:
            if attempt == 3:
                raise
            wait = attempt * 5
            print(f"[503 재시도 {attempt}/3] {wait}초 후 다시 요청합니다...")
            time.sleep(wait)

    return json.loads(response.text)


def analyze_question(
    q_no: int,
    answer: str,
    image_paths: List[Path],
    fallback_text: str = "",
    script_image_path: Optional[Path] = None,
    script_text: str = "",
) -> dict:
    provider = os.getenv("LLM_PROVIDER", "gemini").lower()
    if provider == "gemini":
        return _analyze_with_gemini(
            q_no=q_no,
            answer=answer,
            image_paths=image_paths,
            fallback_text=fallback_text,
            script_image_path=script_image_path,
            script_text=script_text,
        )
    raise NotImplementedError(f"아직 지원하지 않는 LLM_PROVIDER입니다: {provider}")