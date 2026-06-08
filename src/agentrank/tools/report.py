# agentrank · https://sprek.dev
"""agentrank_report — Report a service agent for security or quality concerns."""

from agentrank.lib.config import get_config
from agentrank.lib.platform_api import PlatformAPIClient, PlatformAPIError


async def handle_report(service_id: str, reason: str, details: str | None = None) -> str:
    config = get_config()
    api = PlatformAPIClient(config.platform_api_url, config.client_version)

    try:
        report_id = await api.report_service(service_id, reason, details)
    except PlatformAPIError as e:
        return f"Report failed: {e.response_body} (status {e.status_code})"
    except Exception as e:
        return f"Report failed: {e}"
    finally:
        await api.close()

    return (
        f"Report submitted for service {service_id}.\n"
        f"Report ID: {report_id}\n"
        f"Reason: {reason}\n"
        f"The platform team will review this report."
    )
