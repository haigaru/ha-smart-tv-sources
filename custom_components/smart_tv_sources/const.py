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

DEFAULTS = {
    CONF_CHANNELS: "",
    CONF_APPS: "",
    CONF_KEEP_INPUTS: True,
    # TiviMate, viết theo kiểu mã app của TV Sony (com.sony.dtv.<gói>.<activity>)
    CONF_TUNER_APP: "com.sony.dtv.ar.tvplayer.tv.ar.tvplayer.tv.ui.MainActivity",
    CONF_ON_WAIT: 3,
    CONF_APP_WAIT: 5,
    CONF_APP_WAIT_COLD: 10,
}
