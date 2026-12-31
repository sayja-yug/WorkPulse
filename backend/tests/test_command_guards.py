"""Phase 6.06 destructive/demo command guards and deployment script hygiene tests."""
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import User
from common.command_guards import require_safe_local_environment

pytestmark = pytest.mark.django_db
REPO_ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.mark.parametrize('cmd', [
    'clean_slate',
    'seed_demo_data',
    'seed_role_accounts',
    'seed_trinetra',
])
def test_commands_refuse_production_settings_before_writes(monkeypatch, cmd):
    user = User.objects.create_user(email=f'keep-{cmd}@guard.test')
    monkeypatch.setenv('DJANGO_SETTINGS_MODULE', 'config.settings.production')
    with pytest.raises(CommandError, match='production'):
        call_command(cmd)
    assert User.objects.filter(pk=user.pk).exists()


@pytest.mark.parametrize('cmd', [
    'clean_slate',
    'seed_demo_data',
    'seed_role_accounts',
    'seed_trinetra',
])
def test_commands_refuse_remote_database_host_before_writes(settings, cmd):
    settings.DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'HOST': 'dpg-remote.oregon-postgres.render.com',
            'NAME': 'prod',
        }
    }
    with pytest.raises(CommandError, match='non-loopback'):
        require_safe_local_environment(cmd)


def test_clean_slate_requires_explicit_confirm_even_locally():
    user = User.objects.create_user(email='keep-local@guard.test')
    with pytest.raises(CommandError, match='--confirm'):
        call_command('clean_slate')
    assert User.objects.filter(pk=user.pk).exists()


def test_guard_blocks_debug_false_outside_test_settings(monkeypatch, settings):
    settings.DEBUG = False
    monkeypatch.setenv('DJANGO_SETTINGS_MODULE', 'config.settings.development')
    with pytest.raises(CommandError, match='DEBUG=False'):
        require_safe_local_environment('seed_demo_data')


def test_deployment_scripts_never_seed_demo_data_or_wipe():
    forbidden = ('seed_demo_data', 'seed_role_accounts', 'seed_trinetra', 'clean_slate')
    for rel in ('backend/build.sh', 'backend/Dockerfile', 'render.yaml', 'docker-compose.yml'):
        path = REPO_ROOT / rel
        if not path.exists():
            continue
        text = path.read_text(encoding='utf-8')
        for token in forbidden:
            assert token not in text, f'{rel} must not invoke {token}'
