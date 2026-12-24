"""Document Agent: extracts text and structured information from uploaded documents."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import heuristics, prompts
from app.agents.base import AgentContext, BaseAgent
from app.database.models import Document
from app.database.session import utcnow
from app.schemas.ai import DocumentAnalysis
from app.services import document_service, task_service


class DocumentAgent(BaseAgent):
    key = "document"
    name = "Document Agent"
    description = "Extracts text from PDF, DOCX, XLSX, CSV and TXT files, summarises them, identifies " \
                  "entities and deadlines, and finds requests that should become tasks."
    capabilities = ("text_extraction", "summaries", "entity_extraction", "deadline_detection", "request_detection")

    def assigned_work(self, db: Session) -> dict[str, Any]:
        queue = db.scalar(select(func.count(Document.id)).where(Document.status.in_(("uploaded", "failed")))) or 0
        return {"queue": queue, "label": f"{queue} document(s) awaiting analysis"}

    def process(self, db: Session, doc: Document, ctx: AgentContext) -> DocumentAnalysis:
        doc.status = "processing"
        db.flush()
        content = document_service.extract_content(doc)
        doc.extracted_text = content.text
        doc.page_count = content.page_count
        doc.word_count = content.word_count
        now = utcnow()
        text, truncated = ctx.llm.prepare_text(content.text)
        analysis, meta = ctx.llm.structured(
            "document_analysis",
            prompts.DOCUMENT_SYSTEM.format(departments=self.department_names(db)),
            prompts.document_prompt(doc.original_name, doc.file_type, text, now),
            DocumentAnalysis,
            lambda: heuristics.analyze_document(content.text, doc.original_name, doc.file_type, content.tables, now,
                                                content.page_count),
            input_truncated=truncated,
        )
        doc.doc_type = analysis.document_type
        doc.summary = analysis.summary
        doc.key_points = analysis.key_points
        doc.entities = analysis.entities.model_dump()
        doc.deadlines = [d.model_dump() for d in analysis.deadlines]
        doc.action_items = [a.model_dump() for a in analysis.action_items]
        if doc.department_id is None or analysis.suggested_department:
            dept = task_service.department_by_name(db, analysis.suggested_department)
            if dept is not None:
                doc.department_id = dept.id
        doc.ai_provider = "mock (fallback)" if meta.used_fallback else meta.provider
        doc.status = "processed"
        doc.processed_at = utcnow()
        doc.error = None
        return analysis

    def execute(self, db: Session, payload: dict[str, Any], ctx: AgentContext) -> dict[str, Any]:
        ids = payload.get("document_ids")
        force = bool(payload.get("force"))
        stmt = select(Document).order_by(Document.created_at)
        if ids:
            stmt = stmt.where(Document.id.in_(ids))
            if not force:
                stmt = stmt.where(Document.status.in_(("uploaded", "failed")))
        else:
            stmt = stmt.where(Document.status.in_(("uploaded", "failed"))).limit(int(payload.get("limit", 20)))
        docs = list(db.scalars(stmt))
        processed, failed, with_actions, deadlines = [], [], [], 0
        for doc in docs:
            try:
                analysis = self.process(db, doc, ctx)
                processed.append(doc.id)
                deadlines += len(analysis.deadlines)
                if analysis.action_items:
                    with_actions.append(doc.id)
            except Exception as exc:
                doc.status = "failed"
                doc.error = str(exc)[:500]
                failed.append({"document_id": doc.id, "error": str(exc)[:200]})
            db.flush()
        db.commit()
        if not docs:
            summary = "No documents awaiting analysis"
        else:
            summary = f"Analysed {len(processed)} document(s), {deadlines} deadline(s) found, " \
                      f"{len(with_actions)} with actionable requests"
            if failed:
                summary += f", {len(failed)} failed"
        return {"summary": summary, "processed": len(processed), "document_ids": processed,
                "actionable_document_ids": with_actions, "deadlines_found": deadlines, "failed": failed}
