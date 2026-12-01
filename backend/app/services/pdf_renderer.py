import os
import fitz  # PyMuPDF
import tempfile
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

def render_pdf_to_image(pdf_path: str, zoom: float = 3.0) -> str:
    """
    Renders the first page of a PDF to a high-resolution PNG image.
    
    Args:
        pdf_path: Path to the source PDF file.
        zoom: Zoom factor for high-resolution rendering (default 3.0).
        
    Returns:
        Absolute path to the generated PNG image.
    """
    try:
        # 1. Open document
        doc = fitz.open(pdf_path)
        if len(doc) == 0:
            raise ValueError(f"PDF file is empty: {pdf_path}")
            
        # 2. Get first page
        page = doc[0]
        rect = page.rect
        width, height = rect.width, rect.height
        
        # 3. Create zoom matrix with safety check
        # If the PDF is already huge (e.g. A0 size at high zoom), we might hit pixel limits.
        # We target a reasonable max dimension (e.g., 8000px) to keep OpenCV happy.
        target_max_dim = 8000
        current_max_dim = max(width, height) * zoom
        
        if current_max_dim > target_max_dim:
            adjusted_zoom = target_max_dim / max(width, height)
            logger.info(f"PDF dimensions too large ({width}x{height}), adjusting zoom from {zoom} to {adjusted_zoom:.2f}")
            zoom = adjusted_zoom

        # Fallback: Set OpenCV environment variable in current process if not already set
        os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = str(1000000000)

        matrix = fitz.Matrix(zoom, zoom)

        # 4. Render to pixmap with white background (preserve original PDF colors)
        # colorspace=fitz.csRGB ensures RGB color space
        # alpha=False removes transparency
        pix = page.get_pixmap(matrix=matrix, alpha=False, colorspace=fitz.csRGB)
        
        # 5. Save to temporary file
        # We use a persistent temp file path that the caller can manage/upload
        temp_dir = tempfile.gettempdir()
        filename = f"pdf_render_{os.path.basename(pdf_path)}_{fitz.get_pdf_now()}.png"
        output_path = os.path.join(temp_dir, filename)
        
        pix.save(output_path)
        doc.close()
        
        logger.info(f"Rendered first page of {pdf_path} to {output_path} (zoom={zoom})")
        return output_path
        
    except Exception as e:
        logger.exception(f"Failed to render PDF {pdf_path}: {e}")
        raise

if __name__ == "__main__":
    # Simple test if run directly
    import sys
    if len(sys.argv) > 1:
        test_pdf = sys.argv[1]
        try:
            out = render_pdf_to_image(test_pdf)
            print(f"Success: {out}")
        except Exception as err:
            print(f"Error: {err}")
