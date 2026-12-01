import cv2
import numpy as np


def extract_structure(image):
    """
    Extract structural edges (ignore text/noise)
    """

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Blur to remove small text noise
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)

    # Edge detection
    edges = cv2.Canny(blurred, 50, 150)

    # Dilate to strengthen main structures
    kernel = np.ones((3, 3), np.uint8)
    edges = cv2.dilate(edges, kernel, iterations=1)

    return edges
