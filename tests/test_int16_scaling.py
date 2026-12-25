"""Regression tests for int16 channel scaling in raw vs. scaled mode."""

import sys
import types
from typing import TYPE_CHECKING

import numpy as np

from ibadatfile import IbaChannel, read_ibadat


if TYPE_CHECKING:
    import pytest


def _make_channel(
    name: str,
    values: list[float],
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
    frames: int = 4,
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


def test_int16_scaled_values_not_truncated_or_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = [0.25, 3.7, -1.9, 40000.5]
    _install_fake_com(monkeypatch, [_make_channel("volt", expected, pda_type="int16")])

    df = read_ibadat("measurement.dat", raw_mode=False)

    assert np.issubdtype(df["volt"].dtype, np.floating)
    np.testing.assert_allclose(df["volt"].to_numpy(), expected)


def test_int16_raw_mode_casts_to_int16(monkeypatch: pytest.MonkeyPatch) -> None:
    raw_values = [-32768.0, -1.0, 0.0, 32767.0]
    _install_fake_com(monkeypatch, [_make_channel("raw_adc", raw_values, pda_type="int16")])

    df = read_ibadat("measurement.dat", raw_mode=True)

    assert df["raw_adc"].dtype == np.int16
    np.testing.assert_array_equal(df["raw_adc"].to_numpy(), np.array([-32768, -1, 0, 32767]))


def test_channel_direct_raw_mode_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_com(monkeypatch, [])
    raw_ch = _make_channel("volt", [0.25, 3.7, -1.9, 40000.5], pda_type="int16")

    scaled = IbaChannel(raw_ch).data()
    assert np.issubdtype(scaled.dtype, np.floating)
    np.testing.assert_allclose(scaled, [0.25, 3.7, -1.9, 40000.5])

    int_ch = _make_channel("adc", [-10.0, 0.0, 10.0, 100.0], pda_type="int16")
    unscaled = IbaChannel(int_ch, raw_mode=True).data()
    assert unscaled.dtype == np.int16
    np.testing.assert_array_equal(unscaled, np.array([-10, 0, 10, 100], dtype=np.int16))


def test_digital_channel_remains_bool_in_both_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_com(
        monkeypatch,
        [_make_channel("flag", [0.0, 1.0, 0.0, 1.0], pda_type="int16", digital=True)],
    )

    df_scaled = read_ibadat("measurement.dat", raw_mode=False)
    df_raw = read_ibadat("measurement.dat", raw_mode=True)

    assert df_scaled["flag"].dtype == np.bool_
    assert df_raw["flag"].dtype == np.bool_
    np.testing.assert_array_equal(df_scaled["flag"].to_numpy(), [False, True, False, True])
    np.testing.assert_array_equal(df_raw["flag"].to_numpy(), [False, True, False, True])
