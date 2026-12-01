import cv2
import numpy as np
import os
import tempfile
import logging

logger = logging.getLogger(__name__)

def compute_visual_diff(base_img_path: str, aligned_img_path: str, base_visual_path: str = None, aligned_visual_path: str = None) -> tuple[str, list[dict]]:
    """
    Computes a visual diff between two aligned images and classifies changes as Removed or Added.

    Args:
        base_img_path: Path to the original reference image (for diff computation).
        aligned_img_path: Path to the aligned candidate image (for diff computation).
        base_visual_path: Path to the original image for visualization (optional, defaults to base_img_path).
        aligned_visual_path: Path to the aligned image for visualization (optional, defaults to aligned_img_path).

    Returns:
        Tuple of (image_path, metadata_list) where metadata contains classified differences.
    """
    try:
        # 1. Load images for diff computation
        base_img = cv2.imread(base_img_path)
        aligned_img = cv2.imread(aligned_img_path)

        # Load visualization images (original drawings, not edges)
        if base_visual_path:
            base_visual = cv2.imread(base_visual_path)
        else:
            base_visual = base_img.copy()

        if aligned_visual_path:
            aligned_visual = cv2.imread(aligned_visual_path)
        else:
            aligned_visual = aligned_img.copy()
        
        if base_img is None or aligned_img is None:
            raise ValueError("Could not load one or both images.")
            
        # Ensure they are the same size
        if base_img.shape != aligned_img.shape:
            aligned_img = cv2.resize(aligned_img, (base_img.shape[1], base_img.shape[0]))

        # 2. Convert to grayscale 
        base_gray = cv2.cvtColor(base_img, cv2.COLOR_BGR2GRAY)
        aligned_gray = cv2.cvtColor(aligned_img, cv2.COLOR_BGR2GRAY)
        
        # 3. Binarize to ignore color differences (treating everything not near-white as foreground)
        # Using a threshold of 240 to be robust against light colors.
        _, base_bin = cv2.threshold(base_gray, 240, 255, cv2.THRESH_BINARY_INV)
        _, aligned_bin = cv2.threshold(aligned_gray, 240, 255, cv2.THRESH_BINARY_INV)
        
        # 4. Compute directional differences on binarized images
        diff_base = cv2.subtract(base_bin, aligned_bin)  # Elements in base but not in candidate (Removed)
        diff_candidate = cv2.subtract(aligned_bin, base_bin)  # Elements in candidate but not in base (Added)
        
        # 5. Threshold the differences (since we already have the diff, just ensure clean binary)
        _, thresh_removed = cv2.threshold(diff_base, 35, 255, cv2.THRESH_BINARY)
        _, thresh_added = cv2.threshold(diff_candidate, 35, 255, cv2.THRESH_BINARY)
        
        # 5. Morphological operations
        erode_kernel = np.ones((2, 2), np.uint8)
        thresh_removed = cv2.erode(thresh_removed, erode_kernel, iterations=1)
        thresh_added = cv2.erode(thresh_added, erode_kernel, iterations=1)
        
        kernel = np.ones((3, 3), np.uint8)
        thresh_removed = cv2.morphologyEx(thresh_removed, cv2.MORPH_OPEN, kernel)
        thresh_added = cv2.morphologyEx(thresh_added, cv2.MORPH_OPEN, kernel)
        
        # 6. Find contours for both types
        contours_removed, _ = cv2.findContours(thresh_removed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contours_added, _ = cv2.findContours(thresh_added, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        # 7. Collect diff metadata (NO drawing on the image — keep it clean)
        result_img = base_visual.copy()
        metadata = []
        diff_id = 1

        # Process Removed regions
        for cnt in contours_removed:
            area = cv2.contourArea(cnt)
            if area < 1200:
                continue

            x, y, w, h = cv2.boundingRect(cnt)

            if w < 5 and h > 200:
                continue
            if h < 5 and w > 200:
                continue

            image_width = base_img.shape[1]
            if w < 5 and (x < 10 or x + w > image_width - 10):
                continue

            if area > 5000:
                confidence = "high"
            elif area > 2000:
                confidence = "medium"
            else:
                confidence = "low"

            metadata.append({
                "id": f"D{diff_id}",
                "type": "Removed",
                "bbox": [int(x), int(y), int(w), int(h)],
                "area": int(area),
                "confidence": confidence
            })
            diff_id += 1

        # Process Added regions
        for cnt in contours_added:
            area = cv2.contourArea(cnt)
            if area < 1200:
                continue

            x, y, w, h = cv2.boundingRect(cnt)

            if w < 5 and h > 200:
                continue
            if h < 5 and w > 200:
                continue

            image_width = base_img.shape[1]
            if w < 5 and (x < 10 or x + w > image_width - 10):
                continue

            if area > 5000:
                confidence = "high"
            elif area > 2000:
                confidence = "medium"
            else:
                confidence = "low"

            metadata.append({
                "id": f"D{diff_id}",
                "type": "Added",
                "bbox": [int(x), int(y), int(w), int(h)],
                "area": int(area),
                "confidence": confidence
            })
            diff_id += 1

        # 8. Save CLEAN result image (no boxes drawn)
        temp_dir = tempfile.gettempdir()
        filename = f"diff_result_{os.path.basename(base_img_path)}"
        if not filename.endswith(".png"):
            filename += ".png"
        output_path = os.path.join(temp_dir, filename)
        
        cv2.imwrite(output_path, result_img)
        
        logger.info(f"Visual diff complete. Found {len(metadata)} classified changes.")
        logger.info(f"Diff image saved at: {output_path}")
        
        return output_path, metadata
        
    except Exception as e:
        logger.exception(f"Visual diff computation failed: {e}")
        raise

if __name__ == "__main__":
    # Test script
    import sys
    if len(sys.argv) > 2:
        try:
            img_path, meta = compute_visual_diff(sys.argv[1], sys.argv[2])
            print(f"Success: {img_path}")
            print(f"Metadata: {meta}")
        except Exception as err:
            print(f"Error: {err}")
