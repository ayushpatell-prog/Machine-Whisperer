"""
Hardware abstraction for Raspberry Pi 4 GPIO and I2S peripherals.
Provides seamless cross-platform execution on Windows / Linux without crashing
when GPIO hardware is absent, while driving real GPIO pins on Raspberry Pi 4.

Supports 2-machine, 2-mic independent LED and buzzer logic:
- Machine A (Left / Mic 0):
  - Green Status LED: BCM 5  (Physical Pin 29) - ON when Machine A is normal
  - Red Alarm LED:    BCM 6  (Physical Pin 31) - ON when Machine A has fault
- Machine B (Right / Mic 1):
  - Green Status LED: BCM 13 (Physical Pin 33) - ON when Machine B is normal
  - Red Alarm LED:    BCM 26 (Physical Pin 37) - ON when Machine B has fault
- Shared Piezo Buzzer:
  - BCM 22 (Physical Pin 15, active_high=False) - ON when either machine alarm debounces and buzzer enabled
- Dual INMP441 I2S Microphones:
  - BCLK:  BCM 18 (Physical Pin 12)
  - LRCLK: BCM 19 (Physical Pin 35)
  - DOUT:  BCM 20 (Physical Pin 38)
  - Power: 3.3V Rail (Physical Pin 1 or 17)
"""

import logging
import os
from typing import Any

logger = logging.getLogger("machine_whisperer_hardware")

# Raspberry Pi 4 Hardware Pinout Configuration
# Machine A (Left / Mic 0)
BCM_M1_GREEN = 5        # Physical Pin 29
BCM_M1_RED = 6          # Physical Pin 31

# Machine B (Right / Mic 1)
BCM_M2_GREEN = 13       # Physical Pin 33
BCM_M2_RED = 26         # Physical Pin 37

# Shared Active-Low Piezo Buzzer
BCM_BUZZER = 22         # Physical Pin 15 (active_high=False)

# Dual INMP441 Stereo I2S Microphones
BCM_I2S_BCLK = 18       # Physical Pin 12
BCM_I2S_LRCLK = 19      # Physical Pin 35
BCM_I2S_DOUT = 20       # Physical Pin 38
I2S_VOLTAGE_RAIL = "3.3V (Physical Pin 1 / 17)"


def is_buzzer_enabled() -> bool:
    """Return True if buzzer output is enabled in environment (default True unless explicitly 0/false)."""
    val = os.environ.get("MW_BUZZER_ENABLED", os.environ.get("BUZZER", "1")).strip().lower()
    return val not in ("0", "false", "no", "off", "disabled")


def _safe_init_device(device_cls: Any, pin_num: int, **kwargs: Any) -> Any:
    """
    Safely initialize a gpiozero Device (LED, Buzzer, etc.) on pin_num.
    Handles 'pin already in use' errors gracefully by releasing any
    lingering reservations in gpiozero's device registry or pin_factory.
    Handles kernel-busy / reserved pins without crashing the application.
    """
    # Step 1: Close any existing device in gpiozero._all_devices on this pin
    try:
        from gpiozero import Device
        for d in list(getattr(Device, "_all_devices", [])):
            try:
                p = getattr(d, "pin", None)
                if p is not None and getattr(p, "number", None) == pin_num:
                    d.close()
            except Exception:
                pass
    except Exception:
        pass

    # Step 2: Release pin if present in Device.pin_factory pins dictionary
    try:
        from gpiozero import Device
        factory = getattr(Device, "pin_factory", None)
        if factory is not None and hasattr(factory, "pins") and pin_num in factory.pins:
            try:
                factory.pins[pin_num].close()
            except Exception:
                pass
    except Exception:
        pass

    # Step 3: Attempt instantiation
    try:
        return device_cls(pin_num, **kwargs)
    except Exception as exc:
        # Step 4: If still in use, try factory pin release and retry once
        try:
            from gpiozero import Device
            factory = getattr(Device, "pin_factory", None)
            if factory is not None and hasattr(factory, "release_pins"):
                factory.release_pins(Device, pin_num)
            return device_cls(pin_num, **kwargs)
        except Exception as retry_exc:
            logger.warning(
                f"[GPIO] Could not bind {device_cls.__name__} to BCM {pin_num}: {retry_exc} (initial: {exc})"
            )
            return None


class RPiHardwareController:
    """Controls independent Green/Red status LEDs for Machine A & Machine B and shared active-low Buzzer."""

    def __init__(
        self,
        m1_green_pin: int = BCM_M1_GREEN,
        m1_red_pin: int = BCM_M1_RED,
        m2_green_pin: int = BCM_M2_GREEN,
        m2_red_pin: int = BCM_M2_RED,
        buzzer_pin: int = BCM_BUZZER,
    ):
        self.m1_green_pin = m1_green_pin
        self.m1_red_pin = m1_red_pin
        self.m2_green_pin = m2_green_pin
        self.m2_red_pin = m2_red_pin
        self.buzzer_pin = buzzer_pin

        self.is_real: bool = False
        self.m1_green_led: Any = None
        self.m1_red_led: Any = None
        self.m2_green_led: Any = None
        self.m2_red_led: Any = None
        self.buzzer: Any = None
        self._buzzer_enabled_override: bool | None = None

        # Tracked software states for UI telemetry
        self.m1_green_state: bool = True
        self.m1_red_state: bool = False
        self.m2_green_state: bool = True
        self.m2_red_state: bool = False
        self.buzzer_state: bool = False

        # Legacy compatibility aliases
        self.green_pin = m1_green_pin
        self.red_pin = m1_red_pin
        self.green_state: bool = True
        self.red_state: bool = False

        self._init_hardware()

    @property
    def buzzer_enabled(self) -> bool:
        """Return True if buzzer output is currently enabled."""
        if self._buzzer_enabled_override is not None:
            return self._buzzer_enabled_override
        return is_buzzer_enabled()

    @buzzer_enabled.setter
    def buzzer_enabled(self, val: bool | None):
        self._buzzer_enabled_override = val

    def _init_hardware(self):
        """Attempt to bind physical Raspberry Pi GPIO via gpiozero safely."""
        try:
            from gpiozero import Buzzer, LED
            has_gpiozero = True
        except ImportError as err:
            has_gpiozero = False
            self.is_real = False
            logger.info(f"[GPIO] Safe mock mode active on Windows / non-Pi platform ({err})")
            return

        if has_gpiozero:
            self.m1_green_led = _safe_init_device(LED, self.m1_green_pin)
            self.m1_red_led = _safe_init_device(LED, self.m1_red_pin)
            self.m2_green_led = _safe_init_device(LED, self.m2_green_pin)
            self.m2_red_led = _safe_init_device(LED, self.m2_red_pin)
            # Active-low buzzer: driving pin LOW activates the buzzer
            self.buzzer = _safe_init_device(Buzzer, self.buzzer_pin, active_high=False)

            active_devs = [
                d for d in (self.m1_green_led, self.m1_red_led, self.m2_green_led, self.m2_red_led, self.buzzer)
                if d is not None
            ]
            if active_devs:
                self.is_real = True
                logger.info(
                    f"[GPIO] Real Raspberry Pi 4 GPIO initialized ({len(active_devs)}/5 pins active): "
                    f"Machine_A_Green=BCM {self.m1_green_pin} ({'OK' if self.m1_green_led else 'UNAVAIL'}), "
                    f"Machine_A_Red=BCM {self.m1_red_pin} ({'OK' if self.m1_red_led else 'UNAVAIL'}), "
                    f"Machine_B_Green=BCM {self.m2_green_pin} ({'OK' if self.m2_green_led else 'UNAVAIL'}), "
                    f"Machine_B_Red=BCM {self.m2_red_pin} ({'OK' if self.m2_red_led else 'UNAVAIL'}), "
                    f"Buzzer=BCM {self.buzzer_pin} active-low ({'OK' if self.buzzer else 'UNAVAIL'})"
                )
            else:
                self.is_real = False
                logger.info("[GPIO] No physical pins could be claimed; operating in safe mock mode.")

        # Initial nominal state: both machines GREEN, buzzer OFF
        self.set_machine_states(
            m1_abnormal=False,
            m1_alarm=False,
            m2_abnormal=False,
            m2_alarm=False,
        )

    def reinit(self):
        """Clean up existing pins and re-initialize hardware safely."""
        self.cleanup()
        self._init_hardware()

    def set_machine_states(
        self,
        m1_abnormal: bool = False,
        m1_alarm: bool = False,
        m2_abnormal: bool = False,
        m2_alarm: bool = False,
        m1_voice: bool = False,
        m2_voice: bool = False,
    ):
        """
        Update independent actuators for Machine A and Machine B:
        - When both motors normal: Machine A GREEN, Machine B GREEN, Buzzer OFF
        - When damaged sound played into mic 0: Machine A RED, Machine B GREEN, Buzzer ON when alarm active
        - When damaged sound played into mic 1: Machine A GREEN, Machine B RED, Buzzer ON when alarm active
        - Voice rejection keeps respective machine in GREEN state and buzzer OFF.
        - Buzzer sounds only if alarm is active AND buzzer output is enabled.
        """
        # Machine A Green/Red
        self.m1_green_state = (not m1_abnormal) or m1_voice
        self.m1_red_state = m1_abnormal and (not m1_voice)

        # Machine B Green/Red
        self.m2_green_state = (not m2_abnormal) or m2_voice
        self.m2_red_state = m2_abnormal and (not m2_voice)

        # Buzzer activates when either machine has an active debounced alarm AND buzzer output is enabled
        alarm_active = bool((m1_alarm and not m1_voice) or (m2_alarm and not m2_voice))
        self.buzzer_state = bool(alarm_active and self.buzzer_enabled)

        # Backward compatibility aliases
        self.green_state = self.m1_green_state and self.m2_green_state
        self.red_state = self.m1_red_state or self.m2_red_state

        if self.is_real:
            try:
                if self.m1_green_led is not None:
                    self.m1_green_led.on() if self.m1_green_state else self.m1_green_led.off()
                if self.m1_red_led is not None:
                    self.m1_red_led.on() if self.m1_red_state else self.m1_red_led.off()
                if self.m2_green_led is not None:
                    self.m2_green_led.on() if self.m2_green_state else self.m2_green_led.off()
                if self.m2_red_led is not None:
                    self.m2_red_led.on() if self.m2_red_state else self.m2_red_led.off()
                if self.buzzer is not None:
                    self.buzzer.on() if self.buzzer_state else self.buzzer.off()
            except Exception as e:
                logger.warning(f"[GPIO] Error updating pin outputs: {e}")
        else:
            logger.debug(
                f"[MOCK GPIO] Machine A(Mic 0)={'RED' if self.m1_red_state else 'GREEN'}, "
                f"Machine B(Mic 1)={'RED' if self.m2_red_state else 'GREEN'}, "
                f"Buzzer={'ON' if self.buzzer_state else 'OFF'}"
            )

    def set_single_machine_state(
        self,
        mic_or_machine: str | int,
        is_abnormal: bool,
        is_alarm: bool,
        is_voice: bool = False,
        preserve_other: bool = False,
    ):
        """
        Update a single machine / mic while ensuring per-channel independence:
        - When testing mic 0 (Machine A): updates Machine A state; if preserve_other is False, ensures Machine B is nominal GREEN.
        - When testing mic 1 (Machine B): updates Machine B state; if preserve_other is False, ensures Machine A is nominal GREEN.
        - Buzzer sounds only when the active machine alarm debounces and buzzer is enabled.
        """
        s = str(mic_or_machine).lower().strip()
        is_m1 = s in (
            "0", "mic 0", "mic_0", "mic0", "machine a", "machine_a", "fan_id_00", "machine_1", "m1", "left", "ch0", "channel 0"
        )
        if is_m1:
            m2_abnormal = self.m2_red_state if preserve_other else False
            m2_alarm = (self.buzzer_state and self.m2_red_state) if preserve_other else False
            self.set_machine_states(
                m1_abnormal=is_abnormal,
                m1_alarm=is_alarm,
                m2_abnormal=m2_abnormal,
                m2_alarm=m2_alarm,
                m1_voice=is_voice,
                m2_voice=False,
            )
        else:
            m1_abnormal = self.m1_red_state if preserve_other else False
            m1_alarm = (self.buzzer_state and self.m1_red_state) if preserve_other else False
            self.set_machine_states(
                m1_abnormal=m1_abnormal,
                m1_alarm=m1_alarm,
                m2_abnormal=is_abnormal,
                m2_alarm=is_alarm,
                m1_voice=False,
                m2_voice=is_voice,
            )

    def set_state(self, is_abnormal: bool, is_voice: bool = False):
        """Backward-compatible single-machine state updater."""
        self.set_machine_states(
            m1_abnormal=is_abnormal,
            m1_alarm=is_abnormal,
            m2_abnormal=False,
            m2_alarm=False,
            m1_voice=is_voice,
            m2_voice=False,
        )

    def set_buzzer(self, state: bool):
        """Direct control of buzzer state."""
        self.buzzer_state = bool(state and self.buzzer_enabled)
        if self.is_real and self.buzzer is not None:
            try:
                self.buzzer.on() if self.buzzer_state else self.buzzer.off()
            except Exception as e:
                logger.warning(f"[GPIO] Error updating buzzer: {e}")

    def set_led(self, machine: str, color: str, state: bool):
        """Direct control of individual machine LEDs."""
        m_str = str(machine).lower().strip()
        col_str = str(color).lower().strip()
        is_m1 = m_str in ("machine a", "machine_a", "m1", "0", "left")
        if is_m1:
            if col_str in ("green", "ok"):
                self.m1_green_state = bool(state)
                if self.is_real and self.m1_green_led is not None:
                    self.m1_green_led.on() if self.m1_green_state else self.m1_green_led.off()
            elif col_str in ("red", "fault", "alarm"):
                self.m1_red_state = bool(state)
                if self.is_real and self.m1_red_led is not None:
                    self.m1_red_led.on() if self.m1_red_state else self.m1_red_led.off()
        else:
            if col_str in ("green", "ok"):
                self.m2_green_state = bool(state)
                if self.is_real and self.m2_green_led is not None:
                    self.m2_green_led.on() if self.m2_green_state else self.m2_green_led.off()
            elif col_str in ("red", "fault", "alarm"):
                self.m2_red_state = bool(state)
                if self.is_real and self.m2_red_led is not None:
                    self.m2_red_led.on() if self.m2_red_state else self.m2_red_led.off()

    def get_status(self) -> dict[str, Any]:
        """Return comprehensive hardware pin status for UI telemetry and API."""
        mach_a_data = {
            "id": "Machine A",
            "name": "Machine A (Mic 0 / Left)",
            "channel": 0,
            "indicator": "RED" if self.m1_red_state else "GREEN",
            "green_led": {
                "bcm": self.m1_green_pin,
                "physical_pin": 29,
                "state": self.m1_green_state,
                "hardware_active": self.m1_green_led is not None,
                "label": "Machine A Green (BCM 5 / Pin 29)",
            },
            "red_led": {
                "bcm": self.m1_red_pin,
                "physical_pin": 31,
                "state": self.m1_red_state,
                "hardware_active": self.m1_red_led is not None,
                "label": "Machine A Red (BCM 6 / Pin 31)",
            },
        }

        mach_b_data = {
            "id": "Machine B",
            "name": "Machine B (Mic 1 / Right)",
            "channel": 1,
            "indicator": "RED" if self.m2_red_state else "GREEN",
            "green_led": {
                "bcm": self.m2_green_pin,
                "physical_pin": 33,
                "state": self.m2_green_state,
                "hardware_active": self.m2_green_led is not None,
                "label": "Machine B Green (BCM 13 / Pin 33)",
            },
            "red_led": {
                "bcm": self.m2_red_pin,
                "physical_pin": 37,
                "state": self.m2_red_state,
                "hardware_active": self.m2_red_led is not None,
                "label": "Machine B Red (BCM 26 / Pin 37)",
            },
        }

        return {
            "platform": "Raspberry Pi 4 (Real GPIO)" if self.is_real else "Windows / Safe Fallback (Mock GPIO)",
            "is_real_gpio": self.is_real,
            "machine_a": mach_a_data,
            "machine_b": mach_b_data,
            # Backward-compatible aliases
            "machine_1": mach_a_data,
            "machine_2": mach_b_data,
            "buzzer": {
                "bcm": self.buzzer_pin,
                "physical_pin": 15,
                "active_low": True,
                "state": self.buzzer_state,
                "enabled": self.buzzer_enabled,
                "hardware_active": self.buzzer is not None,
                "label": "Active-Low Buzzer (BCM 22 / Pin 15)",
            },
            # Legacy compatibility fields
            "green_led": {
                "bcm": self.m1_green_pin,
                "physical_pin": 29,
                "state": self.m1_green_state and self.m2_green_state,
                "label": "Normal Status (BCM 5 / Pin 29)",
            },
            "red_led": {
                "bcm": self.m1_red_pin,
                "physical_pin": 31,
                "state": self.m1_red_state or self.m2_red_state,
                "label": "Anomaly Alert (BCM 6 / Pin 31)",
            },
            "i2s_microphones": {
                "model": "Dual INMP441 I2S Omnidirectional (Stereo)",
                "voltage": I2S_VOLTAGE_RAIL,
                "channels": {
                    "mic_0": "Channel 0 (Left) -> Machine A",
                    "mic_1": "Channel 1 (Right) -> Machine B",
                },
                "bclk_pin": {
                    "bcm": BCM_I2S_BCLK,
                    "physical_pin": 12,
                    "label": "Bit Clock (BCLK)",
                },
                "lrclk_pin": {
                    "bcm": BCM_I2S_LRCLK,
                    "physical_pin": 35,
                    "label": "Word Select / Left-Right (LRCLK/WS)",
                },
                "dout_pin": {
                    "bcm": BCM_I2S_DOUT,
                    "physical_pin": 38,
                    "label": "Serial Data Output (DOUT/SD)",
                },
                "status": "Ready (3.3V Stereo I2S Bus)",
            },
        }

    def cleanup(self):
        """Turn off actuators, silence buzzer, and release GPIO handles gracefully."""
        self.m1_green_state = False
        self.m1_red_state = False
        self.m2_green_state = False
        self.m2_red_state = False
        self.buzzer_state = False

        devices = [
            ("m1_green", self.m1_green_led),
            ("m1_red", self.m1_red_led),
            ("m2_green", self.m2_green_led),
            ("m2_red", self.m2_red_led),
            ("buzzer", self.buzzer),
        ]
        for name, dev in devices:
            if dev is not None:
                try:
                    dev.off()
                except Exception as e:
                    logger.debug(f"[GPIO] dev.off() on {name}: {e}")
                try:
                    dev.close()
                except Exception as e:
                    logger.debug(f"[GPIO] dev.close() on {name}: {e}")

        self.m1_green_led = None
        self.m1_red_led = None
        self.m2_green_led = None
        self.m2_red_led = None
        self.buzzer = None
        self.is_real = False
        logger.info("[GPIO] Cleaned up physical GPIO pins.")


# Global default controller instance for the application
hardware = RPiHardwareController()
