"""Đọc danh sách kênh/app người dùng gõ, mỗi dòng "Tên = giá trị"."""

from __future__ import annotations


def parse(text: str) -> dict[str, str]:
    """Trả về {tên: giá trị}; ValueError kèm dòng sai nếu thiếu hoặc trùng tên."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        # Chỉ cắt ở dấu "=" đầu tiên vì địa chỉ kênh cũng có dấu "=".
        name, _, value = (part.strip() for part in line.partition("="))
        if not name or not value or name in result:
            raise ValueError(line.strip())
        result[name] = value
    return result


def is_address(channel: str) -> bool:
    """Địa chỉ kênh do TV cung cấp (tv:...), mở thẳng được, không cần bấm phím."""
    return channel.startswith("tv:")


def keys(channel: str) -> list[str]:
    """Phím cần bấm: "12" -> Num1, Num2; hoặc tên phím cách nhau bằng dấu phẩy."""
    if channel.isascii() and channel.isdigit():
        return [f"Num{digit}" for digit in channel]
    return [key.strip() for key in channel.split(",") if key.strip()]
