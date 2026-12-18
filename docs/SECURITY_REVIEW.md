# Revisión de seguridad v1 — NIST / ISO 27001

Fecha: 2026-12-17 · Alcance: rama `chore/v1-hardening` (Django + Ninja, multitenant).

Marcos de referencia:

- **NIST SP 800-218 (SSDF)**: prácticas PO, PS, PW, RV.
- **NIST SP 800-63B**: autenticación y gestión de sesiones.
- **ISO/IEC 27001:2022, Anexo A**: controles tecnológicos 8.x y organizacionales 5.x.

Verificación al cierre: `ruff` 0, `mypy` 0, `pytest` 214/214, Playwright 12/12,
`pip-audit` y `npm audit` sin vulnerabilidades conocidas.

## Hallazgos corregidos

| # | Severidad | Hallazgo | Corrección | NIST | ISO 27001 |
|---|---|---|---|---|---|
| 1 | Crítica | `ensure_superuser` corre en cada arranque y crea o resetea `admin@example.com` / `admin` también en producción | En producción exige `SUPERUSER_PASSWORD` y lo valida con los validadores de Django. Sin la variable, no crea ningún superusuario. Una contraseña existente solo se rota con `SUPERUSER_RESET_PASSWORD=1` | 800-63B 5.1.1 · SSDF PW.9 | 5.17, 8.2 |
| 2 | Alta | El cambio de estado de ítems por API tomaba `request.user` (anónimo con token), así que cualquier token actuaba como `admin` | El actor sale de `request.auth`; un usuario sin rol queda sin permisos | SSDF PW.5 | 5.15, 8.3 |
| 3 | Alta | Resolución de tenant duplicada e inconsistente: unas vistas priorizaban el host y otras el usuario | Un solo `tenancy.current_tenant()`: el superusuario no tiene scope y el staff queda siempre atado a su propio tenant | SSDF PW.1 | 8.3 |
| 4 | Alta | Sin límite de intentos de login (web ni API) | Bloqueo de 15 min tras 5 fallos por email+IP; la API responde 429 | 800-63B 5.2.2 | 8.5 |
| 5 | Alta | 95 CVE conocidas en Django 6.0.5, Pillow, sqlparse, urllib3, certifi, pydantic-settings y webob, más 1 en npm | Django 6.0.11, Pillow 13.0.0 y demás versiones corregidas; `npm audit fix` | SSDF RV.1, PW.4 | 8.8 |
| 6 | Media | Tokens de API sin vencimiento | Expiran a las `API_TOKEN_TTL_HOURS` (por defecto 720); un token vencido se borra | 800-63B 7.2 | 8.5 |
| 7 | Media | Los logins exitosos y fallidos no quedaban auditados | Señales de auth → `AuditLog` (`auth.login`, `auth.logout`, `auth.login_failed`) | SSDF PO.5 | 8.15 |
| 8 | Media | Los seeds de demo borran datos y crean usuarios con contraseñas conocidas, y podían correr en producción | `refuse_in_production()` en todos los `seed*` | SSDF PO.5 | 8.31 |
| 9 | Media | `ALLOWED_HOSTS=["*"]` por defecto, cuando el tenant se resuelve por host | Check de despliegue `gourmet.E001` en `manage.py check --deploy` | SSDF PW.9 | 8.9 |
| 10 | Media | La CSP bloqueaba el script de tema inline y 5 handlers `onclick`/`onsubmit`: los confirm de borrado no aparecían | Nonce de CSP para el script de tema; `ui-actions.js` con `data-confirm` / `data-print` | SSDF PW.5 | 8.28 |
| 11 | Media | `inventory_list` usaba `tenant` sin definir (500 al crear o editar insumos) | Variable definida con `current_tenant()` | SSDF PW.7 | 8.28 |
| 12 | Media | Endpoints públicos (`get_category`, `get_table`, …) daban 500 al leer `request.auth` sin autenticar | Uso de `current_tenant()` con `getattr` | SSDF PW.7 | 8.28 |
| 13 | Baja | La navbar mostraba a todo el staff enlaces que luego daban 403 | Enlaces según rol (mínimo privilegio en la interfaz) | — | 5.15 |
| 14 | Baja | `500.html` heredaba de `base.html` (consultas a la base y `{% url %}`), así que podía fallar al mostrar un error | Página 500 autónoma | — | 8.16 |
| 15 | Baja | Sesión de 2 semanas en terminales POS compartidas | `SESSION_COOKIE_AGE` de 12 h | 800-63B 7.2 | 8.5 |
| 16 | Alta | Zona horaria `UTC`: el corte diario cerraba a las 7 p. m. hora Colombia y las validaciones de fecha se corrían 5 h | `TIME_ZONE` configurable, `America/Bogota` por defecto | SSDF PW.7 | 8.17 |
| 17 | Media | IP del cliente tomada de `REMOTE_ADDR`: detrás de un proxy todos comparten IP (bloqueo de login y límites aplicarían a todos) | `client_ip()` con `TRUSTED_PROXY_HOPS`; ignora entradas de `X-Forwarded-For` escritas por el cliente | 800-63B 5.2.2 | 8.5, 8.15 |
| 18 | Media | Reservas públicas anónimas | Límite de 5/hora por IP contado en base de datos (vale con varios workers), validación de fecha/teléfono/personas, aviso Ley 1581, 404 si el módulo está apagado | SSDF PW.1 | 5.34, 8.26 |
| 19 | Alta | Endpoints de división de cuenta (`/api/orders/{id}/splits`) sin filtro de tenant: con un token de un restaurante se podían ver, crear y pagar divisiones de órdenes de otro | `_own_order()` devuelve 404 si la orden no es del tenant del usuario | SSDF PW.1 | 8.3 |
| 20 | Media | Tokens de API guardados en claro (un volcado de la BD daba acceso) | Se guarda solo el SHA-256; el token se entrega una vez al iniciar sesión. Los tokens previos se invalidan en la migración | 800-63B 5.1.1.2 | 8.24 |
| 21 | Media | El detalle de orden creaba y reutilizaba un token de API por usuario para llamadas del navegador | La API de órdenes acepta la sesión del personal con CSRF; la vista ya no crea tokens | SSDF PW.5 | 8.5 |
| 22 | Media | Checkout QR anónimo sin límite | Máximo 6 pedidos QR por mesa cada 10 minutos, contado en BD | SSDF PW.1 | 8.6 |

## Controles que ya estaban bien

- Cookies `HttpOnly` y `SameSite=Lax`. En producción: `Secure`, HSTS de 1 año con preload y redirección a HTTPS (ISO 8.24).
- CSP activa (`default-src 'self'`), `nosniff` y CSRF en todas las vistas de sesión.
- `SECRET_KEY` aleatoria generada con `goodconf`, `DEBUG=False` por defecto y throttling de Ninja en la API.
- Tokens generados con `secrets.token_hex(32)`. Contraseñas con los validadores de Django (largo mínimo 8, contraseñas comunes, solo numéricas).
- Imágenes de menú con `ImageField`, lista blanca de extensiones (sin SVG) y límite de 2 MB.
- Django Admin restringido a superusuarios. Las queries de servicios filtran por tenant, con un test de aislamiento del corte de caja.

## Riesgo residual y recomendaciones

| Riesgo | Recomendación | Referencia |
|---|---|---|
| ~~La caché `LocMemCache` es por proceso~~ **Resuelto:** `REDIS_URL` comparte entre workers el bloqueo de login, el contador de PIN y el throttling (probado con gunicorn de 4 workers: bloquea en el 6.º intento). Riesgo residual aceptado: si Redis cae, se degrada a conteo por proceso durante el corte (log + `/-/cache/` = `degraded`) en vez de bloquear el POS | Monitorear `/-/cache/`; `gourmet.W003` avisa si producción no tiene `REDIS_URL` | ISO 8.5 |
| Los íconos SVG de badges se sirven desde `/media/`; abiertos directamente ejecutarían scripts | Servir `/media/` con `Content-Security-Policy: sandbox` o sanear el SVG al subirlo (solo los sube el superadmin) | ISO 8.28 |
| Un usuario no superusuario sin tenant ve datos sin scope (modo de un solo tenant) | En despliegues multitenant, hacer obligatorio `tenant` para el staff | ISO 8.3 |
| ~~Sin MFA para superadmin~~ **Resuelto:** en producción los superusuarios necesitan un código TOTP (app autenticadora) para el sitio, el Django admin y `POST /api/auth/login` (`otp`); códigos únicos con protección contra reuso, 10 códigos de recuperación guardados como SHA-256, bloqueo tras 5 fallos y tokens API previos revocados al activar. Riesgo residual: el secreto TOTP se guarda en claro en la base de datos (necesario para verificar) | Restringir los respaldos de la base; `manage.py reset_mfa <email>` si se pierde el teléfono y los códigos | 800-63B AAL2 · ISO 8.5 |
| `style-src 'unsafe-inline'` en la CSP (hay unos 800 `style=""`) | Migrar estilos inline a clases de Tailwind de forma gradual | ISO 8.28 |
| No hay escaneo de dependencias en CI | `pip-audit` y `npm audit` en CI; Renovate ya está configurado | SSDF RV.1 · ISO 8.8 |
