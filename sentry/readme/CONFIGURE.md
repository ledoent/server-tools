The following additional configuration options can be added to your Odoo
configuration file:

[TABLE]

Other [client
arguments](https://docs.sentry.io/platforms/python/configuration/) can
be configured by prepending the argument name with *sentry\_* in your
Odoo config file. Currently supported additional client arguments are:
`with_locals, max_breadcrumbs, release, environment, server_name, shutdown_timeout, in_app_include, in_app_exclude, default_integrations, dist, sample_rate, send_default_pii, http_proxy, https_proxy, request_bodies, debug, attach_stacktrace, ca_certs, propagate_traces, traces_sample_rate, auto_enabling_integrations`.

## sentry-sdk 2.x and 3.x

The addon runs on sentry-sdk 2.x and on 3.x. Under 3.x it translates the
options 3.0 removed:

- `sentry_send_default_pii` becomes 3.x's `data_collection`. Unless PII is
  asked for, the addon applies the restriction the 3.x migration guide gives to
  match `send_default_pii=False`, because `data_collection`'s own defaults
  collect more (user identity, HTTP bodies, more headers and cookies).
- `sentry_include_local_variables` becomes `stack_frame_variables`, in denylist
  mode, so frame variables named like `password` or `token` stay scrubbed as
  they were in 2.x.
- `sentry_propagate_traces` is ignored, with a warning: 3.x replaced it with
  `trace_propagation_targets`.
- `sentry_attach_stacktrace` keeps 2.x's default (off); 3.x turned it on.

`sentry_exclude_loggers` keeps those loggers out of events, breadcrumbs and
Sentry Logs on both. (3.x renamed the calls: its `ignore_logger` only covers
Sentry Logs.)

Sentry Logs are off unless `sentry_logs_level` is set (for example
`sentry_logs_level = warn`). It takes effect from sentry-sdk 3.1.0, whose log
batcher no longer deadlocks against the logging lock (sentry-python#7775); on
older versions the addon logs a warning and leaves them off. Under heavy
logging, 3.1.0 drops logs once its queue is full (reported as `queue_overflow`),
and `flush()` does not wait for a batch the background thread is already
sending, so the last batch before a shutdown can be lost. Do not pass a
`level` to a `LoggingIntegration` of your own on 3.x expecting 2.x's meaning:
in 3.x it is the Sentry Logs level.

## Example Odoo configuration

Below is an example of Odoo configuration file with *Odoo Sentry*
options:

    [options]
    (...)
    server_wide_modules = web,sentry

    [sentry]
    sentry_dsn = https://<public_key>:<secret_key>@sentry.example.com/<project id>
    sentry_enabled = true
    sentry_logging_level = warn
    sentry_exclude_loggers = werkzeug
    sentry_ignore_exceptions = odoo.exceptions.AccessDenied,
        odoo.exceptions.AccessError,odoo.exceptions.MissingError,
        odoo.exceptions.RedirectWarning,odoo.exceptions.UserError,
        odoo.exceptions.ValidationError,odoo.exceptions.Warning,
        odoo.exceptions.except_orm
    sentry_include_context = true
    sentry_environment = production
    sentry_release = 1.3.2
    sentry_odoo_dir = /home/odoo/odoo/
    sentry_startup_message = true
