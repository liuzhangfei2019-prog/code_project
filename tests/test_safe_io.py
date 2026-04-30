"""原子写入与告警模块测试。"""

import json
import tempfile
from pathlib import Path

from quant_mvp.safe_io import (
    atomic_write_text,
    atomic_write_json,
    send_alert,
    alert_risk_state,
    alert_data_stale,
    alert_gate_fail,
)


def test_atomic_write_text_creates_file() -> None:
    """atomic_write_text 应正常创建文件。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "test.txt"
        atomic_write_text(path, "hello world")
        assert path.exists()
        assert path.read_text(encoding="utf-8") == "hello world"


def test_atomic_write_text_no_tmp_left() -> None:
    """写入成功后不应残留临时文件。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "data.txt"
        atomic_write_text(path, "content")
        assert not path.with_suffix(".txt.tmp").exists()


def test_atomic_write_json_roundtrip() -> None:
    """atomic_write_json 应支持完整读写。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "data.json"
        data = {"key": "值", "number": 42}
        atomic_write_json(path, data)
        loaded = json.loads(path.read_text(encoding="utf-8"))
        assert loaded["key"] == "值"
        assert loaded["number"] == 42


def test_atomic_write_creates_parent_dir() -> None:
    """atomic_write 应自动创建父目录。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "sub" / "dir" / "file.txt"
        atomic_write_text(path, "nested")
        assert path.exists()


def test_send_alert_to_log_dir() -> None:
    """告警应写入本地文件。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        send_alert(
            "WARN",
            "测试告警",
            "这是一条测试告警消息",
            alert_log_dir=tmpdir,
        )
        alert_files = list(Path(tmpdir).glob("alert_*.json"))
        assert len(alert_files) == 1
        content = json.loads(alert_files[0].read_text(encoding="utf-8"))
        assert content["level"] == "WARN"
        assert content["title"] == "测试告警"


def test_send_alert_critical_level() -> None:
    """CRITICAL 级别告警应正确归档。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        send_alert(
            "CRITICAL",
            "严重问题",
            "需立即处理",
            details={"metric": "drawdown", "value": -0.25},
            alert_log_dir=tmpdir,
        )
        alert_files = list(Path(tmpdir).glob("alert_CRITICAL_*.json"))
        assert len(alert_files) == 1


def test_alert_risk_state_stop() -> None:
    """STOP 状态告警应触发 CRITICAL 级别。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        alert_risk_state("STOP", sharpe=0.3, drawdown=-0.25, alert_log_dir=tmpdir)
        files = list(Path(tmpdir).glob("alert_CRITICAL_*.json"))
        assert len(files) == 1


def test_alert_risk_state_warn() -> None:
    """WARN 状态告警应触发 WARN 级别。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        alert_risk_state("WARN", sharpe=0.5, drawdown=-0.12, alert_log_dir=tmpdir)
        files = list(Path(tmpdir).glob("alert_WARN_*.json"))
        assert len(files) == 1


def test_alert_risk_state_normal_no_alert() -> None:
    """NORMAL 状态不应产生告警。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        alert_risk_state("NORMAL", sharpe=1.0, drawdown=-0.05, alert_log_dir=tmpdir)
        files = list(Path(tmpdir).glob("alert_*.json"))
        assert len(files) == 0


def test_alert_data_stale() -> None:
    """数据过期应产生告警。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        alert_data_stale(5, "2024-01-20", alert_log_dir=tmpdir)
        files = list(Path(tmpdir).glob("alert_*.json"))
        assert len(files) == 1


def test_alert_gate_fail() -> None:
    """Gate 失败应产生告警。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        alert_gate_fail(["single_sharpe", "wf_oos_cum_return"], alert_log_dir=tmpdir)
        files = list(Path(tmpdir).glob("alert_*.json"))
        assert len(files) == 1
