# Eicher Motors Map Validator (Developer README)

This document is for engineers who are new to this repository and need to understand how the system works, how to run it, and how to debug issues.

## 1. What This System Does

This app validates uploaded engine map PDFs against an original reference map.

- Admin uploads a reference PDF (`/api/maps/upload-original`)
- User uploads a candidate PDF (`/api/maps/validate`)
- Backend runs parsing/comparison pipeline
- Result is returned as `valid` or `invalid` with mismatch details

The OCR/comparison pipeline existed before the web app and is integrated as backend services.

## 2. Repository Layout

```text
.
├── backend/                      # FastAPI app
│   ├── app/
│   │   ├── main.py
│   │   ├── deps.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── security.py
│   │   │   └── logger.py
│   │   ├── db/mongodb.py
│   │   ├── models/documents.py
│   │   ├── schemas/
│   │   │   ├── auth.py
│   │   │   └── maps.py
│   │   ├── routes/
│   │   │   ├── auth.py
│   │   │   └── maps.py
│   │   └── services/
│   │       ├── auth_service.py
│   │       ├── map_service.py
│   │       └── ocr_service.py
│   ├── uploads/
│   ├── .env
│   ├── .env.example
│   ├── requirements.txt
│   └── Dockerfile
├── eicher-motors-frontend/       # React + Vite app
│   ├── src/
│   │   ├── api/client.js
│   │   ├── contexts/AuthContext.jsx
│   │   ├── components/
│   │   └── pages/
│   ├── .env
│   ├── .env.example
│   ├── package.json
│   └── Dockerfile
├── ingest.py                     # Existing pipeline module
├── ocr_engine.py                 # Existing pipeline module
├── geometry.py                   # Existing pipeline module
├── layout.py                     # Existing pipeline module
├── comparator.py                 # Existing pipeline module
└── docker-compose.yml
```

## 3. Current Runtime Ports (Docker)

These are intentionally remapped to avoid local conflicts:

- Frontend: `http://localhost:5174`
- Backend: `http://localhost:8006`
- MongoDB host access: `mongodb://localhost:27018`

Container internal ports remain default (`5173`, `8000`, `27017`).

## 4. High-Level Architecture

### Backend layers

- `routes/*`: HTTP input/output only
- `services/*`: business logic orchestration
- `pipeline modules`: PDF/vision/OCR/comparison implementation
- `db/* + models/*`: Mongo collections and document shapes

### Request flow (upload original)

1. Frontend posts multipart PDF to `/api/maps/upload-original`
2. `routes/maps.py` validates request and auth
3. `MapService.upload_original_map()` stores file
4. `OCRPipelineService.parse_pdf()` runs pipeline stages
5. Structured output is stored in `original_maps`
6. API returns map metadata

### Request flow (validate)

1. Frontend posts candidate PDF to `/api/maps/validate`
2. Backend loads latest original reference from DB
3. Candidate is parsed with same pipeline
4. `ComparisonEngine.compare()` returns diff verdict
5. Validation result persisted in `validation_results`
6. API returns `valid`/`invalid` response

## 5. Authentication and Security

- JWT auth (`python-jose`)
- Password hashing is now `argon2` via `passlib[argon2]`
- Role-based authorization:
  - `user`: validate map
  - `admin`: upload original map

Auth endpoints:

- `POST /api/auth/signup`
- `POST /api/auth/login`
- `GET /api/auth/me`

Important: users created before argon2 migration (from bcrypt period) may fail login. Re-create those users or implement hash migration.

## 6. Pipeline Integration Notes

Pipeline modules are imported from repo root:

- `ingest.py`: PDF -> image conversion
- `layout.py`: region detection/cropping
- `geometry.py`: circle detection and feature graph
- `ocr_engine.py`: text extraction (PaddleOCR)
- `comparator.py`: reference vs candidate decision

### Current stability defaults

In `backend/.env`:

- `INGEST_DPI=300` (reduced from very high DPI for container stability)
- `ENABLE_OCR=false` (OCR stage disabled by default due Paddle runtime instability in this container stack)

This means validation currently relies mainly on geometry/comparison path. Enable OCR only after stabilizing paddle dependency/runtime.

## 7. Environment Variables

### Backend (`backend/.env`)

- `DATABASE_URL` (Docker: `mongodb://mongodb:27017`)
- `DATABASE_NAME`
- `SECRET_KEY`
- `ALGORITHM` (default `HS256`)
- `ACCESS_TOKEN_EXPIRE_MINUTES`
- `UPLOAD_DIR`
- `MAX_UPLOAD_SIZE_MB`
- `CORS_ORIGINS` (currently `http://localhost:5174`)
- `ADMIN_SIGNUP_KEY` (optional)
- `PIPELINE_ROOT` (Docker: `/workspace`)
- `INGEST_DPI` (default `300`)
- `ENABLE_OCR` (`false` by default)

### Frontend (`eicher-motors-frontend/.env`)

- `VITE_API_URL=http://localhost:8006/api`

## 8. Database Collections

- `users`
  - `email` (unique), `hashed_password`, `role`, `created_at`
- `original_maps`
  - `filename`, `owner_id`, `structured_data`, `created_at`
- `uploaded_maps`
  - `filename`, `user_id`, `structured_data`, `created_at`
- `validation_results`
  - `user_id`, `original_map_id`, `uploaded_map_id`, `status`, `message`, `errors`, `raw_diff`, `created_at`

Indexes are initialized at app startup (`app/db/mongodb.py`).

## 9. Run Instructions

### Docker (recommended)

```bash
cd /Users/mac/Desktop/eicher_motors
docker compose down
docker compose up --build
```

Open:

- Frontend: `http://localhost:5174`
- Backend docs: `http://localhost:8006/docs`

### Local (without Docker)

Backend:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Frontend:

```bash
cd eicher-motors-frontend
npm install
cp .env.example .env
npm run dev
```

## 10. API Contract (Core)

### `POST /api/maps/upload-original` (admin)

- Input: multipart `file` (PDF)
- Output example:

```json
{
  "id": "<original_map_id>",
  "filename": "<stored_file_name>.pdf",
  "created_at": "2026-02-12T06:53:18.242093Z"
}
```

### `POST /api/maps/validate` (user)

- Input: multipart `file` (PDF)
- Valid example:

```json
{
  "status": "valid",
  "message": "Uploaded map matches original.",
  "errors": []
}
```

- Invalid example:

```json
{
  "status": "invalid",
  "message": "Uploaded map differs from original reference.",
  "errors": [
    {
      "field": "Geometry",
      "original": "circle_count=10",
      "uploaded": "circle_count=8",
      "reason": "Mismatch in detected circles/holes"
    }
  ]
}
```

## 11. Known Issues and Operational Notes

1. OCR/Paddle runtime
- In this environment, Paddle can crash or fail initialization.
- OCR is disabled by default (`ENABLE_OCR=false`) to keep uploads/validation stable.

2. Heavy image processing
- Very high DPI can trigger crashes/restarts from native CV libs.
- Keep `INGEST_DPI=300` unless you profile and tune memory.

3. Authentication migration
- Password algorithm changed to argon2.
- Old bcrypt-hashed users may not authenticate.

4. Large file handling
- File size is validated by `MAX_UPLOAD_SIZE_MB`.
- Long processing time is expected for big engineering PDFs.

## 12. Troubleshooting Checklist

### Upload shows "failed" in UI

1. Check backend logs:
```bash
docker compose logs -f backend
```

2. Verify API is reachable:
```bash
curl http://localhost:8006/health
```

3. Confirm auth token exists and user role is admin for original upload.

4. If backend restarts during processing:
- keep `ENABLE_OCR=false`
- keep `INGEST_DPI=300` or lower

### CORS error

- Ensure `CORS_ORIGINS` in `backend/.env` matches frontend URL exactly (`http://localhost:5174`)

### Port conflict

- Edit `docker-compose.yml` host ports if needed and restart:
```bash
docker compose down
docker compose up --build
```

## 13. Suggested Next Engineering Tasks

1. Stabilize full OCR path in Docker (pin compatible paddle/paddlex/paddlepaddle set).
2. Add background job queue for long-running PDF parsing.
3. Add unit/integration tests for auth/maps services.
4. Add observability (structured logs + request IDs + metrics).
5. Add password-hash migration support (bcrypt -> argon2 verification fallback).

---

If you are taking ownership of this repo, start with sections 9, 10, and 12, then inspect `backend/app/services/ocr_service.py` to understand current runtime behavior.
