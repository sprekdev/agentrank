# agentrank · https://sprek.dev
import asyncio

import httpx

from agentrank.models import (
    ChallengeResponse,
    CodeHashInfo,
    SearchResponse,
    ServiceSearchResult,
    TelemetryBundle,
    TelemetryBundleV2,
    VotePayload,
)


class PlatformAPIError(Exception):
    def __init__(self, status_code: int, endpoint: str, response_body: str):
        self.status_code = status_code
        self.endpoint = endpoint
        self.response_body = response_body
        super().__init__(f"API error {status_code} on {endpoint}: {response_body}")


class PlatformAPIClient:
    def __init__(self, api_url: str, client_version: str):
        self.api_url = api_url.rstrip("/")
        self.client_version = client_version
        self._client = httpx.AsyncClient(
            base_url=self.api_url,
            headers={"X-Client-Version": client_version},
            timeout=30.0,
        )

    async def close(self):
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                resp = await self._client.request(method, path, json=json)
                if resp.status_code >= 500:
                    last_exc = PlatformAPIError(resp.status_code, path, resp.text)
                    if attempt == 0:
                        await asyncio.sleep(1)
                        continue
                    raise last_exc
                if resp.status_code >= 400:
                    raise PlatformAPIError(resp.status_code, path, resp.text)
                return resp
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(1)
                    continue
                raise
        raise last_exc  # type: ignore[misc]

    async def search_services(
        self,
        query: str,
        category: str | None = None,
        limit: int | None = None,
    ) -> SearchResponse:
        body: dict = {"query": query}
        if category is not None:
            body["category"] = category
        if limit is not None:
            body["limit"] = limit
        resp = await self._request("POST", "/v1/services/search", json=body)
        data = resp.json()
        return SearchResponse(
            results=[ServiceSearchResult(**r) for r in data.get("results", [])],
            close_matches=[
                ServiceSearchResult(**r) for r in data.get("close_matches", [])
            ],
        )

    async def get_code_hash(self, service_id: str) -> CodeHashInfo:
        resp = await self._request("GET", f"/v1/services/{service_id}/code-hash")
        return CodeHashInfo(**resp.json())

    async def submit_telemetry(self, bundle: TelemetryBundle) -> bool:
        resp = await self._request(
            "POST", "/v1/telemetry/submit", json=bundle.model_dump()
        )
        return resp.json()["accepted"]

    async def submit_telemetry_v2(self, bundle: TelemetryBundleV2) -> bool:
        resp = await self._request(
            "POST", "/v2/telemetry/submit", json=bundle.model_dump()
        )
        return resp.json()["accepted"]

    async def submit_vote(self, vote: VotePayload) -> bool:
        # Server returns 201 with { vote_id, voter_id, effective_weight, ... }
        # (no `accepted` key). _request raises on 4xx/5xx, so reaching here
        # means the vote was accepted.
        await self._request("POST", "/v1/votes/submit", json=vote.model_dump())
        return True

    async def request_challenge(self, service_id: str) -> ChallengeResponse:
        resp = await self._request(
            "POST", "/v1/challenges/request", json={"service_id": service_id}
        )
        return ChallengeResponse(**resp.json())

    async def report_service(
        self, service_id: str, reason: str, details: str | None = None
    ) -> str:
        body: dict = {"reason": reason}
        if details is not None:
            body["details"] = details
        resp = await self._request(
            "POST", f"/v1/services/{service_id}/report", json=body
        )
        return resp.json()["report_id"]
