from .ktg import KtgBackend
from .xf import XfBackend
from .dt import DtBackend

BACKENDS = {"ktg": KtgBackend, "xf": XfBackend, "dt": DtBackend}


def create_backend(config):
    try:
        backend = BACKENDS[config.camera_type]
    except KeyError:
        raise ValueError(f"未知相機類型：{config.camera_type}") from None
    if config.camera_type == "xf" and not 72 <= config.xf_response_size <= 4096:
        raise ValueError("XF 回傳長度必須介於 72 與 4096 bytes")
    instance = backend(config.device_ip, config.device_port,
                       timeout=config.gcu_io_timeout,
                       telemetry_timeout=config.gcu_telemetry_timeout)
    if config.camera_type == "xf":
        instance.response_size = config.xf_response_size
    return instance
