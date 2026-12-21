"""Explicit mock dependency faults without changing BTC source data."""

from typing import Literal

from fastapi import HTTPException, Response

MockCondition = Literal["normal", "timeout_once", "timeout", "unavailable", "stale", "conflict"]


def simulate_dependency(response: Response, simulation: MockCondition) -> None:
    """Expose bounded retries for transient mock errors and safe handling for stale inputs."""
    if simulation == "normal":
        return
    if simulation == "timeout_once":
        response.headers["X-H4B-Mock-Attempts"] = "2"
        return
    if simulation in {"timeout", "unavailable"}:
        raise HTTPException(
            504 if simulation == "timeout" else 503,
            {
                "code": simulation,
                "message": "Nguồn mô phỏng chưa phản hồi sau lần thử lại.",
                "next_action": "Mở dữ liệu đã lưu hoặc thử lại sau khi nguồn hoạt động.",
            },
            headers={"Retry-After": "5", "X-H4B-Mock-Attempts": "2"},
        )
    message = "Dữ liệu đã cũ." if simulation == "stale" else "Hai nguồn đang có dữ liệu mâu thuẫn."
    raise HTTPException(
        409,
        {
            "code": simulation,
            "message": message,
            "next_action": "Đối chiếu chứng từ trước khi dùng nguồn này trong tư vấn.",
        },
        headers={"X-H4B-Mock-Attempts": "1"},
    )
