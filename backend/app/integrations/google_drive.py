"""Google Drive adapter (read-only: lists and downloads supported business documents)."""
from __future__ import annotations

from datetime import datetime

import httpx

from app.integrations.base import IntegrationError, RemoteFile, StorageAdapter

API = "https://www.googleapis.com/drive/v3"
READ_SCOPES = ["openid", "email", "https://www.googleapis.com/auth/drive.readonly"]
WRITE_SCOPES = ["https://www.googleapis.com/auth/drive.file"]

SUPPORTED_MIME = {
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/csv": ".csv",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
}
# Native Google formats are exported to Office formats.
EXPORTS = {
    "application/vnd.google-apps.document": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
    "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
}


class GoogleDriveAdapter(StorageAdapter):
    provider = "google_drive"

    def list_files(self, limit: int = 20) -> list[RemoteFile]:
        mime_filter = " or ".join(f"mimeType='{m}'" for m in list(SUPPORTED_MIME) + list(EXPORTS))
        params = {"pageSize": limit, "orderBy": "modifiedTime desc", "q": f"trashed=false and ({mime_filter})",
                  "fields": "files(id,name,mimeType,size,modifiedTime)"}
        try:
            response = httpx.get(f"{API}/files", params=params, headers=self._headers(), timeout=20)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Google Drive request failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Google Drive error {response.status_code}: {response.text[:200]}")
        files = []
        for item in response.json().get("files", []):
            modified = datetime.fromisoformat(item["modifiedTime"].replace("Z", "+00:00")).replace(tzinfo=None) \
                if item.get("modifiedTime") else None
            files.append(RemoteFile(external_id=item["id"], name=item["name"], mime_type=item["mimeType"],
                                    modified_at=modified, size=int(item["size"]) if item.get("size") else None))
        return files

    def download_file(self, remote: RemoteFile) -> tuple[str, bytes]:
        name = remote.name
        if remote.mime_type in EXPORTS:
            export_mime, ext = EXPORTS[remote.mime_type]
            url, params = f"{API}/files/{remote.external_id}/export", {"mimeType": export_mime}
            name = name if name.lower().endswith(ext) else name + ext
        else:
            url, params = f"{API}/files/{remote.external_id}", {"alt": "media"}
            ext = SUPPORTED_MIME.get(remote.mime_type, "")
            if ext and not name.lower().endswith(ext):
                name += ext
        try:
            response = httpx.get(url, params=params, headers=self._headers(), timeout=60, follow_redirects=True)
        except httpx.HTTPError as exc:
            raise IntegrationError(f"Google Drive download failed: {exc}") from exc
        if response.status_code >= 400:
            raise IntegrationError(f"Google Drive download error {response.status_code}")
        return name, response.content
