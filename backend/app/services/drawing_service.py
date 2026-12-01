import logging
from typing import Any
from app.models.documents import drawing_document

logger = logging.getLogger(__name__)

class DrawingService:
    def __init__(self, db):
        self.db = db

    async def store_drawing(
        self, 
        file_name: str, 
        drawing_type: str, 
        units: str, 
        entities: list[dict[str, Any]]
    ) -> str:
        """
        Persists extracted drawing entities into MongoDB.
        """
        entity_counts = {
            "circle": len([e for e in entities if e.get("type") == "circle"])
        }
        
        doc = drawing_document(
            file_name=file_name,
            drawing_type=drawing_type,
            units=units,
            entity_counts=entity_counts,
            entities=entities
        )
        
        try:
            result = await self.db.drawings.insert_one(doc)
            drawing_id = str(result.inserted_id)
            logger.info(f"Successfully stored drawing {drawing_id} for file {file_name}")
            return drawing_id
        except Exception as e:
            logger.error(f"Failed to store drawing in MongoDB: {str(e)}")
            raise e
