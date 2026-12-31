"""Safety guards blocking demo/destructive management commands in unsafe environments."""
import os

from django.conf import settings
from django.core.management.base import CommandError

LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1', ''}
ALLOWED_TEST_SETTINGS = {
    'config.settings.testing',
    'config.settings.testing_postgres',
    'config.settings.testing_redis',
}


def require_safe_local_environment(command_name, *, require_confirm=False, confirmed=False):
    """Raise CommandError before any write if running against a non-local or production environment."""
    settings_mod = os.environ.get('DJANGO_SETTINGS_MODULE', '').strip().lower()
    if 'production' in settings_mod:
        raise CommandError(
            f'Refusing to run "{command_name}" with production settings ({settings_mod}).'
        )

    db_cfg = settings.DATABASES.get('default', {})
    engine = (db_cfg.get('ENGINE') or '').lower()
    host = (db_cfg.get('HOST') or '').strip().lower()
    if 'sqlite' not in engine and host not in LOOPBACK_HOSTS:
        raise CommandError(
            f'Refusing to run "{command_name}" against non-loopback database host {host!r}.'
        )

    if not settings.DEBUG and settings_mod not in ALLOWED_TEST_SETTINGS:
        raise CommandError(
            f'Refusing to run "{command_name}" when DEBUG=False outside test settings.'
        )

    if require_confirm and not confirmed:
        raise CommandError(
            f'"{command_name}" is destructive. Re-run with --confirm to proceed on this local database.'
        )
