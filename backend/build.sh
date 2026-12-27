#!/usr/bin/env bash
# Exit on error
set -o errexit

echo "Installing production python dependencies..."
pip install --upgrade pip
pip install -r requirements/production.txt

echo "Collecting static files..."
python manage.py collectstatic --no-input

# Deployment must never seed data. Apply schema changes separately before release.
python manage.py migrate --check

echo "Backend build completed successfully!"
