"""Regression tests for preserving duplicate and empty channel names in DataFrames."""

import sys
import types
from typing import TYPE_CHECKING

import numpy as np
import pytest

from ibadatfile import read_ibadat


if TYPE_CHECKING:
    from collections.abc import Sequence


FRAMES = 4


def _make_channel(
    name: str,
    values: Sequence[float],
    *,
    pda_type: str = "float",
    digital: bool = False,
    timebase: float = 0.01,
    xoffset: float = 0.0,
) -> types.SimpleNamespace:
    info = {"name": name, "$PDA_Typ": pda_type}
    return types.SimpleNamespace(
        QueryInfoByName=info.__getitem__,
        IsDigital=lambda: digital,
        IsDefaultTimebased=lambda: True,
        QueryTimebasedData=lambda _a, _b, _v: (timebase, xoffset, tuple(values)),
    )


def _install_fake_com(
    monkeypatch: pytest.MonkeyPatch,
    channels: list[types.SimpleNamespace],
    *,
    frames: int = FRAMES,
) -> None:
    file_info = {
        "clk": "0.01",
        "frames": str(frames),
        "starttime": "01.02.2025 10:00:00.000000",
    }

    def enum_channels() -> types.SimpleNamespace:
        remaining = list(channels)
        return types.SimpleNamespace(
            IsAtEnd=lambda: not remaining,
            Next=lambda: remaining.pop(0),
        )

    reader = types.SimpleNamespace(
        Open=lambda _path: None,
        Close=lambda: None,
        QueryInfoByName=file_info.__getitem__,
        EnumChannels=enum_channels,
    )

    win32com = types.ModuleType("win32com")
    client = types.ModuleType("win32com.client")
    pythoncom = types.ModuleType("pythoncom")
    pywintypes = types.ModuleType("pywintypes")

    client.VARIANT = lambda *_args: None  # type: ignore[attr-defined]
    client.dynamic = types.SimpleNamespace(Dispatch=lambda _name: reader)  # type: ignore[attr-defined]
    win32com.client = client  # type: ignore[attr-defined]
    pythoncom.VT_BYREF = 0  # type: ignore[attr-defined]
    pythoncom.VT_VARIANT = 0  # type: ignore[attr-defined]
    pywintypes.com_error = type("com_error", (Exception,), {})  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "win32com", win32com)
    monkeypatch.setitem(sys.modules, "win32com.client", client)
    monkeypatch.setitem(sys.modules, "pythoncom", pythoncom)
    monkeypatch.setitem(sys.modules, "pywintypes", pywintypes)


def test_duplicate_channel_names_are_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_com(
        monkeypatch,
        [
            _make_channel("Speed", [1.0, 2.0, 3.0, 4.0]),
            _make_channel("Speed", [9.0, 8.0, 7.0, 6.0]),
        ],
    )

    df = read_ibadat("measurement.dat")

    assert list(df.columns) == ["Speed", "Speed"]
    assert df.index.name == "time"
    np.testing.assert_allclose(df.iloc[:, 0].to_numpy(), [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(df.iloc[:, 1].to_numpy(), [9.0, 8.0, 7.0, 6.0])


def test_multiple_unnamed_channels_are_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_com(
        monkeypatch,
        [
            _make_channel("", [1.0, 2.0, 3.0, 4.0]),
            _make_channel("", [5.0, 6.0, 7.0, 8.0]),
        ],
    )

    df = read_ibadat("measurement.dat")

    assert list(df.columns) == ["", ""]
    np.testing.assert_allclose(df.iloc[:, 0].to_numpy(), [1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(df.iloc[:, 1].to_numpy(), [5.0, 6.0, 7.0, 8.0])


def test_unique_channel_names_preserve_dtypes_and_order(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_com(
        monkeypatch,
        [
            _make_channel("Temp", [20.5, 21.0, 21.5, 22.0]),
            _make_channel("Active", [0.0, 1.0, 1.0, 0.0], digital=True),
        ],
    )

    df = read_ibadat("measurement.dat")

    assert list(df.columns) == ["Temp", "Active"]
    assert df.index.name == "time"
    assert len(df) == FRAMES
    assert df["Active"].dtype == np.bool_
    np.testing.assert_allclose(df["Temp"].to_numpy(), [20.5, 21.0, 21.5, 22.0])
    np.testing.assert_array_equal(df["Active"].to_numpy(), [False, True, True, False])


def test_empty_channel_list_returns_empty_dataframe_with_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_com(monkeypatch, [], frames=FRAMES)

    df = read_ibadat("measurement.dat")

    assert df.empty
    assert list(df.columns) == []
    assert df.index.name == "time"
    assert len(df.index) == FRAMES


def test_mismatched_channel_lengths_raise_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_com(
        monkeypatch,
        [
            _make_channel("Fast", [1.0, 2.0, 3.0, 4.0]),
            _make_channel("Slow", [1.0, 2.0], timebase=0.02),
        ],
    )

    with pytest.raises(ValueError, match="same length"):
        read_ibadat("measurement.dat")
