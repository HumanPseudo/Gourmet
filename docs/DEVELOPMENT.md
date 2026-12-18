# 🐱 Flujo de Desarrollo - Gourmet

## Ramas

```
master ← producción (protegida, no se puede push directo)
  ↑
staging ← integración (PRs aquí primero)
  ↑
feat/*, fix/* ← desarrollo (branches individuales)
```

## Flujo paso a paso

### 1. Crear una feature branch desde staging

```bash
bash scripts/dev-flow.sh feat "agregar categoría de postres"
```

Esto crea `feat/agregar-categoria-de-postres` desde `staging`.

### 2. Hacer cambios

```bash
# Editar archivos...
git add .
git commit -m "feat(menu): agregar categoría de postres"
```

### 3. Push y PR hacia staging

```bash
git push -u origin feat/agregar-categoria-de-postres
gh pr create --base staging --title "feat(menu): agregar categoría de postres"
```

### 4. Code review y merge a staging

- Revisar el PR
- Merge cuando esté listo

### 5. Deploy a producción

Cuando staging esté estable:
```bash
gh pr create --base master --title "release: v1.x.x" --body "Deploy staging → master"
```

### Deploy en Dokploy

El stack de Dokploy usa `compose.yaml` y su `.env`. Para producción, el `.env` debe
definir `DJANGO_ENV=production`, `SECRET_KEY`, `ALLOWED_HOSTS` y
`CSRF_TRUSTED_ORIGINS` como listas JSON con el dominio real:

```dotenv
DJANGO_ENV=production
ALLOWED_HOSTS=["gourmet.chomelo.org"]
CSRF_TRUSTED_ORIGINS=["https://gourmet.chomelo.org"]
CORS_ALLOWED_ORIGINS=["https://gourmet.chomelo.org"]
```

`compose.yaml` incluye un servicio `redis` (solo caché, sin persistencia, 64 MB con
`volatile-ttl`) y `REDIS_URL` apunta a él por defecto. Para un Redis gestionado, define
`REDIS_URL=rediss://:clave@host:puerto/0`; para desactivarlo, `REDIS_URL=` vacío
(el deploy avisará con `gourmet.W003`). Estado: `GET /-/cache/`.

En producción el superusuario debe configurar la verificación en dos pasos en su
primer ingreso (QR para la app autenticadora y 10 códigos de recuperación). Si pierde
el teléfono y los códigos: `docker compose exec app python manage.py reset_mfa <email>`.
`MFA_SUPERUSER=false` la desactiva (no recomendado); en desarrollo está apagada.

`compose.yaml` reenvía esas variables al contenedor; si falta `ALLOWED_HOSTS`, el
`check --deploy` del entrypoint falla con `gourmet.E001` y el contenedor no arranca.
`SUPERUSER_PASSWORD` debe quedar vacío salvo que se quiera crear o rotar el
superusuario; si se define, debe pasar la validación de contraseñas de Django.

El dominio `gourmet.chomelo.org` se expone mediante el Cloudflare Tunnel del host,
con `ingress` hacia `http://localhost:8000`. El servicio `app` debe seguir
publicando el puerto `8000`; no hace falta una ruta adicional en Traefik.

## Commits

Formato convencional (requerido):
```
tipo(ámbito): descripción
```

Tipos:
- `feat` — nueva funcionalidad
- `fix` — corrección de bug
- `docs` — documentación
- `style` — formato (no afecta código)
- `refactor` — reestructurar código
- `test` — agregar/corregir tests
- `chore` — tareas de mantenimiento

Ejemplos:
```
feat(orders): agregar descuentos
fix(tax): corregir cálculo INC 8%
docs: actualizar guía de instalación
```

## Comandos útiles

```bash
# Verificar protección de master
bash scripts/protect-master.sh

# Ver PRs abiertos
gh pr list

# Ver diff de un PR
gh pr diff <number>

# Merge PR
gh pr merge <number> --squash
```

## Reglas

1. ❌ **NUNCA** hacer push directo a `master`
2. ✅ Siempre crear PR hacia `staging` primero
3. ✅ Usar formato convencional en commits
4. ✅ Pasar linting antes de commitear (pre-commit hooks)
5. ✅ Tests deben pasar antes de merge
