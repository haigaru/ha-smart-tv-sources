"""Hằng số."""

DOMAIN = "smart_tv_sources"

CONF_TV = "tv"
CONF_REMOTE = "remote"
CONF_CAST = "cast"
CONF_CHANNELS = "channels"
CONF_APPS = "apps"
CONF_KEEP_INPUTS = "keep_inputs"
CONF_TUNER_APP = "tuner_app"
CONF_ON_WAIT = "on_wait"
CONF_APP_WAIT = "app_wait"
CONF_APP_WAIT_COLD = "app_wait_cold"
# TV thường: cả ba mục đầu phải có đủ, không thì bỏ trống hết
CONF_POWER_SENSOR = "power_sensor"
CONF_IR_REMOTE = "ir_remote"
CONF_IR_CODE = "ir_code"
CONF_ON_WATTS = "on_watts"
CONF_CONFIRM_WAIT = "confirm_wait"
CONF_KEEP_BOX = "keep_box_on"

DEFAULTS = {
    CONF_CHANNELS: "",
    CONF_APPS: "",
    CONF_KEEP_INPUTS: True,
    # TiviMate, viết theo kiểu mã app của TV Sony (com.sony.dtv.<gói>.<activity>)
    CONF_TUNER_APP: "com.sony.dtv.ar.tvplayer.tv.ar.tvplayer.tv.ui.MainActivity",
    CONF_ON_WAIT: 3,
    CONF_APP_WAIT: 5,
    CONF_APP_WAIT_COLD: 10,
    CONF_ON_WATTS: 10,
    CONF_CONFIRM_WAIT: 30,
    CONF_KEEP_BOX: False,
}
