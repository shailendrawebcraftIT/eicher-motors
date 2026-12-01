from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def user_document(email: str, hashed_password: str, role: str) -> dict[str, Any]:
    return {
        'email': email.lower(),
        'hashed_password': hashed_password,
        'role': role,
        'created_at': utc_now(),
    }


def original_map_document(filename: str, owner_id: str, structured_data: dict[str, Any]) -> dict[str, Any]:
    return {
        'filename': filename,
        'owner_id': owner_id,
        'structured_data': structured_data,
        'created_at': utc_now(),
    }


def uploaded_map_document(filename: str, user_id: str, structured_data: dict[str, Any]) -> dict[str, Any]:
    return {
        'filename': filename,
        'user_id': user_id,
        'structured_data': structured_data,
        'created_at': utc_now(),
    }


def validation_result_document(
    user_id: str,
    original_map_id: str,
    uploaded_map_id: str,
    summary: dict[str, int],
    diff_entities: list[dict[str, Any]],
    message: str = "Drawing Comparison Result",
    raw_diff: str = ""
) -> dict[str, Any]:
    return {
        'user_id': user_id,
        'original_map_id': original_map_id,
        'uploaded_map_id': uploaded_map_id,
        'summary': summary,
        'diff_entities': diff_entities,
        'message': message,
        'raw_diff': raw_diff,
        'created_at': utc_now(),
    }


def drawing_document(
    file_name: str,
    drawing_type: str,
    units: str,
    entity_counts: dict[str, int],
    entities: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        'file_name': file_name,
        'type': drawing_type,
        'units': units,
        'entity_counts': entity_counts,
        'entities': entities,
        'created_at': utc_now(),
    }
