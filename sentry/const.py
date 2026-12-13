# Copyright 2016-2017 Versada <https://versada.eu/>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
import collections
import logging

from sentry_sdk import HttpTransport
from sentry_sdk.consts import DEFAULT_OPTIONS, VERSION
from sentry_sdk.integrations.logging import LoggingIntegration

import odoo.loglevels

_logger = logging.getLogger(__name__)

# sentry-sdk 2.x and 3.x are both supported. 3.0 removed or renamed several options
# this addon used to read (see get_sentry_options and get_sentry_logging).
SDK_VERSION = tuple(int(p) for p in VERSION.split(".")[:2] if p.isdigit())
SDK_3 = SDK_VERSION >= (3, 0)
# Sentry Logs batch from a background thread. Before 3.1.0 that batcher could
# deadlock against the logging lock (sentry-python#7775, fixed by #8479).
SENTRY_LOGS_MIN_VERSION = (3, 1)

# 3.x replaced send_default_pii with data_collection, whose defaults collect more
# than send_default_pii=False did (user identity, HTTP bodies, more headers and
# cookies). This is the restriction the 3.x migration guide gives to match it.
DATA_COLLECTION_NO_PII = {
    "user_info": False,
    "http_bodies": [],
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "queues": False,
    "http_headers": {
        "request": {
            "mode": "denylist",
            "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
        },
    },
    "cookies": {
        "mode": "denylist",
        "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
    },
    "url_query_params": {
        "mode": "denylist",
        "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
    },
}


def to_bool(value, default=False):
    """Odoo config values are strings: "False" must not be truthy."""
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def split_multiple(string, delimiter=",", strip_chars=None):
    """Splits :param:`string` and strips :param:`strip_chars` from values."""
    if not string:
        return []
    return [v.strip(strip_chars) for v in string.split(delimiter)]


def to_int_if_defined(value):
    if value == "" or value is None:
        return
    return int(value)


def to_float_if_defined(value):
    if value == "" or value is None:
        return
    return float(value)


SentryOption = collections.namedtuple("SentryOption", ["key", "default", "converter"])

# Mapping of Odoo logging level -> Python stdlib logging library log level.
LOG_LEVEL_MAP = {
    getattr(odoo.loglevels, f"LOG_{x}"): getattr(logging, x)
    for x in ("CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET")
}
DEFAULT_LOG_LEVEL = "warn"

ODOO_USER_EXCEPTIONS = [
    "odoo.exceptions.AccessDenied",
    "odoo.exceptions.AccessError",
    "odoo.exceptions.DeferredException",
    "odoo.exceptions.MissingError",
    "odoo.exceptions.RedirectWarning",
    "odoo.exceptions.UserError",
    "odoo.exceptions.ValidationError",
    "odoo.exceptions.Warning",
    "odoo.exceptions.except_orm",
]
DEFAULT_IGNORED_EXCEPTIONS = ",".join(ODOO_USER_EXCEPTIONS)

EXCLUDE_LOGGERS = ("werkzeug",)
DEFAULT_EXCLUDE_LOGGERS = ",".join(EXCLUDE_LOGGERS)

DEFAULT_ENVIRONMENT = "develop"

DEFAULT_TRANSPORT = "threaded"


def select_transport(name=DEFAULT_TRANSPORT):
    return {
        "threaded": HttpTransport,
    }.get(name, HttpTransport)


def sentry_logs_supported():
    return SDK_VERSION >= SENTRY_LOGS_MIN_VERSION


def get_sentry_logging(level=DEFAULT_LOG_LEVEL, logs_level=None):
    """The LoggingIntegration: warnings as breadcrumbs, `level` and up as events,
    and Sentry Logs only when `logs_level` is set (and the SDK can do it safely).

    The keyword names changed in 3.0: 2.x `level` (breadcrumbs) is 3.x
    `breadcrumb_level`, and 3.x `level` is the Sentry Logs level. Passing the 2.x
    arguments to 3.x turns Sentry Logs on, which is how this addon met #7775.
    """
    if level not in LOG_LEVEL_MAP:
        level = DEFAULT_LOG_LEVEL
    if logs_level and logs_level not in LOG_LEVEL_MAP:
        _logger.warning("sentry_logs_level %r is not a log level: ignored", logs_level)
        logs_level = None
    if logs_level and not sentry_logs_supported():
        _logger.warning(
            "sentry_logs_level needs sentry-sdk >= %s (sentry-python#7775), this "
            "is %s: Sentry Logs stay off",
            ".".join(map(str, SENTRY_LOGS_MIN_VERSION)),
            VERSION,
        )
        logs_level = None
    logs = LOG_LEVEL_MAP[logs_level] if logs_level else None

    if SDK_3:
        return LoggingIntegration(
            # Gather warnings into breadcrumbs regardless of actual logging level
            breadcrumb_level=logging.WARNING,
            event_level=LOG_LEVEL_MAP[level],
            level=logs,
        )
    # 2.x: Sentry Logs follow the enable_logs init option, never set here because
    # sentry_logs_supported() is False.
    return LoggingIntegration(
        # Gather warnings into breadcrumbs regardless of actual logging level
        level=logging.WARNING,
        event_level=LOG_LEVEL_MAP[level],
    )


def _sdk_option(key, converter=None, default=None):
    """A SentryOption for an init option this sdk still has, else None."""
    if key not in DEFAULT_OPTIONS:
        return None
    return SentryOption(
        key, DEFAULT_OPTIONS[key] if default is None else default, converter
    )


def get_sentry_options():
    """Init options read from `sentry_<key>`. Options the installed sdk dropped are
    left out; hooks.initialize_sentry maps the ones 3.x replaced."""
    res = [
        SentryOption("dsn", "", str.strip),
        SentryOption("transport", DEFAULT_OPTIONS["transport"], select_transport),
        SentryOption("logging_level", DEFAULT_LOG_LEVEL, None),
        # 3.x: replaced by data_collection's stack_frame_variables (hooks)
        _sdk_option("include_local_variables", to_bool),
        SentryOption(
            "max_breadcrumbs", DEFAULT_OPTIONS["max_breadcrumbs"], to_int_if_defined
        ),
        SentryOption("release", DEFAULT_OPTIONS["release"], None),
        SentryOption("environment", DEFAULT_OPTIONS["environment"], None),
        SentryOption("server_name", DEFAULT_OPTIONS["server_name"], None),
        SentryOption("shutdown_timeout", DEFAULT_OPTIONS["shutdown_timeout"], None),
        SentryOption("integrations", DEFAULT_OPTIONS["integrations"], None),
        SentryOption(
            "in_app_include", DEFAULT_OPTIONS["in_app_include"], split_multiple
        ),
        SentryOption(
            "in_app_exclude", DEFAULT_OPTIONS["in_app_exclude"], split_multiple
        ),
        SentryOption(
            "default_integrations", DEFAULT_OPTIONS["default_integrations"], None
        ),
        SentryOption("dist", DEFAULT_OPTIONS["dist"], None),
        SentryOption(
            "sample_rate", DEFAULT_OPTIONS["sample_rate"], to_float_if_defined
        ),
        # 3.x: replaced by data_collection (hooks)
        _sdk_option("send_default_pii", to_bool),
        SentryOption("http_proxy", DEFAULT_OPTIONS["http_proxy"], None),
        SentryOption("https_proxy", DEFAULT_OPTIONS["https_proxy"], None),
        SentryOption("ignore_exceptions", DEFAULT_IGNORED_EXCEPTIONS, split_multiple),
        SentryOption(
            "max_request_body_size", DEFAULT_OPTIONS["max_request_body_size"], None
        ),
        # 3.x turned this on by default; keep 2.x's default unless configured
        SentryOption("attach_stacktrace", False, to_bool),
        SentryOption("ca_certs", DEFAULT_OPTIONS["ca_certs"], None),
        # 3.x: removed, in favour of trace_propagation_targets
        _sdk_option("propagate_traces", to_bool),
        SentryOption(
            "traces_sample_rate",
            DEFAULT_OPTIONS["traces_sample_rate"],
            to_float_if_defined,
        ),
    ]

    if "auto_enabling_integrations" in DEFAULT_OPTIONS:
        res.append(
            SentryOption(
                "auto_enabling_integrations",
                DEFAULT_OPTIONS["auto_enabling_integrations"],
                None,
            )
        )

    return [option for option in res if option]
