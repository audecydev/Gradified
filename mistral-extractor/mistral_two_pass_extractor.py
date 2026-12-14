import base64
import json
import os
import re
import time
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from mistralai.client import Mistral

DEFAULT_OCR_MODEL = os.environ.get("MISTRAL_OCR_MODEL", "mistral-ocr-latest")
DEFAULT_VISION_MODEL = os.environ.get("MISTRAL_VISION_MODEL", "mistral-medium-latest")

# System prompt for the Pass 2 Semantic Router (Vision Model)
SYSTEM_PROMPT = """
You are an expert academic grading assistant equipped with vision capabilities. 
Your job is to read the raw Markdown transcribed from a student's assignment PDF, LOOK at the provided images, and restructure the data into a strict JSON format.

The document contains questions, answers, math equations, and diagrams. 

You must map EVERY question/item to its corresponding answer.
CRITICAL EXTRACTION RULES:
1. Do NOT skip or merge compact/inline answers (for example: "1(b) 2(c) 3(b)", "1-B, 2-C", "Q1: A, Q2: D", or Markdown table rows). Each numbered or labeled question MUST be emitted as its own separate object in "qa_pairs".
2. If an expected question list is provided in the prompt, check the entire document (including inline MCQ groups, tables, unnumbered sequential answers under section headers like "A1. MCQs", and out-of-order sections) and emit an entry for every expected question ID that has an answer or blank marker in the document.
3. For blank/unanswered questions, set "answer_text" to "".

Output ONLY a JSON object matching this schema:
{
    "student_name": "Name of the student (if found, else null)",
    "qa_pairs": [
        {
            "question_number": "e.g., Q1, 2, 3a",
            "question_text": "The extracted question text (or empty string if only answer is present)",
            "answer_text": "The student's extracted answer, preserving any $$ math equations",
            "graphs_or_diagrams_referenced": ["List EXACT image filenames (e.g. 'img-0.jpeg') ONLY IF you visually confirm the image belongs to this question AND its markdown tag physically appears in the text."]
        }
    ]
}
IMPORTANT: Since you are outputting JSON, you MUST double-escape all backslashes in LaTeX equations (e.g., output \\frac instead of \\frac, \\text instead of \\text, etc.) so the JSON parser does not corrupt them!
"""


def _resolve_api_key(api_key: Optional[str] = None) -> str:
    if api_key:
        return api_key
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"), override=False)
    load_dotenv(override=False)
    key = os.getenv("MISTRAL_API_KEY", "").strip()
    if not key:
        raise ValueError("MISTRAL_API_KEY not found in environment or .env")
    return key


def _detect_mime_type(content: bytes, filename: str = "") -> str:
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    lower = filename.lower()
    if lower.endswith(".png") or content.startswith(b"\x89PNG"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    return "image/jpeg"


def extract_document_bytes(
    content: bytes,
    filename: str = "document.pdf",
    api_key: Optional[str] = None,
    output_image_dir: Optional[str] = None,
    ocr_model: str = DEFAULT_OCR_MODEL,
    vision_model: str = DEFAULT_VISION_MODEL,
    expected_questions: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Two-pass Mistral OCR + Vision Q&A extraction from raw PDF or image bytes.

    Pass 1: mistral-ocr-latest -> Markdown + extracted diagram images.
    Pass 2: mistral-medium-latest (vision) -> structured JSON with qa_pairs.
    """
    resolved_key = _resolve_api_key(api_key)
    client = Mistral(api_key=resolved_key)
    mime = _detect_mime_type(content, filename)
    doc_basename = os.path.splitext(os.path.basename(filename or "document"))[0]

    # ---------------------------------------------------------
    # PASS 1: OCR Extraction (Document -> Markdown + Diagrams)
    # ---------------------------------------------------------
    if mime == "application/pdf":
        uploaded_file = client.files.upload(
            file={"file_name": os.path.basename(filename or "document.pdf"), "content": content},
            purpose="ocr",
        )
        signed_url = client.files.get_signed_url(file_id=uploaded_file.id).url
        document_payload: Dict[str, Any] = {"type": "document_url", "document_url": signed_url}
    else:
        b64_doc = base64.b64encode(content).decode("ascii")
        document_payload = {"type": "image_url", "image_url": f"data:{mime};base64,{b64_doc}"}

    ocr_response = client.ocr.process(
        model=ocr_model,
        document=document_payload,
        include_image_base64=True,
    )

    pages = getattr(ocr_response, "pages", []) or []
    full_markdown = "\n\n".join([page.markdown for page in pages])

    extracted_images: List[Dict[str, str]] = []
    if output_image_dir:
        os.makedirs(output_image_dir, exist_ok=True)

    for page in pages:
        for img in getattr(page, "images", None) or []:
            old_id = img.id
            new_id = f"{doc_basename}_{old_id}"
            new_filename = f"{new_id}.jpeg" if not new_id.endswith(".jpeg") else new_id
            full_markdown = full_markdown.replace(old_id, new_id)

            raw_b64 = getattr(img, "image_base64", None)
            if raw_b64:
                pure_b64 = raw_b64.split(",", 1)[1] if "," in raw_b64 else raw_b64
                if output_image_dir:
                    img_path = os.path.join(output_image_dir, new_filename)
                    with open(img_path, "wb") as img_file:
                        img_file.write(base64.b64decode(pure_b64))
                data_uri = raw_b64 if raw_b64.startswith("data:image") else f"data:image/jpeg;base64,{pure_b64}"
                extracted_images.append({"filename": new_filename, "data_uri": data_uri})

    # ---------------------------------------------------------
    # PASS 2: Semantic Routing (Markdown + Images -> Structured JSON)
    # ---------------------------------------------------------
    blueprint_hint = ""
    if expected_questions:
        items_desc = ", ".join(
            f"{q.get('question_id', '')} ({q.get('type', 'DIRECT')})"
            for q in expected_questions
            if q.get("question_id")
        )
        if items_desc:
            blueprint_hint = (
                f"\n\nExpected Exam Questions Blueprint: {items_desc}.\n"
                "Make sure EVERY expected question present in the OCR markdown (including inline MCQ answers like '1(b) 2(c)' or '1-B, 2-C') "
                "is extracted as its own entry in qa_pairs using its exact question_id."
            )

    user_content: List[Dict[str, Any]] = [
        {
            "type": "text",
            "text": f"Here is the raw OCR markdown to parse:\n\n{full_markdown}{blueprint_hint}\n\nHere are the extracted images:",
        }
    ]
    for item in extracted_images:
        user_content.append({"type": "image_url", "image_url": item["data_uri"]})

    chat_response = client.chat.complete(
        model=vision_model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    )

    structured_json_string = chat_response.choices[0].message.content
    parsed_json = json.loads(structured_json_string)
    if not isinstance(parsed_json, dict):
        parsed_json = {"student_name": None, "qa_pairs": []}

    parsed_json.setdefault("student_name", None)
    parsed_json.setdefault("qa_pairs", [])
    parsed_json["raw_markdown"] = full_markdown
    parsed_json["page_count"] = len(pages)
    parsed_json["extracted_image_files"] = [item["filename"] for item in extracted_images]
    return parsed_json


def _normalize_q_key(label: str) -> str:
    """Normalizes question labels like 'Q1.', '1)', 'q01' -> '1' for matching."""
    cleaned = re.sub(r'^(?:q(?:uestion)?\s*[:.\-]?\s*)', '', str(label).strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r'[.):]+$', '', cleaned).strip()
    if cleaned.isdigit():
        return str(int(cleaned))
    return cleaned.lower()


def _fallback_extract_missing_from_markdown(
    raw_markdown: str,
    missing_norm_to_qid: Dict[str, str],
) -> Dict[str, str]:
    """General fallback for compact inline MCQs or numbered blocks missed by Pass 2."""
    recovered: Dict[str, str] = {}
    if not raw_markdown or not missing_norm_to_qid:
        return recovered

    # 1. Compact inline items on short/MCQ lines: e.g. "1(b) 2(c)", "1-B, 2-C", "Q1: A"
    inline_re = re.compile(
        r'(?<!\w)(?:Q(?:uestion)?\s*[:.\-]?\s*)?(\d{1,3})\s*(?:\(\s*([A-Da-d])\s*\)|[\.\:\-\)]\s*\(?([A-Da-d])\)?(?=\s|$|[,;]))',
        re.IGNORECASE,
    )
    for m in inline_re.finditer(raw_markdown):
        norm = _normalize_q_key(m.group(1))
        opt = (m.group(2) or m.group(3) or "").upper()
        if norm in missing_norm_to_qid and opt:
            qid = missing_norm_to_qid[norm]
            recovered.setdefault(qid, f"Option {opt}")

    # 2. Numbered block fallback for any still-missing IDs
    still_missing = {k: v for k, v in missing_norm_to_qid.items() if v not in recovered}
    if still_missing:
        block_re = re.compile(
            r'(?m)^[ \t]*(?:Question|Q|Ans|Answer)?[ \t]*(\d{1,3})[ \t\.\:\)\-\]]+[ \t]*(.*)$',
            re.IGNORECASE,
        )
        matches = list(block_re.finditer(raw_markdown))
        for idx, m in enumerate(matches):
            norm = _normalize_q_key(m.group(1))
            if norm not in still_missing:
                continue
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_markdown)
            inline_part = m.group(2).strip()
            body_part = raw_markdown[start:end].strip()
            combined = "\n".join(p for p in (inline_part, body_part) if p).strip()
            if combined:
                recovered[still_missing[norm]] = combined

    return recovered


def qa_pairs_to_normalized_evidence(
    extracted: Dict[str, Any],
    submission_ref: str,
    question_ids: Optional[List[str]] = None,
    ocr_provenance: str = "mistral-ocr-two-pass-v1",
) -> bytes:
    """
    Converts Mistral two-pass extraction output into Gradified Normalized Evidence Wire v1 JSON bytes.
    """
    qa_pairs = extracted.get("qa_pairs") or []
    target_by_norm: Dict[str, str] = {}
    if question_ids:
        for qid in question_ids:
            target_by_norm[_normalize_q_key(qid)] = qid

    answers_by_qid: Dict[str, Dict[str, Any]] = {}
    for idx, pair in enumerate(qa_pairs, start=1):
        if not isinstance(pair, dict):
            continue
        raw_qnum = str(pair.get("question_number") or f"Q{idx}").strip()
        norm_key = _normalize_q_key(raw_qnum)
        qid = target_by_norm.get(norm_key, raw_qnum)
        answer_text = (pair.get("answer_text") or "").strip()
        diagrams = [str(d).strip() for d in (pair.get("graphs_or_diagrams_referenced") or []) if d]

        if qid not in answers_by_qid:
            answers_by_qid[qid] = {"text_parts": [], "diagrams": []}
        if answer_text:
            answers_by_qid[qid]["text_parts"].append(answer_text)
        answers_by_qid[qid]["diagrams"].extend(diagrams)

    # Safety net: if any expected question_id has no answer text, check raw_markdown
    if question_ids and extracted.get("raw_markdown"):
        missing_norm_to_qid = {
            _normalize_q_key(qid): qid
            for qid in question_ids
            if not (answers_by_qid.get(qid, {}).get("text_parts"))
        }
        if missing_norm_to_qid:
            recovered = _fallback_extract_missing_from_markdown(
                extracted["raw_markdown"], missing_norm_to_qid
            )
            for qid, text in recovered.items():
                answers_by_qid.setdefault(qid, {"text_parts": [], "diagrams": []})["text_parts"].append(text)

    ordered_qids = list(question_ids) if question_ids else list(answers_by_qid.keys())
    for qid in answers_by_qid:
        if qid not in ordered_qids:
            ordered_qids.append(qid)

    questions_list: List[Dict[str, Any]] = []
    for qid in ordered_qids:
        entry = answers_by_qid.get(qid, {"text_parts": [], "diagrams": []})
        combined_text = "\n".join(entry["text_parts"]).strip()
        blocks: List[Dict[str, Any]] = [
            {
                "block_id": f"{qid}-block-1",
                "type": "TEXT",
                "content": combined_text,
                "language": "en",
                "confidence": 0.95 if combined_text else None,
                "confidence_status": "PRESENT" if combined_text else "UNAVAILABLE",
                "state": "ACTIVE",
                "page": 1,
                "location": {"status": "UNAVAILABLE", "bbox": None},
                "reading_order": 1,
                "asset_ref": None,
            }
        ]
        for d_idx, diag_ref in enumerate(entry["diagrams"], start=2):
            blocks.append(
                {
                    "block_id": f"{qid}-block-{d_idx}",
                    "type": "FIGURE",
                    "content": "",
                    "language": None,
                    "confidence": None,
                    "confidence_status": "UNAVAILABLE",
                    "state": "ACTIVE",
                    "page": 1,
                    "location": {"status": "UNAVAILABLE", "bbox": None},
                    "reading_order": d_idx,
                    "asset_ref": diag_ref,
                }
            )
        questions_list.append(
            {
                "question_id": qid,
                "answer_scope_ref": f"scope-{qid}",
                "blocks": blocks,
                "warnings": [],
            }
        )

    payload_dict = {
        "schema_version": "1",
        "submission_ref": submission_ref,
        "ocr_provenance": ocr_provenance,
        "questions": questions_list,
    }
    return json.dumps(payload_dict, separators=(",", ":")).encode("utf-8")


def extract_assignment(pdf_filename: str) -> Optional[Dict[str, Any]]:
    """CLI-compatible wrapper that extracts a PDF on disk and writes _mapped_results.json."""
    if not os.path.exists(pdf_filename):
        print(f"Error: Could not find {pdf_filename} in the current directory.")
        return None

    try:
        print(f"[PASS 1 & 2] Processing '{pdf_filename}' with {DEFAULT_OCR_MODEL} + {DEFAULT_VISION_MODEL}...")
        with open(pdf_filename, "rb") as f:
            content = f.read()
        pdf_dir = os.path.dirname(pdf_filename) or "."
        parsed_json = extract_document_bytes(
            content=content,
            filename=os.path.basename(pdf_filename),
            output_image_dir=pdf_dir,
        )
        output_filename = pdf_filename.replace(".pdf", "_mapped_results.json")
        with open(output_filename, "w", encoding="utf-8") as f:
            json.dump(parsed_json, f, indent=4, ensure_ascii=False)
        print(f"Success! Mapped Q&A results saved to '{output_filename}'")
        return parsed_json
    except Exception as e:
        print(f"An error occurred: {e}")
        return None


def batch_process_folder(target_folder: str) -> None:
    """Recursively processes all PDFs in the given folder."""
    if not os.path.exists(target_folder):
        print(f"Error: Target folder '{target_folder}' does not exist.")
        return

    pdfs_to_process = []
    for root, _, files in os.walk(target_folder):
        for file in files:
            if file.lower().endswith(".pdf"):
                pdfs_to_process.append(os.path.join(root, file))

    if not pdfs_to_process:
        print(f"No PDFs found in '{target_folder}'.")
        return

    print(f"Found {len(pdfs_to_process)} PDFs to process in '{target_folder}'. Starting batch job...\n")

    for idx, pdf_path in enumerate(pdfs_to_process, start=1):
        output_json = pdf_path.replace(".pdf", "_mapped_results.json")
        if os.path.exists(output_json):
            print(f"[{idx}/{len(pdfs_to_process)}] Skipping '{pdf_path}', already processed.")
            continue

        print(f"[{idx}/{len(pdfs_to_process)}] Processing '{pdf_path}'...")
        extract_assignment(pdf_path)
        print("-" * 50)
        time.sleep(5)

    print("All PDFs processed successfully!")


if __name__ == "__main__":
    PILOT_FOLDER = "PILOT RUN 2 { 50 COPIES }"
    batch_process_folder(PILOT_FOLDER)
