import os
from config import config
from core.boot_timing import boot_anchor, boot_mark, boot_timing_enabled
from core.logger import logger

def is_root():
    return os.geteuid() == 0

def hal_init():
    use_mock = config.MOCK_HARDWARE or not is_root()
    
    from hal.hal_gui import HalGui
    gui = HalGui()
    
    if use_mock:
        logger.info(f"Initializing HAL in MOCK mode (config.MOCK_HARDWARE={config.MOCK_HARDWARE}, is_root={is_root()})")
        from hal.hal_mock import MockMeterControl, MockPowerControl, MockDrmControl, MockMipiDsiControl
        meter = MockMeterControl()
        power = MockPowerControl()
        dsi = MockMipiDsiControl()
        drm = MockDrmControl()
    else:
        logger.info("Initializing HAL in REAL mode")
        from hal.hal_meter import HalMeterControl
        from hal.hal_drm import HalDrmControl
        from hal.hal_mipi_dsi_control import HalMipiDsiControl
        from hal.hal_power import HalPowerControl
        meter = HalMeterControl()
        power = HalPowerControl()
        dsi = HalMipiDsiControl()
        drm = HalDrmControl()

    mode = "mock" if use_mock else "real"
    if boot_timing_enabled():
        boot_mark(boot_anchor(), "hal_init: complete", extra=f"mode={mode}")
    return {"meter": meter, "power": power, "dsi": dsi, "drm": drm, "gui": gui, "mode": mode}

if __name__ == '__main__':
    hal_init()