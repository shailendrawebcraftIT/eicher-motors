import os
import shutil
from typing import Dict, Any
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
from app.services.dxf_extractor import extract_circles_from_dxf
from app.services.drawing_service import DrawingService
from app.db.mongodb import get_db
from app.core.config import get_settings

router = APIRouter(tags=["DXF"])
settings = get_settings()

@router.post("/extract-dxf")
async def extract_dxf(
    file: UploadFile = File(...),
    db = Depends(get_db)
) -> Dict[str, Any]:
    """
    Endpoint to extract circle entities from an uploaded DXF file and persist them.
    """
    if not file.filename.lower().endswith('.dxf'):
        raise HTTPException(status_code=400, detail="Only DXF files are supported.")
    
    # Create temporary directory for processing
    tmp_dir = settings.upload_path() / "tmp" / "dxf"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    
    file_path = tmp_dir / file.filename
    drawing_service = DrawingService(db)
    
    try:
        # Save uploaded file
        with file_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        # 1. Extract entities
        circles = extract_circles_from_dxf(str(file_path))
        
        # 2. Persist to MongoDB
        drawing_id = await drawing_service.store_drawing(
            file_name=file.filename,
            drawing_type="baseline", # Defaulting to baseline for now as per task context
            units="mm",
            entities=circles
        )
        
        return {
            "drawing_id": drawing_id,
            "entity_count": len(circles),
            "first_5_entities": circles[:5],
            "message": "Extraction and storage successful"
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing DXF: {str(e)}")
    finally:
        # Cleanup
        if file_path.exists():
            os.remove(file_path)
