"""Gunicorn configuration sized to keep PostgreSQL connections bounded.

Render loads this file automatically from the backend directory.
Connection formula per web instance:
    max_web_db_conns = workers * threads
Default (1 worker x 4 threads = 4 connections/instance) leaves ample headroom
on managed free/starter PostgreSQL plans alongside migrations and workers.
Override via WEB_CONCURRENCY / GUNICORN_THREADS when upgrading database tiers.
"""
import os

workers = int(os.environ.get('WEB_CONCURRENCY', '1'))
threads = int(os.environ.get('GUNICORN_THREADS', '4'))
timeout = int(os.environ.get('GUNICORN_TIMEOUT', '60'))
graceful_timeout = int(os.environ.get('GUNICORN_GRACEFUL_TIMEOUT', '30'))
keepalive = int(os.environ.get('GUNICORN_KEEPALIVE', '5'))
max_requests = int(os.environ.get('GUNICORN_MAX_REQUESTS', '1000'))
max_requests_jitter = int(os.environ.get('GUNICORN_MAX_REQUESTS_JITTER', '100'))
