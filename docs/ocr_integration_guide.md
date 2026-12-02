# OCR integration

The OCR team converts each real scanned answer sheet into the engine's normalized evidence JSON. The schema describes **observations**, not school approval or grading instructions.

## Supported input

The exact schema is `schemas/gradified.normalized_answer_evidence.v1.schema.json`. A complete example is supplied at [examples/ocr_evidence_sample.json](examples/ocr_evidence_sample.json), with a runnable parser check at [examples/ocr_admission_demo.py](examples/ocr_admission_demo.py).

```sh
PYTHONPATH=src:. python docs/examples/ocr_admission_demo.py
```

On Windows CMD:

```bat
set "PYTHONPATH=src;."
python docs\examples\ocr_admission_demo.py
```

The example uses invented *sample IDs* only to demonstrate parsing. They do not represent a real school, an authorized paper, a live OCR confidence calibration or grading readiness.

## Mapping rules

1. Obtain submission, paper, question and page associations from trusted capture and backend records. Do not guess a student's identity from handwriting content.
2. Preserve every block's `block_id`, `type`, `state`, `reading_order`, `page` and real location status. `CROSSED_OUT` and `UNCERTAIN` must not silently become `ACTIVE`.
3. Set `confidence_status` to `UNAVAILABLE` with `confidence: null` when the OCR process has no confidence value. Never manufacture a score.
4. Use `FIGURE` for image regions and `MATH` for observed mathematical work; neither implies those answers are eligible for automatic grading.
5. Retain actual source artifact reference and OCR run provenance. The parser records a hash of the admitted raw bytes.
6. Call `parse_normalized_evidence_payload` with **backend-owned** `NormalizedEvidenceAdmissionPolicy`. Limit raw upload size, decompression and concurrent processing upstream as well.
7. Bind admitted evidence to the real approved question through the preparation/binding path before any supported evaluator is invoked.

`AdmittedNormalizedEvidence` is constructed only through the parser; do not instantiate it in adapters. A syntactically valid payload may still be rejected because it refers to the wrong submission, paper or approved question.

## Acceptance cases

Test a genuine OCR scan, wrong submission ID, duplicated block, large content, crossed-out work, missing confidence, unknown region and swapped question. Record the actual mapping errors. A schema check alone is not a handwriting-recognition benchmark.

See [Evidence and question binding](evidence_and_question_binding.md).

## Merged OCR & Backend Adapter (`mistral-extractor` + `backend/`)

When running the full-stack application (`backend/` + `frontend/`), OCR extraction and grading engine routing are wired through:

| Component | File | Responsibility & Failure Points |
|---|---|---|
| **Django settings & env** | `backend/grad_backend/settings.py` | Adds `src/` and `mistral-extractor/` to `sys.path`; loads `MISTRAL_API_KEY` from `mistral-extractor/.env` or root `.env`. |
| **Two-pass Mistral OCR** | `mistral-extractor/mistral_two_pass_extractor.py` | `extract_document_bytes` runs Pass 1 (`mistral-ocr-latest`) and Pass 2 (`mistral-medium-latest`, configurable via `MISTRAL_VISION_MODEL`) using the exam `expected_questions` blueprint. `qa_pairs_to_normalized_evidence` maps `qa_pairs` (+ `_fallback_extract_missing_from_markdown` for missed inline MCQs/blocks) to Wire v1 JSON. |
| **Backend grading service** | `backend/api/grading_service.py` | `grade_submission_with_ocr_engine` admits Wire v1 via `parse_normalized_evidence_payload`, then routes `CHOICE` -> `evaluate_single_select_choice`, `NUMERIC` -> `evaluate_numeric_scalar`, `DIRECT` -> `DirectTextSemanticEvaluator` (`_MistralDirectSemanticProvider`, or offline `rapidfuzz` fallback), and totals via `reduce_question` + `exact_sum`. |

### Quick Verification Commands

```sh
# 1. Install backend + OCR dependencies
python -m pip install -r backend/requirements.txt

# 2. Run Django API & OCR/semantic integration tests
cd backend && python manage.py test api

# 3. Run grading engine unit/contract/integration tests
PYTHONPATH=src:. python -m pytest -q --ignore=tests/property
```
