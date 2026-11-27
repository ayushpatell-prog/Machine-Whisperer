"""
Hardware abstraction for Raspberry Pi 4 GPIO and I2S peripherals.
Provides seamless cross-platform execution on Windows / Linux without crashing
when GPIO hardware is absent, while driving real GPIO pins on Raspberry Pi 4.
"""

import logging
from typing import Any

logger = logging.getLogger("machine_whisperer_hardware")

# Raspberry Pi 4 Hardware Pinout Configuration
BCM_GREEN_LED = 5       # Physical Pin 29 - Normal Status (ON when nominal)
BCM_RED_LED = 6         # Physical Pin 31 - Anomaly / Fault Alert (ON when abnormal)
BCM_BUZZER = 22         # Physical Pin 15 - Active-Low Alarm Buzzer (active_high=False)
BCM_I2S_BCLK = 18       # Physical Pin 12 - I2S Bit Clock
BCM_I2S_LRCLK = 19      # Physical Pin 35 - I2S Word Select / Left-Right Clock
BCM_I2S_DOUT = 20       # Physical Pin 38 - I2S Data Out (Mic SD)
I2S_VOLTAGE_RAIL = "3.3V (Physical Pin 1 / 17)"


class RPiHardwareController:
    """Controls Green/Red status LEDs and active-low Buzzer on Raspberry Pi 4."""

    def __init__(
        self,
        green_pin: int = BCM_GREEN_LED,
        red_pin: int = BCM_RED_LED,
        buzzer_pin: int = BCM_BUZZER,
    ):
        self.green_pin = green_pin
        self.red_pin = red_pin
        self.buzzer_pin = buzzer_pin

        self.is_real: bool = False
        self.green_led: Any = None
        self.red_led: Any = None
        self.buzzer: Any = None

        # Tracked software states for UI telemetry
        self.green_state: bool = True
        self.red_state: bool = False
        self.buzzer_state: bool = False

        self._init_hardware()

    def _init_hardware(self):
        """Attempt to bind physical Raspberry Pi GPIO via gpiozero."""
        try:
            from gpiozero import Buzzer, LED

            self.green_led = LED(self.green_pin)
            self.red_led = LED(self.red_pin)
            # Active-low buzzer: driving pin LOW activates the buzzer
            self.buzzer = Buzzer(self.buzzer_pin, active_high=False)
            self.is_real = True
            logger.info(
                f"[GPIO] Real Raspberry Pi 4 GPIO initialized: "
                f"Green=BCM {self.green_pin} (Pin 29), "
                f"Red=BCM {self.red_pin} (Pin 31), "
                f"Buzzer=BCM {self.buzzer_pin} (Pin 15, active-low)"
            )
        except Exception as err:
            self.is_real = False
            self.green_led = None
            self.red_led = None
            self.buzzer = None
            logger.info(f"[GPIO] Safe mock mode active on Windows / non-Pi platform ({err})")

        # Initial nominal state: Green ON, Red OFF, Buzzer OFF
        self.set_state(is_abnormal=False, is_voice=False)

    def set_state(self, is_abnormal: bool, is_voice: bool = False):
        """
        Update the physical actuators or mock states according to anomaly and voice status:
        - Normal operation (or Voice Ignored): Green ON, Red OFF, Buzzer OFF
        - Anomaly / Fault active: Green OFF, Red ON, Buzzer ON
        """
        if is_voice or not is_abnormal:
            # Nominal or speech-filtered state
            self.green_state = True
            self.red_state = False
            self.buzzer_state = False

            if self.is_real:
                try:
                    if self.green_led:
                        self.green_led.on()
                    if self.red_led:
                        self.red_led.off()
                    if self.buzzer:
                        self.buzzer.off()
                except Exception as e:
                    logger.warning(f"[GPIO] Error updating nominal pin outputs: {e}")
            else:
                logger.debug(
                    f"[MOCK GPIO] Nominal: Green BCM {self.green_pin}=ON, "
                    f"Red BCM {self.red_pin}=OFF, Buzzer BCM {self.buzzer_pin}=OFF"
                )
        else:
            # Active anomaly / fault alarm state
            self.green_state = False
            self.red_state = True
            self.buzzer_state = True

            if self.is_real:
                try:
                    if self.green_led:
                        self.green_led.off()
                    if self.red_led:
                        self.red_led.on()
                    if self.buzzer:
                        self.buzzer.on()
                except Exception as e:
                    logger.warning(f"[GPIO] Error updating alarm pin outputs: {e}")
            else:
                logger.debug(
                    f"[MOCK GPIO] ALARM: Green BCM {self.green_pin}=OFF, "
                    f"Red BCM {self.red_pin}=ON, Buzzer BCM {self.buzzer_pin}=ON (Active-Low)"
                )

    def get_status(self) -> dict[str, Any]:
        """Return comprehensive hardware pin status for UI telemetry and API."""
        return {
            "platform": "Raspberry Pi 4 (Real GPIO)" if self.is_real else "Windows / Safe Fallback (Mock GPIO)",
            "is_real_gpio": self.is_real,
            "green_led": {
                "bcm": self.green_pin,
                "physical_pin": 29,
                "state": self.green_state,
                "label": "Normal Status (BCM 5 / Pin 29)",
            },
            "red_led": {
                "bcm": self.red_pin,
                "physical_pin": 31,
                "state": self.red_state,
                "label": "Anomaly Alert (BCM 6 / Pin 31)",
            },
            "buzzer": {
                "bcm": self.buzzer_pin,
                "physical_pin": 15,
                "active_low": True,
                "state": self.buzzer_state,
                "label": "Active-Low Buzzer (BCM 22 / Pin 15)",
            },
            "i2s_microphones": {
                "model": "Dual INMP441 I2S Omnidirectional (Stereo)",
                "voltage": I2S_VOLTAGE_RAIL,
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
        """Turn off actuators and release GPIO handles gracefully."""
        if self.is_real:
            try:
                if self.green_led:
                    self.green_led.off()
                    self.green_led.close()
                if self.red_led:
                    self.red_led.off()
                    self.red_led.close()
                if self.buzzer:
                    self.buzzer.off()
                    self.buzzer.close()
                logger.info("[GPIO] Closed all physical GPIO pins.")
            except Exception as e:
                logger.warning(f"[GPIO] Error during cleanup: {e}")
