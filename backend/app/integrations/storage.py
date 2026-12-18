"""Private file storage for uploaded contact files (TDD section 4, SECURITY).

The bucket is private and reached only from the server with the service key, which never
leaves this process: the browser uploads to the API, not to storage, so no signed URL and
no key ever reaches a page (UAT-020). A caller that is not configured gets `None` from
`build_storage`, and the service then refuses the request rather than pretending.
"""

from dataclasses import dataclass

import httpx

from app.core.config import Settings

TIMEOUT = httpx.Timeout(30.0, connect=5.0)


class StorageUnavailable(Exception):
    """The file could not be stored or read back. The reason is never shown to a caller."""


@dataclass(frozen=True)
class StorageConfig:
    base_url: str
    service_key: str
    bucket: str


class PrivateStorage:
    def __init__(self, config: StorageConfig, http: httpx.Client) -> None:
        self._config = config
        self._http = http

    def _url(self, object_key: str) -> str:
        base = self._config.base_url.rstrip("/")
        return f"{base}/storage/v1/object/{self._config.bucket}/{object_key}"

    def _headers(self) -> dict[str, str]:
        key = self._config.service_key
        return {"Authorization": f"Bearer {key}", "apikey": key}

    def put(self, object_key: str, content: bytes, content_type: str) -> None:
        try:
            response = self._http.post(
                self._url(object_key),
                content=content,
                headers={**self._headers(), "Content-Type": content_type},
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise StorageUnavailable("storage unreachable") from exc
        if response.status_code not in (200, 201):
            raise StorageUnavailable(f"storage answered {response.status_code}")

    def get(self, object_key: str) -> bytes:
        try:
            response = self._http.get(
                self._url(object_key),
                headers=self._headers(),
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise StorageUnavailable("storage unreachable") from exc
        if response.status_code != 200:
            raise StorageUnavailable(f"storage answered {response.status_code}")
        return response.content

    def remove(self, object_key: str) -> None:
        """Used by retention; a file that is already gone is not an error."""
        try:
            response = self._http.delete(
                self._url(object_key),
                headers=self._headers(),
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise StorageUnavailable("storage unreachable") from exc
        if response.status_code not in (200, 204, 404):
            raise StorageUnavailable(f"storage answered {response.status_code}")


def build_storage(settings: Settings, http: httpx.Client) -> PrivateStorage | None:
    """Private storage, or None when it is not configured: the import endpoints then
    refuse a file rather than accept one they cannot keep (D23)."""
    key = settings.supabase_service_role_key
    if settings.supabase_url is None or key is None:
        return None
    return PrivateStorage(
        StorageConfig(
            base_url=settings.supabase_url,
            service_key=key.get_secret_value(),
            bucket=settings.import_bucket,
        ),
        http,
    )
