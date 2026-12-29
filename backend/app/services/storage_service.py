"""Private Google Cloud Storage adapter for uploaded PDF evidence."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

from google.cloud import storage

from app.config import Settings


class GcsDocumentStorage:
    """Store private documents under organisation- and transaction-scoped object names."""

    def __init__(
        self,
        settings: Settings,
        client: storage.Client | None = None,
    ) -> None:
        if not settings.gcs_bucket:
            raise ValueError("PROOFLEDGER_GCS_BUCKET is required for persistent document storage.")
        self._settings = settings
        self._client = client or storage.Client()
        self._bucket = self._client.bucket(settings.gcs_bucket)
        self._bucket.reload()
        iam_configuration = self._bucket.iam_configuration
        if (
            iam_configuration.public_access_prevention != "enforced"
            or not iam_configuration.uniform_bucket_level_access_enabled
        ):
            raise ValueError(
                "The configured GCS bucket must enforce public access prevention and uniform bucket-level access."
            )

    def put_pdf(
        self,
        organisation_id: UUID,
        transaction_id: UUID,
        content: bytes,
        sha256_hash: str,
        object_name: str | None = None,
    ) -> tuple[str, str]:
        object_name = object_name or self.make_object_name(organisation_id, transaction_id)
        blob = self._bucket.blob(object_name)
        blob.metadata = {"sha256": sha256_hash, "organisation_id": str(organisation_id)}
        blob.upload_from_string(
            content,
            content_type="application/pdf",
            if_generation_match=0,
            checksum="auto",
        )
        return self._settings.gcs_bucket or "", object_name

    @staticmethod
    def make_object_name(organisation_id: UUID, transaction_id: UUID) -> str:
        return (
            f"organisations/{organisation_id}/transactions/{transaction_id}/"
            f"{uuid4()}.pdf"
        )

    def download(self, object_name: str) -> bytes:
        return self._bucket.blob(object_name).download_as_bytes()

    def delete(self, object_name: str) -> None:
        self._bucket.blob(object_name).delete()

    def create_read_url(self, object_name: str) -> str:
        """Create a short-lived URL for a previously authorised document."""
        return self._bucket.blob(object_name).generate_signed_url(
            version="v4",
            expiration=timedelta(seconds=self._settings.signed_url_ttl_seconds),
            method="GET",
        )
