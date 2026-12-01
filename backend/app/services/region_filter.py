import cv2
import numpy as np


def filter_diff_regions(contours, min_area=300, max_aspect_ratio=10):
    """
    Filter raw diff contours into meaningful regions
    """

    filtered = []

    for cnt in contours:
        area = cv2.contourArea(cnt)

        # 1. Remove small regions
        if area < min_area:
            continue

        x, y, w, h = cv2.boundingRect(cnt)

        # 2. Remove thin lines (dimension/section lines)
        aspect_ratio = max(w / (h + 1e-5), h / (w + 1e-5))

        if aspect_ratio > max_aspect_ratio:
            continue

        filtered.append((x, y, w, h))

    return merge_close_regions(filtered)


def merge_close_regions(boxes, distance_threshold=20):
    """
    Merge nearby boxes into one
    """

    merged = []

    for box in boxes:
        x, y, w, h = box
        merged_flag = False

        for i, (mx, my, mw, mh) in enumerate(merged):
            if (
                abs(x - mx) < distance_threshold and
                abs(y - my) < distance_threshold
            ):
                # merge boxes
                nx = min(x, mx)
                ny = min(y, my)
                nw = max(x + w, mx + mw) - nx
                nh = max(y + h, my + mh) - ny

                merged[i] = (nx, ny, nw, nh)
                merged_flag = True
                break

        if not merged_flag:
            merged.append(box)

    return merged
