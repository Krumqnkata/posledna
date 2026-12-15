# Последна

Онлайн мултиплейър игра с карти в стила на Crazy Eights за 2–10 души. Играе се в браузъра на компютър и телефон, целият интерфейс е на български. Има админ панел за управление и статистика.

Визията е изцяло собствена и е вдъхновена от шевиците: ромб с бод в центъра на всяка карта, собствена шарка (бод) за всеки цвят, осмолъчка от четирите цвята на картите „Смяна на цвят“ и символ за всеки цвят (● червено, ▲ жълто, ■ зелено, ★ синьо), така че цветовете се различават и при цветна слепота. Всичко е SVG, без картинки. Името е на едно място: `GAME_NAME` и `GAME_SHOUT` в `config/settings.py`.

Играе се и без профил. С профил (потребител и парола, без имейл) се пазят статистиката, историята на игрите, аватарът и личните настройки на всяко устройство.

## Технологии

- Python 3.11+, Django 5, Django Channels (WebSockets), Daphne
- channels-redis в продукция; InMemoryChannelLayer локално (само един процес)
- Игрите се играят в паметта на процеса (`game/rooms.py`, речник по код), а снимка на всяка стая се записва в базата след всяка промяна, така че стаите оцеляват при рестарт
- MySQL/MariaDB на сървъра, SQLite за разработка и тестове
- Админ: Django admin с django-unfold
- Фронтенд: чист HTML, CSS и JavaScript (ES модули), без build стъпка; картите са SVG
- Шрифтове: Unbounded и Golos Text, сервирани локално (SIL OFL)
- Тестове: pytest, pytest-django, channels `WebsocketCommunicator`

## Структура

```
config/            settings.py, asgi.py (http + websocket), urls.py
game/
  engine.py        чиста логика на правилата (без Django)
  deck.py          тесте от 108 карти, разбъркване, теглене
  bot.py           бот (лесен и нормален)
  rooms.py         стаи в паметта, asyncio.Lock за всяка стая, ботове, таймер, повторно свързване
  consumers.py     AsyncJsonWebsocketConsumer: валидация, ограничение на скоростта
  routing.py       ws/room/<code>/
  services.py      запис на резултати и снимки на стаи, профили, филтър за имена и чат
  prefs.py         лични настройки: стойности по подразбиране и валидация
  forms.py         регистрация, профил, изтриване на профил
  account_views.py вход, регистрация, профил, настройки, /api/prefs/
  models.py        GameSettings, GameRecord, PlayerResult, PlayerStats, BannedName, Profile, RoomSnapshot
  admin.py         Unfold админ, табло, „Активни стаи“
  views.py         начален екран, стая, класация, API за създаване на стая
  templates/game/, static/game/
templates/admin/   табло и страница „Активни стаи“
deploy/            примерен systemd service и Apache VirtualHost
tests/             test_engine.py, test_consumers.py, test_views.py, test_accounts.py
```

## Локално стартиране

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # сложи SECRET_KEY и DEBUG=True
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

`daphne` е първо в `INSTALLED_APPS`, затова `runserver` върви през ASGI и поддържа WebSocket. Отвори http://localhost:8000, а админа на http://localhost:8000/admin/.

Без `REDIS_URL` се ползва `InMemoryChannelLayer`, което работи само в един процес. Без `DB_ENGINE=mysql` се ползва SQLite (`db.sqlite3`).

Стаите се възстановяват от базата при първото обръщение след рестарт (включително след автоматичното презареждане на `runserver`). Всички играчи получават 60 секунди да се върнат, преди бот да поеме вместо тях. Ако никой не се върне за 10 минути, стаята се изтрива.

За игра от няколко устройства в една мрежа: `python manage.py runserver 0.0.0.0:8000` и добави IP адреса на компютъра в `ALLOWED_HOSTS`.

### Тестове

```bash
pytest
```

- `tests/test_engine.py`: всяко правило без Django (съвпадения, теглене, специални карти, оспорване на +4, „Последна!“ и хващане, ново тесте от купчината, точкуване, трупане, 7-0, скачане извън ред, теглене до карта, таймер) плюс симулация на стотици произволни игри, при която тестето винаги остава 108 уникални карти.
- `tests/test_consumers.py`: WebSocket протоколът, скриване на ръцете, невалидни ходове, валидация на име и чат, ограничение на скоростта, повторно свързване с токен, бот вместо офлайн играч, смяна на домакина, затваряне от админ, изтриване на празни стаи, цяла игра срещу ботове до запис в базата.
- `tests/test_views.py`: страниците, класацията и админ панела.
- `tests/test_accounts.py`: регистрация (вкл. имена с кирилица, различаващи се само по главни букви), лични настройки, правила за собствените стаи, профил и изтриване, статистика по акаунт и по гост, влизане в стая с профил и от друго устройство, оцеляване на стая след рестарт, изтриване на снимката при затваряне.

## Игра без код: „Бърза игра“ и отворени стаи

Не е нужен нито профил, нито код от приятел.

- **Бърза игра** (`POST /api/quick/`): слага те в чакаща публична бърза стая с непознати (първо в най-пълната) или прави нова. Ако до 20 секунди не се съберат 4 играчи, празните места се пълнят с ботове и играта тръгва сама. Ако се съберат 4 души, тръгва след 3 секунди. Домакинът може да започне и по-рано. Бързите стаи винаги имат таймер за хода (30 s, ако в правилата е изключен), за да не блокира някой непознат играта.
- **Отворени стаи** (`GET /api/public-rooms/`): на началната страница се виждат публичните стаи в лобито, в които има поне един човек на линия и свободно място. Списъкът се опреснява на всеки 5 секунди. Започнала игра изчезва от списъка.
- Всяка стая е частна по подразбиране. Домакинът я прави публична с превключвателя „Публична стая“ в лобито.

Времената се сменят в `config/settings.py`: `GAME_QUICK_WAIT`, `GAME_QUICK_TARGET`, `GAME_QUICK_TIMER`.

## Акаунти и настройки

- `/registraciya/`, `/vhod/`, `/profil/`, `/profil/redaktirai/`, `/profil/parola/`, `/profil/iztrii/`, `/igrach/<id>/` (публичен профил), `/nastroyki/`.
- Регистрираният играч влиза в стая с името и аватара от профила си и се връща на мястото си и от друго устройство. Гост не може да ползва име на регистриран играч.
- Класацията пази регистрираните по профил, а гостите по име (отбелязани като „гост“).
- Лични настройки: тема (тъмна, светла, като системата), размер на картите, цвят на масата, гръб на картите, висок контраст, сила на звука и отделни звуци, скорост на анимациите (или без), подреждане на ръката, потвърждение преди ход, автоматично „Последна!“, правила по подразбиране за собствените стаи. Гостите ги пазят в браузъра, регистрираните в профила.

## WebSocket протокол

Адрес: `/ws/room/<CODE>/`. Всички съобщения са JSON с поле `type`.

Клиент към сървър:

| type | полета |
|---|---|
| `join` | `name`, `token?` (от localStorage за повторно свързване) |
| `start`, `new_round`, `new_game` | само домакинът |
| `play_card` | `card_id`, `chosen_color?` (`red`/`yellow`/`green`/`blue`), `target_id?` (при 7 с правило 7-0) |
| `draw`, `pass`, `call_uno`, `challenge` | — |
| `catch` | `player_id` |
| `settings` | `settings: {target_score, turn_timer, stacking, seven_zero, jump_in, draw_until_playable, challenge}` |
| `visibility` | `public: true/false` (само домакинът) |
| `chat` | `text` (до 200 символа) |
| `add_bot` / `remove_bot` / `kick` | `level` / `player_id` (само домакинът, в лобито) |
| `leave` | — |

Сървър към клиент: `joined` (`player_id`, `token`), `state` (пълното състояние, видимо за конкретния играч, с поле `version`), `event` (`kind`, `text` и данни за анимации и лога), `error` (`message` на български), `closed`, `kicked`.

Сървърът е единственият източник на истината. Всеки играч получава само своята ръка, за другите се праща само броят карти. Невалиден ход, изпратен дори ръчно от конзолата, връща `error` и не променя нищо.

## Правила

Пълното тесте е 108 карти. Раздават се по 7. Първата карта се обръща; ако е „+4“, връща се в тестето. Ако първата карта е специална, ефектът ѝ важи за първия играч. При „Смяна на цвят“ като първа карта първият играч може да пусне каквато и да е карта.

Точкуване: числата носят стойността си, „Пропусни“/„Обърни“/„+2“ по 20, картите за смяна на цвят по 50. Играта е до 500 точки (настройва се).

Уточнения:
- Оспорване на +4 (включено по подразбиране): ако е изиграна нечестно, нарушителят тегли 4, а оспорващият играе нормално. Ако оспорването е неуспешно, оспорващият тегли 6 и губи хода. Когато оспорването е изключено, сървърът изобщо не позволява нечестна „+4“.
- При трупане оспорването е възможно само срещу единична „+4“ (не срещу натрупани).
- „Последна!“ може да се натисне при 2 карти (предварително) или при 1 карта, преди някой да те хване. Хващането важи, докато следващият играч не е изиграл или изтеглил.
- При 7-0 след размяна на ръцете никой не може да бъде хванат за непредупредена последна карта.

## Админ панел

На `/admin/`, само за staff потребители, на български.

- Табло: активни стаи, играчи онлайн, игри днес и тази седмица, графика на игрите по дни.
- „Активни стаи“ (`/admin/active-rooms/`): данни направо от паметта; бутон „Затвори стаята“ и изпращане на системно съобщение.
- Изиграни игри и резултати с филтри по дата и брой играчи, търсене по име, резултатите inline.
- Статистика на играчи с сортиране по победи, точки и процент победи.
- Настройки по подразбиране (singleton): точки, таймер, домашни правила, максимален брой стаи, съобщение на началния екран.
- Забранени думи: филтър за имена (отказва) и чат (заменя със звездички).

## Внедряване на Debian

Примерът е за поддомейн `game.example.com` и папка `/srv/posledna`.

### 1. Пакети, Redis и MySQL

```bash
sudo apt update
sudo apt install python3 python3-venv python3-dev build-essential pkg-config default-libmysqlclient-dev \
    redis-server apache2 certbot python3-certbot-apache
sudo systemctl enable --now redis-server
```

MySQL или MariaDB (`sudo apt install mariadb-server`, ако още нямаш). Базата трябва да е с `utf8mb4`, заради кирилицата и емоджитата в аватарите:

```sql
CREATE DATABASE posledna CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'posledna'@'localhost' IDENTIFIED BY 'силна-парола';
GRANT ALL PRIVILEGES ON posledna.* TO 'posledna'@'localhost';
FLUSH PRIVILEGES;
```

### 2. Код и виртуална среда

```bash
sudo adduser --system --group --home /srv/posledna posledna
sudo -u posledna -H bash
cd /srv/posledna
# копирай проекта тук (git clone или rsync)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Попълни `.env`:

```
SECRET_KEY=<дълъг случаен низ: python3 -c "import secrets;print(secrets.token_urlsafe(50))">
DEBUG=False
ALLOWED_HOSTS=game.example.com
CSRF_TRUSTED_ORIGINS=https://game.example.com
REDIS_URL=redis://127.0.0.1:6379/0
DB_ENGINE=mysql
DB_NAME=posledna
DB_USER=posledna
DB_PASSWORD=силна-парола
DB_HOST=127.0.0.1
DB_PORT=3306
```

После:

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py collectstatic --noinput
exit
```

### 3. systemd service за daphne

Копирай `deploy/posledna.service` в `/etc/systemd/system/` и провери пътищата. Важно е да върви **един процес** daphne, защото стаите са в паметта му.

```bash
sudo cp deploy/posledna.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now posledna
sudo systemctl status posledna
```

### 4. Apache като reverse proxy с HTTPS

```bash
sudo a2enmod proxy proxy_http proxy_wstunnel headers ssl rewrite
sudo cp deploy/apache-vhost.conf /etc/apache2/sites-available/posledna.conf
# смени game.example.com с твоя поддомейн
sudo certbot certonly --apache -d game.example.com
sudo a2ensite posledna
sudo apachectl configtest && sudo systemctl reload apache2
```

`/ws/` отива към WebSocket на daphne, `/static/` се сервира директно от Apache, всичко останало е HTTP към daphne.

### Обновяване

```bash
cd /srv/posledna && sudo -u posledna git pull
sudo -u posledna .venv/bin/pip install -r requirements.txt
sudo -u posledna .venv/bin/python manage.py migrate
sudo -u posledna .venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart posledna
```

Рестартът не губи текущите игри: стаите се възстановяват от базата и играчите се връщат, като презаредят страницата. Връзките все пак прекъсват за няколко секунди, затова е добре първо да изпратиш системно съобщение от „Активни стаи“.

### Автоматично обновяване

Сървърът може сам да проверява GitHub на всеки 2 минути и да се обновява при нов commit в `main`. Преди рестарта пуска тестовете (на SQLite, без Redis): ако паднат, връща предишния commit и не опитва същия пак.

```bash
sudo install -m 755 /srv/posledna/deploy/auto-deploy.sh /usr/local/sbin/posledna-auto-deploy
sudo cp /srv/posledna/deploy/posledna-deploy.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now posledna-deploy.timer
```

Скриптът се копира в `/usr/local/sbin`, защото върви като root: така нов commit не може сам да смени какво се изпълнява с root права. Ако промениш `deploy/auto-deploy.sh`, повтори първия ред.

- Лог: `journalctl -u posledna-deploy -n 50`
- Кога е следващата проверка: `systemctl list-timers posledna-deploy.timer`
- Провери веднага: `sudo systemctl start posledna-deploy`
- Изход от последните тестове: `/var/lib/posledna-deploy/last-tests.log`
- Спиране: `sudo systemctl disable --now posledna-deploy.timer`

## Шрифтове

Unbounded (заглавия и числата по картите) и Golos Text (текст) се сервират от нашия сървър, от `game/static/game/fonts/`, само с кирилица и латиница (около 140 KB). Към Google не се правят заявки. И двата шрифта са под SIL Open Font License 1.1; лицензите са в същата папка (`OFL-*.txt`) и трябва да останат до файловете.

## Сигурност

- `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS` и `REDIS_URL` идват от `.env`.
- WebSocket връзките минават през `AllowedHostsOriginValidator`.
- До 10 съобщения в секунда от клиент; при упорито превишаване връзката се затваря.
- Име до 16 символа, чат до 200, съобщение до 4 KB; контролни символи се махат.
- Целият вход се валидира на сървъра: типове, стойности, чий е редът, дали картата е в ръката и дали може да се изиграе.

## Лиценз

Copyright (C) 2026 Krumqnkata

Кодът е под [GNU General Public License v3.0](LICENSE): можеш да го ползваш, променяш и разпространяваш, но всяко разпространено копие или производна работа трябва също да е под GPL-3.0 и с отворен код.

Изключение са шрифтовете в `game/static/game/fonts/` (Unbounded и Golos Text): те са на техните автори и са под SIL Open Font License 1.1 (`OFL-*.txt` в същата папка).
