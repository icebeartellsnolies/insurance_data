import pytest

from loadtest import stack


def test_memory_is_converted_to_mib():
    assert stack.parse_mib("65.71MiB / 7.583GiB") == pytest.approx(65.71)
    assert stack.parse_mib("1.5GiB / 7.5GiB") == pytest.approx(1536)
    assert stack.parse_mib("512KiB / 1GiB") == pytest.approx(0.5)


def test_sample_row_uses_the_service_name_and_limit_from_the_container_info():
    stat = {"Name": "insurance_data-embedding-1", "CPUPerc": "399.43%", "MemUsage": "1.549GiB / 7.583GiB"}
    info = {"insurance_data-embedding-1": ("embedding", 4.0)}
    row = stack.sample_row(stat, info, "2026-12-10T10:00:00")
    assert row == ["2026-12-10T10:00:00", "insurance_data-embedding-1", "embedding", 399.43, 4.0, 1586.2]


def test_unknown_container_is_kept_with_no_limit():
    stat = {"Name": "new-1", "CPUPerc": "1.00%", "MemUsage": "10MiB / 1GiB"}
    assert stack.sample_row(stat, {}, "t")[2:5] == ["unknown", 1.0, 0.0]
