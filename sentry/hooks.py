# Copyright 2016-2017 Versada <https://versada.eu/>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import warnings
from collections import abc
from configparser import ConfigParser

import odoo.http
import odoo.http.router
from odoo.service.server import server
from odoo.tools import config

from . import const
from .logutils import (
    InvalidGitRepository,
    SanitizeOdooCookiesProcessor,
    fetch_git_sha,
    get_extra_context,
)

_logger = logging.getLogger(__name__)

try:
    from odoo.addons.server_environment import serv_config

    if serv_config.has_section("sentry"):
        sentry_config = serv_config["sentry"]
    else:
        sentry_config = {}
except ImportError:
    sentry_config = {}
    cfg_path = config.get("config")
    if cfg_path:
        cp = ConfigParser(interpolation=None)
        cp.read(cfg_path)
        if cp.has_section("sentry"):
            sentry_config = dict(cp["sentry"])

HAS_SENTRY_SDK = True
_ORIGINAL_APPLICATION_CALL = None
try:
    import sentry_sdk
    from sentry_sdk.integrations import logging as sentry_logging
    from sentry_sdk.integrations.threading import ThreadingIntegration
    from sentry_sdk.integrations.wsgi import SentryWsgiMiddleware
except ImportError:  # pragma: no cover
    HAS_SENTRY_SDK = False  # pragma: no cover
    _logger.debug(
        "Cannot import 'sentry-sdk'.\
                        Please make sure it is installed."
    )  # pragma: no cover


def before_send(event, hint):
    """Prevent the capture of any exceptions in
    the DEFAULT_IGNORED_EXCEPTIONS list
        -- or --
    Add context to event if include_context is True
    and sanitize sensitive data"""

    exc_info = hint.get("exc_info")
    if exc_info is None and "log_record" in hint:
        # Odoo handles UserErrors by logging the raw exception rather
        # than a message string in odoo/http.py
        try:
            module_name = hint["log_record"].msg.__module__
            class_name = hint["log_record"].msg.__class__.__name__
            qualified_name = module_name + "." + class_name
        except AttributeError:
            qualified_name = "not found"

        if qualified_name in const.DEFAULT_IGNORED_EXCEPTIONS:
            return None

    if event.setdefault("tags", {}).get("include_context"):
        # sentry-sdk 3.x drops the event when a callback raises: a failure to read
        # the request must cost the context, not the event.
        try:
            cxtest = get_extra_context(odoo.http.request)
        except Exception:
            _logger.debug("sentry: could not read the request context", exc_info=True)
            cxtest = {}
        info_request = ["tags", "user", "extra", "request"]

        for item in info_request:
            info_item = event.setdefault(item, {})
            info_item.update(cxtest.setdefault(item, {}))

    raven_processor = SanitizeOdooCookiesProcessor()
    raven_processor.process(event)

    return event


def ignore_logger_everywhere(name):
    """Keep logger `name` out of events, breadcrumbs and Sentry Logs.

    3.0 swapped the names: 2.x `ignore_logger` covers events and breadcrumbs (and
    `ignore_logger_for_sentry_logs` the logs), while 3.x `ignore_logger` covers
    only Sentry Logs and `ignore_logger_for_events` the rest. Calling
    `ignore_logger` alone on 3.x would leave werkzeug in every event.
    """
    for func in (
        "ignore_logger_for_events",
        "ignore_logger",
        "ignore_logger_for_sentry_logs",
    ):
        if hasattr(sentry_logging, func):
            getattr(sentry_logging, func)(name)


def _sdk3_options(config):
    """Init options for sentry-sdk 3.x that stand in for the 2.x ones it removed.

    - send_default_pii -> data_collection. Its defaults collect more than
      send_default_pii=False did, so unless PII was asked for, apply the
      restriction the 3.x migration guide gives to match it.
    - include_local_variables -> data_collection's stack_frame_variables. 3.x no
      longer scrubs frame variables by default; denylist mode keeps 2.x's scrubbing
      of names such as password or token (this addon's processor still runs too).
    - propagate_traces: removed, in favour of trace_propagation_targets.
    """
    send_pii = const.to_bool(config.get("sentry_send_default_pii"), False)
    local_vars = const.to_bool(config.get("sentry_include_local_variables"), True)
    data_collection = {} if send_pii else dict(const.DATA_COLLECTION_NO_PII)
    data_collection["stack_frame_variables"] = (
        {"mode": "denylist"} if local_vars else False
    )
    if config.get("sentry_propagate_traces") not in (None, ""):
        _logger.warning(
            "sentry_propagate_traces is ignored by sentry-sdk %s: set "
            "trace_propagation_targets instead",
            ".".join(map(str, const.SDK_VERSION)),
        )
    return {"data_collection": data_collection}


def get_odoo_commit(odoo_dir):
    """Attempts to get Odoo git commit from :param:`odoo_dir`."""
    if not odoo_dir:
        return
    try:
        return fetch_git_sha(odoo_dir)
    except InvalidGitRepository:
        _logger.debug("Odoo directory: '%s' not a valid git repository", odoo_dir)


def initialize_sentry(config):
    """Setup an instance of :class:`sentry_sdk.Client`.
    :param config: Sentry configuration
    :param client: class used to instantiate the sentry_sdk client.
    """
    enabled = config.get("sentry_enabled", False)
    if not (HAS_SENTRY_SDK and enabled):
        return
    _logger.info("Initializing sentry...")
    if config.get("sentry_odoo_dir") and config.get("sentry_release"):
        _logger.debug(
            "Both sentry_odoo_dir and \
                       sentry_release defined, choosing sentry_release"
        )
    if config.get("sentry_transport"):
        warnings.warn(
            "`sentry_transport` has been deprecated.  "
            "Its not neccesary send it, will use `HttpTranport` by default.",
            DeprecationWarning,
            stacklevel=1,
        )
    options = {}
    for option in const.get_sentry_options():
        value = config.get(f"sentry_{option.key}", option.default)
        if isinstance(option.converter, abc.Callable):
            value = option.converter(value)
        options[option.key] = value

    exclude_loggers = const.split_multiple(
        config.get("sentry_exclude_loggers", const.DEFAULT_EXCLUDE_LOGGERS)
    )

    if not options.get("release"):
        options["release"] = config.get(
            "sentry_release", get_odoo_commit(config.get("sentry_odoo_dir"))
        )

    # Change name `ignore_exceptions` (with raven)
    # to `ignore_errors' (sentry_sdk)
    options["ignore_errors"] = options["ignore_exceptions"]
    del options["ignore_exceptions"]

    options["before_send"] = before_send

    if const.SDK_3:
        options.update(_sdk3_options(config))
    elif not options.get("send_default_pii"):
        # Unset means the same, and 2.78+ warns that send_default_pii is
        # deprecated whenever it is passed at all, False included.
        options.pop("send_default_pii", None)

    options["integrations"] = [
        const.get_sentry_logging(
            options["logging_level"], config.get("sentry_logs_level") or None
        ),
        # propagate_hub is the deprecated name of propagate_scope. Which scopes a
        # new thread gets depends on the sdk: 2.22.0 hands it its parent's own
        # scope objects (Odoo's cron threads then share one set of tags and
        # breadcrumbs), 2.78.0 a fork of them.
        ThreadingIntegration(propagate_scope=True),
    ]
    # Remove logging_level, since in sentry_sdk is include in 'integrations'
    del options["logging_level"]

    sentry_sdk.init(**options)
    # 2.x returns an init guard, 3.x nothing: hand back the client itself.
    client = sentry_sdk.get_client()

    # On the global scope, not this thread's isolation scope: Odoo's threaded server
    # runs each connection in a fresh contextvars.Context (odoo/service/server.py),
    # where this thread's scopes are not visible. A tag set here would then be
    # missing from every request's event, and before_send would add no user or
    # request context to it.
    sentry_sdk.get_global_scope().set_tag(
        "include_context", config.get("sentry_include_context", True)
    )

    if exclude_loggers:
        for item in exclude_loggers:
            ignore_logger_everywhere(item)

    global _ORIGINAL_APPLICATION_CALL

    # The server app is already registered so patch it here.
    # this is mostly a defensive fallback
    if server and server.app is not odoo.http.router.root:
        server.app = SentryWsgiMiddleware(server.app)

    # Patch the actual WSGI entrypoint while keeping
    # odoo.http.router.Application as a class
    # odoo.http.router.root as the regular root/application object
    if _ORIGINAL_APPLICATION_CALL is None:
        _ORIGINAL_APPLICATION_CALL = odoo.http.router.Application.__call__

        def sentry_application_call(self, environ, start_response):
            middleware = getattr(self, "_sentry_wsgi_middleware", None)
            if middleware is None:
                middleware = SentryWsgiMiddleware(
                    _ORIGINAL_APPLICATION_CALL.__get__(self, type(self))
                )
                self._sentry_wsgi_middleware = middleware
            return middleware(environ, start_response)

        odoo.http.router.Application.__call__ = sentry_application_call

    if config.get("sentry_startup_message", True) not in (False, "False", "false"):
        with sentry_sdk.new_scope() as scope:
            scope.set_extra("debug", False)
            sentry_sdk.capture_message("Starting Odoo Server", "info")

    return client


def post_load():
    initialize_sentry(sentry_config)
