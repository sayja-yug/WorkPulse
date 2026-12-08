#!/usr/bin/env bash
# Exit on error
set -o errexit

echo "Installing production python dependencies..."
pip install --upgrade pip
pip install -r requirements/production.txt

echo "Collecting static files..."
python manage.py collectstatic --no-input

# Free Render services have no pre-deploy hook. Paid deployments can move
# these commands to pre-deploy and set RUN_DB_SETUP_IN_BUILD=false.
if [ "${RUN_DB_SETUP_IN_BUILD:-true}" = "true" ]; then
    python manage.py migrate --noinput
    python manage.py init_system
fi

echo "Backend build completed successfully!"
