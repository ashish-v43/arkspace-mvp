from __future__ import annotations

import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from app.config import (
    STORAGE_MODE,
    SUPABASE_SECRET_KEY,
    SUPABASE_STORAGE_BUCKET,
    SUPABASE_URL,
    UPLOAD_DIR,
)


class FileStorage:
    def save(self, stored_filename: str, contents: bytes) -> None:
        raise NotImplementedError

    def read(self, stored_filename: str) -> bytes:
        raise NotImplementedError

    def read_if_exists(self, stored_filename: str) -> bytes | None:
        try:
            return self.read(stored_filename)
        except FileNotFoundError:
            return None

    def delete(self, stored_filename: str) -> None:
        raise NotImplementedError


class LocalFileStorage(FileStorage):
    def _path(self, stored_filename: str) -> Path:
        if Path(stored_filename).name != stored_filename:
            raise ValueError("Invalid stored filename.")
        return UPLOAD_DIR / stored_filename

    def save(self, stored_filename: str, contents: bytes) -> None:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self._path(stored_filename).write_bytes(contents)

    def read(self, stored_filename: str) -> bytes:
        return self._path(stored_filename).read_bytes()

    def delete(self, stored_filename: str) -> None:
        self._path(stored_filename).unlink(missing_ok=True)


class SupabaseFileStorage(FileStorage):
    def __init__(self, base_url: str, secret_key: str, bucket: str):
        if not base_url or not secret_key or not bucket:
            raise RuntimeError("Supabase storage requires SUPABASE_URL, SUPABASE_SECRET_KEY, and SUPABASE_STORAGE_BUCKET.")
        self.base_url = base_url.rstrip("/")
        self.bucket = quote(bucket, safe="")
        self.secret_key = secret_key

    def _request(
        self,
        method: str,
        stored_filename: str,
        contents: bytes | None = None,
        *,
        missing_ok: bool = False,
    ) -> bytes | None:
        if Path(stored_filename).name != stored_filename:
            raise ValueError("Invalid stored filename.")
        path = quote(stored_filename, safe="")
        url = f"{self.base_url}/storage/v1/object/{self.bucket}/{path}"
        headers = {
            "apikey": self.secret_key,
            "Authorization": f"Bearer {self.secret_key}",
        }
        if method == "POST":
            headers["Content-Type"] = "application/pdf"
        if method == "DELETE":
            request = Request(
                f"{self.base_url}/storage/v1/object/{self.bucket}",
                data=(f'{{"prefixes":["{stored_filename}"]}}').encode(),
                headers={**headers, "Content-Type": "application/json"},
                method=method,
            )
        else:
            request = Request(url, data=contents, headers=headers, method=method)
        try:
            with urlopen(request, timeout=30) as response:
                return response.read()
        except HTTPError as error:
            try:
                if missing_ok and method == "GET" and error.code in {400, 404}:
                    response_body = json.loads(error.read().decode("utf-8", "replace"))
                    if response_body.get("message") == "Object not found":
                        return None
                if method == "DELETE" and error.code == 400:
                    response_body = json.loads(error.read().decode("utf-8", "replace"))
                    if response_body.get("message") == "Object not found":
                        return b""
            except (AttributeError, UnicodeDecodeError, json.JSONDecodeError):
                pass
            finally:
                error.close()
            # Do not propagate provider response bodies or request details that could expose secrets.
            raise RuntimeError(f"Supabase Storage {method.lower()} operation failed.") from error
        except (URLError, TimeoutError, OSError) as error:
            # Do not propagate provider response bodies or request details that could expose secrets.
            raise RuntimeError(f"Supabase Storage {method.lower()} operation failed.") from error

    def save(self, stored_filename: str, contents: bytes) -> None:
        self._request("POST", stored_filename, contents)

    def read(self, stored_filename: str) -> bytes:
        contents = self._request("GET", stored_filename)
        if contents is None:
            raise RuntimeError("Supabase Storage download failed.")
        return contents

    def read_if_exists(self, stored_filename: str) -> bytes | None:
        return self._request("GET", stored_filename, missing_ok=True)

    def delete(self, stored_filename: str) -> None:
        self._request("DELETE", stored_filename)


def get_file_storage() -> FileStorage:
    if STORAGE_MODE == "local":
        return LocalFileStorage()
    if STORAGE_MODE == "supabase":
        return SupabaseFileStorage(SUPABASE_URL, SUPABASE_SECRET_KEY or "", SUPABASE_STORAGE_BUCKET)
    raise RuntimeError("STORAGE_MODE must be either 'local' or 'supabase'.")
