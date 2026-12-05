"""GitHub Capability Harvester.

Searches, filters, and inspects open-source repositories by popularity, license, and activity.
Addresses:
- S-04: Sourcing from reputable, vetted repositories rather than hallucinating packages (Q-04)
- M-05: Curated and evaluated capabilities instead of unvetted external tools
"""

from datetime import UTC, datetime, timedelta

import httpx

from luna.capability.audit.license_auditor import LicenseAuditor
from luna.capability.models import RepoCandidate
from luna.settings import LunaSettings, reveal
from luna.settings_context import current as current_settings


class GitHubHarvester:
    """Discovers high-quality, reputable open-source capabilities on GitHub.

    Fail-Closed Security Invariants (H11):
    - Never fabricates non-existent repositories or fake star counts when GitHub is unreachable.
    - Rejects UNKNOWN or non-permissive licenses strictly.
    - Filters out abandoned repositories exceeding `max_age_days`.
    """

    GITHUB_API_BASE: str = "https://api.github.com"

    def __init__(
        self,
        github_token: str | None = None,
        min_stars: int = 500,
        max_age_days: int = 365,
        settings: LunaSettings | None = None,
    ) -> None:
        self.github_token = github_token or reveal((settings or current_settings()).github_token)
        self.min_stars = min_stars
        self.max_age_days = max_age_days

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Luna-Harness-Capability-Harvester/1.0",
        }
        if self.github_token:
            headers["Authorization"] = f"token {self.github_token}"
        return headers

    def _is_within_max_age(self, iso_timestamp: str) -> bool:
        """Returns True if repository was updated within `max_age_days`."""
        if not iso_timestamp or self.max_age_days <= 0:
            return True
        try:
            parsed = datetime.fromisoformat(iso_timestamp)
            cutoff = datetime.now(UTC) - timedelta(days=self.max_age_days)
            return parsed >= cutoff
        except ValueError:
            return False

    def _filter_items(self, items: list[dict], language: str) -> list[RepoCandidate]:
        candidates: list[RepoCandidate] = []
        for item in items:
            license_obj = item.get("license") or {}
            license_spdx = license_obj.get("spdx_id") or "UNKNOWN"

            # Fail-closed: reject UNKNOWN, NOASSERTION, or non-permissive licenses
            if not LicenseAuditor.is_enterprise_safe(license_spdx):
                continue

            last_updated = item.get("pushed_at") or item.get("updated_at") or ""
            if not self._is_within_max_age(last_updated):
                continue

            candidates.append(
                RepoCandidate(
                    full_name=item.get("full_name", ""),
                    url=item.get("html_url", ""),
                    description=item.get("description") or "",
                    stars=item.get("stargazers_count", 0),
                    forks=item.get("forks_count", 0),
                    open_issues=item.get("open_issues_count", 0),
                    last_updated=last_updated,
                    license_spdx=license_spdx,
                    default_branch=item.get("default_branch", "main"),
                    language=item.get("language") or language,
                )
            )
        return candidates

    async def search_repositories(
        self,
        query: str,
        language: str = "python",
        limit: int = 5,
    ) -> list[RepoCandidate]:
        """Queries GitHub Search API and applies enterprise quality/safety filters."""
        api_query = f"{query} language:{language} stars:>={self.min_stars}"
        url = f"{self.GITHUB_API_BASE}/search/repositories"
        params: dict[str, str | int] = {
            "q": api_query,
            "sort": "stars",
            "order": "desc",
            "per_page": limit,
        }

        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(url, params=params, headers=self._build_headers())
                if resp.status_code == 200:
                    data = resp.json()
                    return self._filter_items(data.get("items", []), language=language)
        except (httpx.RequestError, httpx.HTTPStatusError, OSError):
            pass

        return []

    def search_repositories_sync(
        self,
        query: str,
        language: str = "python",
        limit: int = 5,
    ) -> list[RepoCandidate]:
        """Synchronously queries GitHub Search API (fail-closed: returns [] on error/offline)."""
        api_query = f"{query} language:{language} stars:>={self.min_stars}"
        url = f"{self.GITHUB_API_BASE}/search/repositories"
        params: dict[str, str | int] = {
            "q": api_query,
            "sort": "stars",
            "order": "desc",
            "per_page": limit,
        }

        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(url, params=params, headers=self._build_headers())
                if resp.status_code == 200:
                    data = resp.json()
                    return self._filter_items(data.get("items", []), language=language)
        except (httpx.RequestError, httpx.HTTPStatusError, OSError):
            pass

        return []

    @staticmethod
    def get_offline_curated_candidates(query: str) -> list[RepoCandidate]:
        """Offline fallback disabled (fail-closed): never fabricate unverified GitHub repositories."""
        _ = query
        return []
