"""Document Intelligence endpoints: validated uploads, AI extraction, task conversion and downloads."""
from __future__ import annotations

from collections import Counter
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.helpers import get_or_404, paginate, run_agent, split_csv
from app.core.config import settings
from app.core.deps import get_db, require_permissions
from app.database.models import Department, Document, Task, User
from app.integrations.base import IntegrationError
from app.integrations.registry import connected_providers
from app.schemas.requests import DocumentTaskRequest
from app.schemas.serializers import document_out, task_out
from app.services import document_service, integration_service
from app.services.log_service import log_user_action
from app.workflows import events

router = APIRouter(prefix="/documents", tags=["documents"])
MAX_FILES_PER_UPLOAD = 10


def _scope(stmt, user: User):
    if user.role == "employee":
        stmt = stmt.where(or_(Document.uploaded_by_id == user.id, Document.department_id == user.department_id))
    return stmt


def _get_document(db: Session, doc_id: int, user: User) -> Document:
    doc = get_or_404(db, Document, doc_id, "Document")
    if user.role == "employee" and doc.uploaded_by_id != user.id and doc.department_id != user.department_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this document")
    return doc


@router.get("")
def list_documents(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    file_type: Optional[str] = None,
    doc_type: Optional[str] = None,
    department_id: Optional[int] = None,
    search: Optional[str] = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_permissions("documents:read")),
    db: Session = Depends(get_db),
) -> dict:
    stmt = _scope(select(Document), user)
    if status_filter:
        stmt = stmt.where(Document.status.in_(split_csv(status_filter)))
    if file_type:
        stmt = stmt.where(Document.file_type.in_(split_csv(file_type)))
    if doc_type:
        stmt = stmt.where(Document.doc_type.in_(split_csv(doc_type)))
    if department_id:
        stmt = stmt.where(Document.department_id == department_id)
    if search:
        like = f"%{search.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(Document.original_name).like(like), func.lower(Document.summary).like(like)))
    rows, total = paginate(db, stmt, page, page_size, (Document.created_at.desc(), Document.id.desc()))
    return {"items": [document_out(d) for d in rows], "total": total, "page": page, "page_size": page_size}


@router.get("/stats")
def document_stats(user: User = Depends(require_permissions("documents:read")), db: Session = Depends(get_db)) -> dict:
    docs = list(db.scalars(_scope(select(Document), user)))
    return {
        "total": len(docs),
        "processed": sum(1 for d in docs if d.status == "processed"),
        "pending": sum(1 for d in docs if d.status == "uploaded"),
        "failed": sum(1 for d in docs if d.status == "failed"),
        "deadlines_found": sum(len(d.deadlines or []) for d in docs),
        "action_items": sum(len(d.action_items or []) for d in docs),
        "tasks_created": sum(d.tasks_created or 0 for d in docs),
        "by_file_type": dict(Counter(d.file_type for d in docs)),
        "by_doc_type": dict(Counter(d.doc_type for d in docs if d.doc_type)),
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "allowed_extensions": sorted(document_service.ALLOWED_DOCUMENT_EXTENSIONS),
        "drive_connected": "google_drive" in connected_providers(db, "storage"),
    }


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_documents(
    files: list[UploadFile] = File(...),
    department_id: Optional[int] = Form(default=None),
    process_now: bool = Form(default=True),
    user: User = Depends(require_permissions("documents:upload")),
    db: Session = Depends(get_db),
) -> dict:
    if not files:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No files were provided")
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Upload at most {MAX_FILES_PER_UPLOAD} files at a time")
    if department_id is not None and db.get(Department, department_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Department not found")
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    stored: list[Document] = []
    errors: list[dict] = []
    for upload in files:
        name = upload.filename or "document"
        content = await upload.read(limit + 1)
        await upload.close()
        try:
            doc = document_service.store_document(db, name, content, uploaded_by=user, department_id=department_id)
        except document_service.DocumentError as exc:
            errors.append({"filename": name, "error": str(exc)})
            continue
        stored.append(doc)
        log_user_action(db, user, "document.uploaded", f"Uploaded \"{doc.original_name}\"", entity_type="document",
                        entity_id=doc.id)
    db.commit()
    if not stored:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail={"message": "No files were accepted", "errors": errors})
    run_ids: list[int] = []
    ids = [d.id for d in stored]
    if process_now:
        run_ids = events.emit(db, "document.uploaded", {"document_ids": ids, "document_count": len(ids),
                                                        "source": "upload"}, user_id=user.id)
        if not run_ids:
            run_agent(db, "document", {"document_ids": ids}, user)
    for doc in stored:
        db.refresh(doc)
    return {"documents": [document_out(d) for d in stored], "errors": errors, "workflow_run_ids": run_ids,
            "message": f"Uploaded {len(stored)} file(s)" + (f", {len(errors)} rejected" if errors else "")}


@router.post("/import-drive")
def import_from_drive(user: User = Depends(require_permissions("documents:upload", "documents:process")),
                      db: Session = Depends(get_db)) -> dict:
    if "google_drive" not in connected_providers(db, "storage"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Google Drive is not connected. Connect it in Settings → Integrations.")
    try:
        result = integration_service.sync(db, "google_drive", user)
    except IntegrationError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return {**result, "message": f"Imported {result['imported']} new document(s) from Google Drive"}


@router.get("/{doc_id}")
def get_document(doc_id: int, user: User = Depends(require_permissions("documents:read")),
                 db: Session = Depends(get_db)) -> dict:
    doc = _get_document(db, doc_id, user)
    data = document_out(doc, include_text=True)
    data["tasks"] = [task_out(t) for t in db.scalars(select(Task).where(Task.source == "document",
                                                                         Task.source_id == doc.id))]
    return data


@router.post("/{doc_id}/process")
def process_document(doc_id: int, user: User = Depends(require_permissions("documents:process")),
                     db: Session = Depends(get_db)) -> dict:
    doc = _get_document(db, doc_id, user)
    result = run_agent(db, "document", {"document_ids": [doc.id], "force": True}, user)
    db.refresh(doc)
    if doc.status == "failed":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Processing failed: {doc.error}")
    return {"message": result["summary"], "document": document_out(doc)}


@router.post("/{doc_id}/create-tasks")
def create_tasks(doc_id: int, payload: DocumentTaskRequest,
                 user: User = Depends(require_permissions("documents:process", "tasks:create")),
                 db: Session = Depends(get_db)) -> dict:
    doc = _get_document(db, doc_id, user)
    if doc.status != "processed":
        run_agent(db, "document", {"document_ids": [doc.id], "force": True}, user)
        db.refresh(doc)
        if doc.status != "processed":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Document could not be processed: {doc.error}")
    if not doc.action_items:
        return {"message": "No actionable requests were found in this document", "tasks_created": 0,
                "created_task_ids": [], "duplicates_skipped": 0}
    agent_payload = {"action": "create_from_documents", "document_ids": [doc.id], "auto_assign": True}
    if payload.action_indexes is not None:
        agent_payload["action_indexes"] = payload.action_indexes
    result = run_agent(db, "task", agent_payload, user)
    if result["created_task_ids"]:
        events.emit(db, "task.created", {"task_ids": result["created_task_ids"], "task_count": result["tasks_created"],
                                         "unassigned_count": result["unassigned_count"], "source": "document"},
                    user_id=user.id)
    return {"message": result["summary"], "tasks_created": result["tasks_created"],
            "created_task_ids": result["created_task_ids"], "duplicates_skipped": result["duplicates_skipped"],
            "duplicates": result["duplicates"]}


@router.get("/{doc_id}/download")
def download_document(doc_id: int, user: User = Depends(require_permissions("documents:read")),
                      db: Session = Depends(get_db)) -> FileResponse:
    doc = _get_document(db, doc_id, user)
    try:
        path = document_service.resolve_path(doc)
    except document_service.DocumentError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return FileResponse(path, filename=doc.original_name, media_type=doc.mime_type or "application/octet-stream")


@router.delete("/{doc_id}")
def delete_document(doc_id: int, user: User = Depends(require_permissions("documents:delete")),
                    db: Session = Depends(get_db)) -> dict:
    doc = _get_document(db, doc_id, user)
    name = doc.original_name
    document_service.delete_document_file(doc)
    db.delete(doc)
    log_user_action(db, user, "document.deleted", f"Deleted document \"{name}\"", entity_type="document",
                    entity_id=doc_id)
    db.commit()
    return {"message": f"Document \"{name}\" deleted"}
