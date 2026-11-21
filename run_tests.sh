#!/usr/bin/env bash
# Run the test suite against the real databases, inside the Docker network.
#
#   ./run_tests.sh                     all tests
#   ./run_tests.sh -v                  one line per test
#   ./run_tests.sh -p 'test_consistency.py'  only the matching files
#
# The tests use the test databases only: a temporary schema in the PostgreSQL
# database disease_wiki_test and temporary collections in the MongoDB database
# disease_wiki_test, both removed afterwards. The wiki's own data is untouched.
set -euo pipefail
cd "$(dirname "$0")"

echo "Starting the databases..."
docker compose up -d --wait postgres mongo

psql() { docker compose exec -T postgres psql -U 2003 -d disease_wiki -X -At "$@"; }

if [ -z "$(psql -c "SELECT 1 FROM pg_database WHERE datname = 'disease_wiki_test'")" ]; then
    echo "Creating the PostgreSQL test database..."
    psql -c "CREATE DATABASE disease_wiki_test" >/dev/null
fi

# The test variables point at the test databases, and the application defaults
# are pointed there too, so even an unexpected use of them cannot reach the
# wiki's data. The PostgreSQL URL is derived inside the container to keep the
# password out of this script.
echo "Running the tests..."
docker compose run --rm --build \
    --volume "$PWD/tests:/app/tests:ro" \
    --workdir /app \
    --env TEST_MONGODB_URI=mongodb://mongo:27017 \
    --env MONGODB_DATABASE=disease_wiki_test \
    --env MONGODB_COLLECTION=unused_default \
    data-import sh -c '
        DATABASE_URL="${DATABASE_URL%/*}/disease_wiki_test"
        export DATABASE_URL TEST_DATABASE_URL="$DATABASE_URL"
        exec python -m unittest discover -s tests "$@"
    ' run_tests.sh "$@"
