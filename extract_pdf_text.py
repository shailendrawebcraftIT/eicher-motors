"""
PDF Text Extraction Script
===========================
Extracts all text from a PDF file using vector text extraction.

Usage:
    python extract_pdf_text.py                    # Extracts from default Master.pdf
    python extract_pdf_text.py <path_to_pdf>      # Extracts from specified PDF
"""

import sys
import os
from pathlib import Path

# Add backend to path for imports
sys.path.insert(0, str(Path(__file__).parent / "backend"))

from app.services.geometry_pipeline import extract_clean_geometry


def format_text_item(item):
    """Format a single text item with its position and content."""
    x = item.get('x_mm', item.get('x_px', 0))
    y = item.get('y_mm', item.get('y_px', 0))
    text = item.get('text', '')
    return f"  [{x:7.2f}, {y:7.2f}]  {text}"


def extract_and_display_text(pdf_path):
    """Extract and display all text from a PDF file."""

    print("=" * 80)
    print(f"PDF TEXT EXTRACTION")
    print("=" * 80)
    print(f"File: {pdf_path}")
    print(f"Size: {os.path.getsize(pdf_path) / 1024:.1f} KB")
    print("=" * 80)
    print()

    # ─── VECTOR TEXT EXTRACTION ───
    print("📐 EXTRACTING TEXT FROM PDF...")
    print("-" * 80)

    try:
        vector_data = extract_clean_geometry(pdf_path)
        vector_items = vector_data.get('text', [])

        print(f"✅ Total text items found: {len(vector_items)}")
        print()

        if vector_items:
            print("Position (mm)      Text Content")
            print("-" * 80)
            for item in vector_items:
                print(format_text_item(item))
        else:
            print("⚠️  No text detected in PDF.")

        # Display metadata
        print()
        print("-" * 80)
        print("📋 DOCUMENT METADATA")
        print("-" * 80)
        meta = vector_data.get('meta', {})
        print(f"Page width:  {meta.get('page_width_mm', 0):.2f} mm")
        print(f"Page height: {meta.get('page_height_mm', 0):.2f} mm")
        print(f"Lines found: {len(vector_data.get('lines', []))}")
        print(f"Arcs found:  {len(vector_data.get('arcs', []))}")
        print(f"Text items:  {len(vector_items)}")

        print()
        print("=" * 80)
        print()

        # ─── TEXT SUMMARY ───
        print("📊 TEXT SUMMARY (Unique Strings)")
        print("-" * 80)

        # Collect unique text
        unique_text = set()
        for item in vector_items:
            text = item.get('text', '').strip()
            if text:
                unique_text.add(text)

        if unique_text:
            print(f"Total unique text strings: {len(unique_text)}")
            print()
            print("All extracted text (alphabetically):")
            print("-" * 80)
            for text in sorted(unique_text):
                print(f"  • {text}")
        else:
            print("⚠️  No text found in document.")

        print()
        print("=" * 80)

    except Exception as e:
        print(f"❌ Extraction failed: {e}")
        import traceback
        traceback.print_exc()

    print()
    print("✅ Extraction complete!")
    print()


def main():
    """Main entry point."""

    # Default PDF path
    default_pdf = Path(__file__).parent / "CAD_drwaings" / "Master.pdf"

    # Check if custom path provided
    if len(sys.argv) > 1:
        pdf_path = Path(sys.argv[1])
    else:
        pdf_path = default_pdf

    # Validate file exists
    if not pdf_path.exists():
        print(f"❌ Error: PDF file not found at: {pdf_path}")
        print()
        print("Usage:")
        print(f"  python {Path(__file__).name}                    # Use default Master.pdf")
        print(f"  python {Path(__file__).name} <path_to_pdf>      # Use custom PDF")
        sys.exit(1)

    # Run extraction
    extract_and_display_text(str(pdf_path))


if __name__ == "__main__":
    main()
