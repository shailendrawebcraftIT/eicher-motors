import logging
import os
from pathlib import Path
from uuid import uuid4

from bson import ObjectId
from fastapi import HTTPException, UploadFile, status

from app.models.documents import (
    original_map_document,
    uploaded_map_document,
    validation_result_document,
)
from app.core.config import get_settings
from app.services.ocr_service import get_pipeline_service

logger = logging.getLogger(__name__)
settings = get_settings()


class MapService:
    def __init__(self, db):
        self.db = db
        self.pipeline = get_pipeline_service()

    async def _save_upload_file(self, upload: UploadFile, upload_root: Path, kind: str) -> Path:
        ext = os.path.splitext(upload.filename or '')[-1].lower()
        if ext != '.pdf':
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Only PDF files are supported')

        target_dir = upload_root / kind
        target_dir.mkdir(parents=True, exist_ok=True)
        file_path = target_dir / f"{uuid4()}_{upload.filename}"

        content = await upload.read()
        if not content:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Empty file upload')
        max_size = settings.max_upload_size_mb * 1024 * 1024
        if len(content) > max_size:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f'File exceeds {settings.max_upload_size_mb} MB limit',
            )

        with open(file_path, 'wb') as f:
            f.write(content)

        return file_path

    async def upload_original_map(self, upload: UploadFile, owner_id: str, upload_root: Path) -> dict:
        file_path = await self._save_upload_file(upload, upload_root, 'originals')

        logger.info('Processing original map: %s', file_path.name)
        structured = self.pipeline.parse_pdf(file_path, trace_id=f'orig_{uuid4().hex}')

        doc = original_map_document(filename=file_path.name, owner_id=owner_id, structured_data=structured)
        result = await self.db.original_maps.insert_one(doc)
        return {
            'id': str(result.inserted_id),
            'filename': file_path.name,
            'created_at': doc['created_at'],
        }

    async def validate_uploaded_map(self, upload: UploadFile, user_id: str, upload_root: Path) -> dict:
        reference = await self.db.original_maps.find_one(sort=[('created_at', -1)])
        if not reference:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail='No original map reference found. Upload original map first.',
            )

        file_path = await self._save_upload_file(upload, upload_root, 'candidate_uploads')

        logger.info('Processing uploaded map: %s', file_path.name)
        structured = self.pipeline.parse_pdf(file_path, trace_id=f'user_{uuid4().hex}')
        uploaded_doc = uploaded_map_document(filename=file_path.name, user_id=user_id, structured_data=structured)
        uploaded_result = await self.db.uploaded_maps.insert_one(uploaded_doc)

        comparison = self.pipeline.compare(reference['structured_data'], structured)
        
        summary = comparison.get('summary', {'matched': 0, 'missing': 0, 'extra': 0})
        logger.info("Geometric Analysis complete. Matched: %d, Missing: %d, Extra: %d", 
                    summary['matched'], summary['missing'], summary['extra'])
        
        validation_doc = validation_result_document(
            user_id=user_id,
            original_map_id=str(reference['_id']),
            uploaded_map_id=str(uploaded_result.inserted_id),
            summary=summary,
            diff_entities=comparison.get('diff_entities', []),
            message="Geometric drawing comparison processed."
        )
        await self.db.validation_results.insert_one(validation_doc)

        return {
            'summary': summary,
            'diff_entities': comparison.get('diff_entities', []),
            'visual': comparison.get('visual'),
            'classified_dimensions': structured.get('classified_dimensions', []),
            'global_rules': structured.get('global_rules', {}),
        }

    async def validation_history(self, user_id: str) -> list[dict]:
        cursor = self.db.validation_results.find({'user_id': user_id}).sort('created_at', -1).limit(50)
        docs = await cursor.to_list(length=50)
        response = []
        for item in docs:
            response.append(
                {
                    'id': str(item['_id']),
                    'summary': item.get('summary', {'matched': 0, 'missing': 0, 'extra': 0}),
                    'message': item.get('message', 'Geometric Analysis processed'),
                    'created_at': item['created_at'],
                }
            )
        return response
