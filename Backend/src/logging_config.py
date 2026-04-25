import logging
import logging.config


def setup_logging(level: int | None = None) -> None:
	"""Configure application logging so our module loggers emit INFO by default.

	Uvicorn configures its own loggers, but our package loggers (e.g. services)
	need a root/handler setup to print their info messages.
	Also ensure uvicorn access logs (HTTP method/path) are visible.
	"""
	logging.config.dictConfig(
		{
			"version": 1,
			"disable_existing_loggers": False,
			"formatters": {
				"default": {
					"format": "%(asctime)s %(levelname)s [%(name)s] %(message)s",
				},
				"access": {
					# Uvicorn already formats access log messages; keep simple prefix
					"format": "%(asctime)s %(levelname)s [%(name)s] %(message)s",
				},
			},
			"handlers": {
				"console": {
					"class": "logging.StreamHandler",
					"level": "DEBUG",
					"formatter": "default",
				},
				"access_console": {
					"class": "logging.StreamHandler",
					"level": "INFO",
					"formatter": "access",
				},
			},
			"loggers": {
				# Let uvicorn keep its own configuration but ensure handlers are attached
				"uvicorn": {"level": "INFO", "handlers": ["console"], "propagate": False},
				"uvicorn.error": {"level": "INFO", "handlers": ["console"], "propagate": False},
				"uvicorn.access": {"level": "INFO", "handlers": ["access_console"], "propagate": False},
			},
			"root": {
				"level": (logging.getLevelName(level) if isinstance(level, int) else "INFO"),
				"handlers": ["console"],
			},
		}
	)
