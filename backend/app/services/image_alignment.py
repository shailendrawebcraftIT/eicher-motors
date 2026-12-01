import cv2
import numpy as np
import os
import tempfile
import logging

logger = logging.getLogger(__name__)

def align_images(base_img_path: str, candidate_img_path: str) -> str:
    """
    Aligns a candidate image to a base image using ORB feature matching + homography.

    This approach is more robust than ECC for CAD drawings with significant shifts/rotations.

    Args:
        base_img_path: Path to the reference image.
        candidate_img_path: Path to the image to be aligned.

    Returns:
        Path to the aligned candidate image (saved as PNG).
    """
    try:
        # Load images
        base_img = cv2.imread(base_img_path)
        cand_img = cv2.imread(candidate_img_path)

        if base_img is None or cand_img is None:
            raise ValueError("Could not load one or both images.")

        # Convert to grayscale
        gray1 = cv2.cvtColor(base_img, cv2.COLOR_BGR2GRAY)
        gray2 = cv2.cvtColor(cand_img, cv2.COLOR_BGR2GRAY)

        # ORB detector with 5000 keypoints for robust matching
        orb = cv2.ORB_create(5000)

        # Detect keypoints and descriptors
        kp1, des1 = orb.detectAndCompute(gray1, None)
        kp2, des2 = orb.detectAndCompute(gray2, None)

        if des1 is None or des2 is None:
            logger.warning("No features detected, returning original candidate image")
            return candidate_img_path  # fallback

        # Match features using Brute Force matcher with Hamming distance
        bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        matches = bf.match(des1, des2)

        # Sort matches by distance (lower is better)
        matches = sorted(matches, key=lambda x: x.distance)

        # Take top 50 matches
        good_matches = matches[:50]

        if len(good_matches) < 10:
            logger.warning(f"Insufficient matches ({len(good_matches)}), returning original candidate image")
            return candidate_img_path  # fallback

        # Extract matched points
        pts1 = np.float32([kp1[m.queryIdx].pt for m in good_matches]).reshape(-1, 1, 2)
        pts2 = np.float32([kp2[m.trainIdx].pt for m in good_matches]).reshape(-1, 1, 2)

        # Compute homography using RANSAC for robustness
        H, mask = cv2.findHomography(pts2, pts1, cv2.RANSAC, 5.0)

        if H is None:
            logger.warning("Homography computation failed, returning original candidate image")
            return candidate_img_path  # fallback

        # Warp candidate image to align with baseline
        height, width = base_img.shape[:2]
        aligned_img = cv2.warpPerspective(cand_img, H, (width, height))

        # Save aligned image
        temp_dir = tempfile.gettempdir()
        filename = f"aligned_{os.path.basename(candidate_img_path)}"
        if not filename.endswith(".png"):
            filename += ".png"
        output_path = os.path.join(temp_dir, filename)

        cv2.imwrite(output_path, aligned_img)

        logger.info(f"Successfully aligned {candidate_img_path} to {base_img_path}")
        logger.info(f"Used {len(good_matches)} feature matches for homography")
        logger.info(f"Aligned image saved at: {output_path}")

        return output_path

    except Exception as e:
        logger.exception(f"Image alignment failed: {e}")
        raise

if __name__ == "__main__":
    # Test script
    import sys
    if len(sys.argv) > 2:
        try:
            out = align_images(sys.argv[1], sys.argv[2])
            print(f"Success: {out}")
        except Exception as err:
            print(f"Error: {err}")
