import ezdxf
import uuid
import logging
from typing import List, Dict

logger = logging.getLogger(__name__)

def extract_circles_from_dxf(dxf_path: str) -> List[Dict]:
    """
    Extracts CIRCLE entities from a DXF file.
    
    Returns:
        List[Dict]: A list of circles with id, type, center, radius, and layer.
    """
    circles = []
    try:
        doc = ezdxf.readfile(dxf_path)
        msp = doc.modelspace()
        
        for entity in msp.query('CIRCLE'):
            circle_data = {
                "id": str(uuid.uuid4()),
                "type": "circle",
                "center": {
                    "x": float(entity.dxf.center.x),
                    "y": float(entity.dxf.center.y)
                },
                "radius": float(entity.dxf.radius),
                "layer": str(entity.dxf.layer)
            }
            circles.append(circle_data)
            
        logger.info(f"Successfully extracted {len(circles)} circles from {dxf_path}")
    except Exception as e:
        logger.error(f"Failed to extract circles from DXF {dxf_path}: {str(e)}")
        raise e
        
    return circles
