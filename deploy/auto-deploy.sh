#!/bin/bash
# Автоматично обновяване от GitHub. Пуска се от posledna-deploy.timer.
# Инсталира се като копие в /usr/local/sbin, за да не се изпълнява като root
# код направо от хранилището.
#
# 1. git fetch; ако няма нов commit в main — край.
# 2. fast-forward към новия commit (ако на сървъра има локални промени — спира).
# 3. pip install, ако requirements.txt е сменен.
# 4. Тестовете (на SQLite, без Redis, с localhost в ALLOWED_HOSTS). Ако паднат — връща стария commit
#    и не опитва същия commit пак.
# 5. migrate, collectstatic, рестарт на posledna и проверка, че отговаря.
set -euo pipefail

APP=/srv/posledna
BRANCH=main
STATE=/var/lib/posledna-deploy
APP_USER=posledna
PORT=8010  # портът на daphne от posledna.service

mkdir -p "$STATE"
exec 9>"$STATE/lock"
flock -n 9 || exit 0

cd "$APP"
as_app() { runuser -u "$APP_USER" -- "$@"; }
with_env() { as_app bash -c 'set -a; . ./.env; set +a; exec "$@"' _ "$@"; }

as_app git fetch -q origin "$BRANCH"
OLD=$(as_app git rev-parse HEAD)
NEW=$(as_app git rev-parse "origin/$BRANCH")
[ "$OLD" = "$NEW" ] && exit 0

if [ -f "$STATE/failed" ] && [ "$(cat "$STATE/failed")" = "$NEW" ]; then
    exit 0  # този commit вече е пропаднал на тестовете
fi

echo "Нов commit: ${OLD:0:7} -> ${NEW:0:7} ($(as_app git log -1 --format=%s "$NEW"))"

if ! as_app git merge -q --ff-only "origin/$BRANCH"; then
    echo "ГРЕШКА: не става fast-forward (има ли локални промени в $APP?)"
    exit 1
fi

if ! as_app git diff --quiet "$OLD" "$NEW" -- requirements.txt; then
    echo "requirements.txt е сменен -> pip install"
    as_app .venv/bin/pip install -q -r requirements.txt
fi

echo "Тестове..."
if ! with_env env DB_ENGINE=sqlite REDIS_URL= ALLOWED_HOSTS=localhost,127.0.0.1,testserver .venv/bin/python -m pytest -q -p no:cacheprovider > "$STATE/last-tests.log" 2>&1; then
    tail -20 "$STATE/last-tests.log"
    echo "ГРЕШКА: тестовете паднаха, връщам ${OLD:0:7}"
    as_app git reset -q --hard "$OLD"
    as_app .venv/bin/pip install -q -r requirements.txt
    echo "$NEW" > "$STATE/failed"
    exit 1
fi
tail -1 "$STATE/last-tests.log"

with_env .venv/bin/python manage.py migrate --noinput
with_env .venv/bin/python manage.py collectstatic --noinput -v 0

HOST=$(grep -E '^ALLOWED_HOSTS=' .env | cut -d= -f2 | cut -d, -f1)
systemctl restart posledna
for _ in $(seq 1 15); do
    sleep 1
    code=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $HOST" -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$PORT/" || true)
    if [ "$code" = "200" ]; then
        rm -f "$STATE/failed"
        echo "Готово: ${NEW:0:7} работи"
        exit 0
    fi
done
echo "ГРЕШКА: след рестарта сайтът не отговаря с 200 (последно: $code)"
exit 1
