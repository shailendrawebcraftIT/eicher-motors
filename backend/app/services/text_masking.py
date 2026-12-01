import cv2
import numpy as np
import pytesseract


def mask_text_regions(image):
    """
    Detect text using OCR and mask those regions
    """

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Get OCR data with bounding boxes
    data = pytesseract.image_to_data(gray, output_type=pytesseract.Output.DICT)

    masked = image.copy()

    n = len(data["text"])

    for i in range(n):
        text = data["text"][i].strip()
        conf = int(data["conf"][i])

        # Filter weak detections
        if conf < 50 or text == "":
            continue

        x = data["left"][i]
        y = data["top"][i]
        w = data["width"][i]
        h = data["height"][i]

        # Expand box slightly (important)
        pad = 5
        x1 = max(0, x - pad)
        y1 = max(0, y - pad)
        x2 = min(image.shape[1], x + w + pad)
        y2 = min(image.shape[0], y + h + pad)

        # Mask (black rectangle)
        cv2.rectangle(masked, (x1, y1), (x2, y2), (0, 0, 0), -1)

    return masked
