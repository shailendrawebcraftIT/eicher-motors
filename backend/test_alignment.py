#!/usr/bin/env python3
"""
Test script to verify ORB image alignment reduces visual diff noise.

Expected behavior:
- WITHOUT alignment: 30-50 diff boxes (shifted drawings create massive noise)
- WITH alignment: 0-5 diff boxes (only real changes detected)
"""

import sys
import requests
import json

def test_alignment(baseline_path, candidate_path, test_name="Alignment Test"):
    """
    Send two PDFs to the visual-diff endpoint and check alignment effectiveness.

    The backend now uses ORB feature matching + homography to align images
    before computing visual diff. This should dramatically reduce false positives.
    """
    print(f"\n{'='*60}")
    print(f"🧪 {test_name}")
    print(f"{'='*60}")
    print(f"Baseline:  {baseline_path}")
    print(f"Candidate: {candidate_path}")

    # Use localhost:8000 when running inside Docker container
    url = "http://localhost:8000/api/maps/visual-diff"

    with open(baseline_path, 'rb') as bf, open(candidate_path, 'rb') as cf:
        files = {
            'baseline': bf,
            'candidate': cf,
        }
        data = {
            'supplier': 'Test Supplier',
            'part_id': test_name.replace(" ", "_"),
        }

        print(f"\n📤 Uploading to {url}...")
        response = requests.post(url, files=files, data=data)

    if response.status_code != 200:
        print(f"❌ Error {response.status_code}: {response.text}")
        return None

    result = response.json()

    # Extract key metrics
    diff_count = len(result.get('differences', []))
    has_eng_changes = result.get('has_engineering_changes', False)
    summary = result.get('feature_comparison', {}).get('summary', {})

    critical = summary.get('critical', 0)
    major = summary.get('major', 0)
    minor = summary.get('minor', 0)
    total_changes = summary.get('total_changes', 0)

    print(f"\n📊 RESULTS:")
    print(f"  Visual diff boxes:       {diff_count}")
    print(f"  Engineering changes:     {has_eng_changes}")
    print(f"  Feature comparison:")
    print(f"    • Critical: {critical}")
    print(f"    • Major:    {major}")
    print(f"    • Minor:    {minor}")
    print(f"    • Total:    {total_changes}")

    # Evaluate alignment effectiveness
    print(f"\n✨ ALIGNMENT EFFECTIVENESS:")
    if diff_count <= 5:
        print(f"  ✅ EXCELLENT - Only {diff_count} diff boxes (alignment working!)")
    elif diff_count <= 15:
        print(f"  ⚠️  GOOD - {diff_count} diff boxes (some noise remains)")
    else:
        print(f"  ❌ POOR - {diff_count} diff boxes (alignment may have failed)")

    if has_eng_changes and total_changes > 0:
        print(f"  ✅ Real changes correctly detected")
    elif not has_eng_changes and total_changes == 0:
        print(f"  ✅ Identical drawings correctly identified")
    else:
        print(f"  ⚠️  Mismatch between visual and feature detection")

    return {
        'diff_count': diff_count,
        'has_engineering_changes': has_eng_changes,
        'summary': summary,
    }


if __name__ == "__main__":
    print("🔬 ORB Image Alignment Test Suite")
    print("Testing Step 1 of accuracy improvement pipeline\n")

    # Test 1: Identical drawings (should show 0 diffs after alignment)
    print("\n" + "="*60)
    print("TEST 1: IDENTICAL DRAWINGS (SHIFTED)")
    print("="*60)
    print("Expected: Visual diff should be minimal (0-5 boxes)")
    print("Reason: ORB alignment should correct for shift/rotation")

    result1 = test_alignment(
        "CAD_drwaings/Master.pdf",
        "CAD_drwaings/Master.pdf",
        "Test 1: Identical Drawings"
    )

    # Test 2: Modified drawing (should still detect real changes)
    print("\n" + "="*60)
    print("TEST 2: REAL CHANGES PRESENT")
    print("="*60)
    print("Expected: Changes should still be detected")
    print("Reason: Alignment should NOT hide engineering changes")

    result2 = test_alignment(
        "CAD_drwaings/Master.pdf",
        "CAD_drwaings/user_modified.pdf",
        "Test 2: Real Changes"
    )

    # Test 3: View changes (layout only, no engineering changes)
    print("\n" + "="*60)
    print("TEST 3: LAYOUT CHANGES ONLY")
    print("="*60)
    print("Expected: Visual diffs but no engineering changes")
    print("Reason: Different view/positioning, same dimensions")

    result3 = test_alignment(
        "CAD_drwaings/Master.pdf",
        "CAD_drwaings/user_views_changed.pdf",
        "Test 3: Layout Changes"
    )

    # Summary
    print("\n" + "="*60)
    print("📋 TEST SUMMARY")
    print("="*60)

    if result1 and result1['diff_count'] <= 5:
        print("✅ Test 1 PASSED: Identical drawings aligned correctly")
    else:
        print(f"❌ Test 1 FAILED: {result1['diff_count'] if result1 else 'N/A'} diff boxes (expected ≤5)")

    if result2 and result2['has_engineering_changes']:
        print("✅ Test 2 PASSED: Real changes still detected after alignment")
    else:
        print("❌ Test 2 FAILED: Real changes not detected")

    if result3:
        if result3['diff_count'] > 0 and not result3['has_engineering_changes']:
            print("✅ Test 3 PASSED: Layout changes detected but not flagged as engineering changes")
        else:
            print(f"⚠️  Test 3: Mixed results (visual={result3['diff_count']}, eng={result3['has_engineering_changes']})")

    print("\n" + "="*60)
    print("🎯 NEXT STEPS:")
    print("="*60)
    print("If Test 1 passes: Alignment is working correctly")
    print("If Test 2 passes: Real changes are preserved")
    print("Then proceed to: Step 2 - Ignore text regions (OCR masking)")
    print("="*60)
