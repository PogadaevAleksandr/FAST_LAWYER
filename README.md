# Структура проекта

```
urist2/
├── backend/
│   ├── accounts/
│   │   ├── migrations/
│   │   ├── admin.py
│   │   ├── apps.py
│   │   ├── models.py
│   │   ├── serializers.py
│   │   ├── tests.py
│   │   ├── urls.py
│   │   └── views.py
│   ├── config/
│   │   ├── asgi.py
│   │   ├── settings.py
│   │   ├── urls.py
│   │   └── wsgi.py
│   ├── core/
│   │   ├── management/
│   │   │   └── commands/
│   │   │       ├── check_er.py
│   │   │       ├── reset_demo_slots.py
│   │   │       └── seed_demo.py
│   │   ├── migrations/
│   │   ├── admin.py
│   │   ├── apps.py
│   │   ├── models.py
│   │   ├── permissions.py
│   │   ├── serializers.py
│   │   ├── tests.py
│   │   ├── urls.py
│   │   ├── utils.py
│   │   └── views.py
│   ├── .dockerignore
│   ├── Dockerfile
│   ├── entrypoint.sh
│   ├── manage.py
│   └── requirements.txt
├── frontend/
│   ├── public/
│   │   └── logo.png
│   ├── src/
│   │   ├── Api/
│   │   │   └── index.js
│   │   ├── components/
│   │   │   ├── LawyerList.jsx
│   │   │   ├── Layout.jsx
│   │   │   └── SlotCalendar.jsx
│   │   ├── pages/
│   │   │   ├── Admin.jsx
│   │   │   ├── Dashboard.jsx
│   │   │   ├── LawyerDashboard.jsx
│   │   │   ├── LawyerProfile.jsx
│   │   │   ├── LawyerRegisterPage.jsx
│   │   │   ├── LoginPage.jsx
│   │   │   ├── NotFound.jsx
│   │   │   ├── Problems.jsx
│   │   │   └── RegisterClientPage.jsx
│   │   ├── routes/
│   │   │   └── PrivateRoute.jsx
│   │   ├── utils/
│   │   │   └── formatPrice.js
│   │   ├── App.jsx
│   │   ├── main.jsx
│   │   └── styles.css
│   ├── .dockerignore
│   ├── Dockerfile
│   ├── eslint.config.js
│   ├── index.html
│   ├── nginx.conf
│   ├── package-lock.json
│   ├── package.json
│   └── vite.config.js
├── .env.example
├── .gitattributes
├── .gitignore
├── docker-compose.yml
└── README.md
```

## Проверка ER-схемы

Команда сверяет фактическую базу с моделями и ER-схемой презентации:

```powershell
docker compose exec backend python manage.py check_er
```

Проверяются таблицы и поля, связи и их кардинальность (`1:N`, `1:1`, `M:N`),
частичный unique-индекс активной записи на слот, уникальность отзыва и
регистрация моделей в админке. Если есть расхождение — команда завершится
с кодом 1 и покажет, что именно не совпало.
