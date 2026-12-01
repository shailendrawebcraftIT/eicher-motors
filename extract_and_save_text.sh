#!/bin/bash
# PDF Text Extraction Script - Saves output to file
# Usage: ./extract_and_save_text.sh [optional_pdf_path]

# Default to Master.pdf if no argument provided
PDF_PATH="${1:-/app/CAD_drwaings/Master.pdf}"

# Extract filename for output file
FILENAME=$(basename "$PDF_PATH" .pdf)
OUTPUT_FILE="/app/extracted_text_${FILENAME}.txt"

echo "Extracting text from: $PDF_PATH"
echo "Saving output to: $OUTPUT_FILE"
echo ""

# Run extraction and save to file
docker exec eicher_backend python extract_pdf_text.py "$PDF_PATH" > "${FILENAME}_text_extraction.txt"

echo "✅ Extraction complete!"
echo "Output saved to: ${FILENAME}_text_extraction.txt"
echo ""
echo "To view the file:"
echo "  cat ${FILENAME}_text_extraction.txt"
