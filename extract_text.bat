@echo off
REM PDF Text Extraction Script for Windows
REM Usage: extract_text.bat [optional_pdf_name]
REM Example: extract_text.bat Master.pdf

setlocal

REM Default to Master.pdf if no argument
if "%~1"=="" (
    set PDF_NAME=Master.pdf
) else (
    set PDF_NAME=%~1
)

set PDF_PATH=/app/CAD_drwaings/%PDF_NAME%
set OUTPUT_FILE=%~n1_text_extraction.txt

echo ================================================================================
echo PDF TEXT EXTRACTION
echo ================================================================================
echo Source: %PDF_NAME%
echo Output: %OUTPUT_FILE%
echo ================================================================================
echo.

REM Run extraction and save output
docker exec eicher_backend python extract_pdf_text.py %PDF_PATH% > %OUTPUT_FILE%

echo.
echo ================================================================================
echo ✅ Extraction Complete!
echo ================================================================================
echo Output saved to: %OUTPUT_FILE%
echo.
echo To view the output:
echo   type %OUTPUT_FILE%
echo.
pause
