from __future__ import annotations

from datetime import UTC, datetime

import pytest
from scientific_reasoning.knowledge.manuals import (
    ManualFetchResponse,
    ManualVerificationError,
    ManualVerificationRequest,
    verify_manual_page,
)


class RecordingFetcher:
    def __init__(self, response: ManualFetchResponse) -> None:
        self.response = response
        self.urls: list[str] = []

    def fetch(self, url: str, *, max_bytes: int, timeout_seconds: float):
        self.urls.append(url)
        assert max_bytes == 4096
        assert timeout_seconds == 10
        return self.response


def request() -> ManualVerificationRequest:
    return ManualVerificationRequest(
        source_id="lammps-manual-local",
        software="LAMMPS",
        software_version="10Sep2025",
        url="https://docs.lammps.org/Manual.html",
        purpose="verify command semantics",
        max_bytes=4096,
        timeout_seconds=10,
        explicitly_approved=True,
    )


def test_verification_fetches_exactly_one_approved_page() -> None:
    body = b"<html><body>LAMMPS version 10Sep2025 fix npt Tdamp</body></html>"
    fetcher = RecordingFetcher(
        ManualFetchResponse(
            final_url="https://docs.lammps.org/Manual.html",
            content_type="text/html; charset=utf-8",
            content=body,
            accessed_at=datetime(2026, 9, 18, tzinfo=UTC),
        )
    )

    record = verify_manual_page(request(), fetcher)

    assert fetcher.urls == [request().url]
    assert record.status == "verified"
    assert record.version_match == "match"
    assert "Tdamp" in record.minimal_excerpt


def test_version_conflict_is_reported_without_overwriting_local_knowledge() -> None:
    fetcher = RecordingFetcher(
        ManualFetchResponse(
            final_url=request().url,
            content_type="text/html",
            content=b"<html>LAMMPS version 2Aug2023</html>",
            accessed_at=datetime(2026, 9, 18, tzinfo=UTC),
        )
    )

    record = verify_manual_page(request(), fetcher)

    assert record.status == "conflict"
    assert record.version_match == "conflict"
    assert "VERSION_CONFLICT" in record.diagnostics


def test_unapproved_insecure_redirect_and_oversize_pages_are_blocked() -> None:
    unapproved = request().model_copy(update={"explicitly_approved": False})
    response = ManualFetchResponse(
        final_url="https://evil.example/redirect",
        content_type="text/html",
        content=b"x",
        accessed_at=datetime(2026, 9, 18, tzinfo=UTC),
    )
    with pytest.raises(ManualVerificationError, match="APPROVAL_REQUIRED"):
        verify_manual_page(unapproved, RecordingFetcher(response))
    with pytest.raises(ManualVerificationError, match="REDIRECT_DOMAIN_FORBIDDEN"):
        verify_manual_page(request(), RecordingFetcher(response))
    oversized = response.model_copy(update={"final_url": request().url, "content": b"x" * 4097})
    with pytest.raises(ManualVerificationError, match="PAGE_TOO_LARGE"):
        verify_manual_page(request(), RecordingFetcher(oversized))
