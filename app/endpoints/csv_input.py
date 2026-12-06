"""Bounded CSV transport parsing into validated FAQ content records."""

import csv
import io

from fastapi import HTTPException, Request
from pydantic import ValidationError

from app.domain.records import FAQContent
from app.schemas.faq import FAQInput

MAX_CSV_BYTES = 48 * 1024
MAX_CSV_ROWS = 300


async def _read_csv_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_CSV_BYTES:
            raise HTTPException(status_code=413, detail="CSV file exceeds 48 KiB")
    return bytes(body)


def parse_faq_csv(body: bytes) -> list[FAQContent]:
    """Validate the complete upload before an application service stages writes."""
    try:
        text = body.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = reader.fieldnames or []
        required_headers = {"question", "answer", "category"}
        allowed_headers = required_headers | {"is_published"}
        if (
            len(headers) != len(set(headers))
            or not required_headers.issubset(headers)
            or not set(headers).issubset(allowed_headers)
        ):
            raise HTTPException(
                status_code=422,
                detail="CSV headers must be question, answer, category, and optional is_published",
            )
        rows = list(reader)
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=422, detail="CSV must use UTF-8 encoding"
        ) from None
    except csv.Error:
        raise HTTPException(status_code=422, detail="CSV file is malformed") from None

    if not rows:
        raise HTTPException(status_code=422, detail="CSV contains no rows")
    if len(rows) > MAX_CSV_ROWS:
        raise HTTPException(
            status_code=413, detail=f"CSV may contain at most {MAX_CSV_ROWS} rows"
        )

    candidates: list[FAQContent] = []
    for row_number, row in enumerate(rows, start=2):
        if None in row or any(row.get(key) is None for key in required_headers):
            raise HTTPException(
                status_code=422, detail=f"Invalid columns on CSV row {row_number}"
            )
        raw_published = (row.get("is_published") or "true").strip().lower()
        if raw_published not in {"true", "false", "1", "0", "yes", "no"}:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid is_published value on CSV row {row_number}",
            )
        try:
            item = FAQInput.model_validate(
                {
                    "question": row["question"].strip(),
                    "answer": row["answer"].strip(),
                    "category": row["category"].strip(),
                    "is_published": raw_published in {"true", "1", "yes"},
                }
            )
        except ValidationError:
            raise HTTPException(
                status_code=422, detail=f"Invalid FAQ data on CSV row {row_number}"
            ) from None
        candidates.append(FAQContent(**item.model_dump()))
    return candidates
