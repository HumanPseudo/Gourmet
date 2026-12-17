# 🐱 Roadmap: Gourmet → SIESA

## MVP piloto (decidido 2026-12-17)

Piloto con restaurante pequeño **sin INC ni IVA** (< 3.500 UVT): no requiere DEE POS.

- [x] Régimen sin impuestos: `TAX_RESPONSIBLE=false` → ítems nuevos con 0%
- [x] Agotado: `is_available=False` bloquea la venta (POS, API, QR) y deshabilita el botón
- [x] Comprobante de venta no fiscal (sin "Factura", sin CUFE falso, total por línea)
- [x] Corte de caja por fecha de cierre: pagos por medio + cuadre ventas vs. pagos
- [x] `Invoice` protegido (`PROTECT`) — base para DEE POS futuro
- [x] E2E `tests/e2e/golden-path.spec.ts` como puerta de release

Fuera del MVP: todo lo que sigue sin marcar abajo. DEE POS entra cuando un cliente
sea responsable de INC/IVA.

## v1 estable (2026-12-17)

- [x] Suite en verde: ruff, mypy, pytest (214) y Playwright (12)
- [x] Revisión de seguridad NIST/ISO: ver `docs/SECURITY_REVIEW.md`
- [x] Dependencias sin vulnerabilidades conocidas (pip-audit, npm audit)
- [ ] Pendiente: hash de tokens API, Redis en producción, MFA superadmin

---

## Fase 1 — POS Completo (2-3 semanas)

Funcionalidades POS que SIESA tiene y Gourmet necesita para ser competitivo:

### 1.1 División de cuentas ✅

- [x] Split de cuenta por items o por porcentaje
- [x] Múltiples pagos por mesa (efectivo, tarjeta, QR)
- [x] UI para seleccionar qué items van en cada cuenta

### 1.2 Planos de mesa visual ✅

- [x] Editor drag-and-drop de layouts de restaurante
- [x] Vista de piso con mesas coloreadas (libre/ocupada/reservada)
- [x] Click en mesa → ver orden activa
- [x] Asignar mesas a meseros

### 1.3 Reservas

- [x] CRUD de reservas (fecha, hora, personas, mesa)
- [x] Vista calendario de reservas
- [ ] Recordatorios automáticos
- [ ] Link público para reservas online

### 1.4 Autogestión (QR por mesa) ✅

- [x] QR único por mesa que abre menú en el celular
- [x] Cliente ve menú, hace pedido, paga desde su celular
- [x] Pedido llega directo a la cocina (KDS)
- [x] Sin app descargable, todo web

### 1.5 Menú mejorado ✅

- [x] Fotos de platos (upload con validación de formato/tamaño, storage Supabase-ready)
- [x] Badges de producto (vegetariano / picante / nuevo) con icono SVG obligatorio
- [x] Variantes y complementos (grupos de opciones, mínimos/máximos, precio delta)
- [x] Opciones condicionales (ej. queso extra solo en doble/triple carne)
- [x] Menú por día/semana (specials por categoría con reglas de disponibilidad)
- [x] Disponibilidad en tiempo real (agotado manual + reglas por categoría)
- [x] Productos sin preparación (bandera requires_preparation: pending → served)

### 1.6 Ciclo de vida de orden y cuenta unificada ✅

- [x] Cliente consulta el estado de su pedido en vivo (Recibido / Preparando / Listo /
      Entregado)
- [x] Cliente modifica o cancela items mientras estén pendientes
- [x] Listado "Mis pedidos" por sesión con cuenta unificada de la mesa
- [x] Motor de transiciones por rol con efectos de inventario (deduct/reverse)
- [x] KDS continuo (pending/preparing/ready en una sola grilla, sin botón de servir)
- [x] Panel de mesero "Para entregar" + modal en POS (entregar, modificar, cancelar con
      motivo)
- [x] Varias cuentas abiertas por mesa; total de mesa = suma de cuentas
- [x] Cobro individual por cuenta o de toda la mesa; pago paralelo a los estados
- [x] Cierre bloqueado con items sin servir; auto-cierre configurable tras pago+servido
- [x] Mesa sticky en POS al refrescar; mover orden solo como acción explícita

---

## Fase 2 — Gestión de Negocio (2-3 semanas)

### 2.1 Reportes y Dashboard

- [x] Dashboard principal: ventas por rango de fechas (día, semana, mes)
- [x] Top 10 platos más vendidos
- [ ] Ventas por mesero
- [ ] Ventas por categoría
- [ ] Horas pico
- [ ] Margen de ganancia por plato
- [x] Exportar ventas a CSV
- [x] Corte de caja con pagos por medio y cuadre ventas vs. pagos
- [ ] Exportar a Excel/PDF

### 2.2 Multi-sucursal

Base multitenant (empresa) ya existe: datos aislados por tenant, módulos por tenant y
panel de plataforma. Falta el nivel sucursal dentro de una empresa.


- [ ] Modelo Company/Sucursal
- [ ] Datos aislados por sucursal
- [ ] Vista consolidada (todas las sucursales)
- [ ] Permisos por sucursal
- [ ] Menú compartido o por sucursal

### 2.3 Clientes y Fidelización

- [ ] Modelo Cliente (nombre, teléfono, email, dirección)
- [ ] Historial de pedidos por cliente
- [ ] Puntos de fidelidad (configurable)
- [ ] Clientes frecuentes (top spenders)
- [ ] Notas sobre preferencias/alergias

### 2.4 Promociones y Descuentos

- [ ] Descuentos por porcentaje o monto fijo
- [ ] Happy hour (descuento por horario)
- [ ] Descuento por día de la semana
- [ ] Cupones (código de descuento)
- [ ] 2x1,组合 combos
- [ ] Descuento por cliente frecuente

---

## Fase 3 — Back Office (2-3 semanas)

### 3.1 Compras y Proveedores

- [ ] Modelo Proveedor (nombre, contacto, NIT)
- [ ] Órdenes de compra
- [ ] Recepción de mercancía
- [ ] Historial de compras por proveedor
- [ ] Costo promedio de ingredientes

### 3.2 Costos y Recetas mejorado

- [ ] Costo real por plato (ingredientes + mano de obra)
- [ ] Margen de ganancia por plato
- [ ] Alerta cuando el costo sube
- [ ] Sugerencia de precio de venta
- [ ] Waste tracking (merma)

### 3.3 Nómina básica

- [ ] Modelo Empleado (mesero, cocinero, cajero)
- [ ] Turnos y horarios
- [ ] Registro de horas trabajadas
- [ ] Liquidación básica (salario + horas extra)
- [ ] Propinas separadas

### 3.4 Cuentas por cobrar/pagar

- [ ] Facturación a crédito (clientes frecuentes)
- [ ] Cuentas por pagar a proveedores
- [ ] Recordatorios de pago
- [ ] Estado de cuenta

---

## Fase 4 — Integraciones (1-2 semanas)

### 4.1 Canales de venta

- [ ] Pedidos por WhatsApp (bot básico)
- [ ] Pedidos por Instagram DM
- [ ] Integración con Rappi/DiDi (API)
- [ ] Link de pedidos para redes sociales

### 4.2 Pagos

- [ ] QR Nequi/Daviplata
- [ ] Pasarela de pago (Stripe/MercadoPago)
- [ ] Pago con tarjeta (terminal física)
- [ ] QR QR Code para transferencia

### 4.3 Hardware

- [ ] Impresora de recibos (térmica)
- [ ] Pantalla de cocina (KDS mejorado)
- [ ] Display para mostrar pedidos en cola

---

## Fase 5 — Multi-tenant / White-label (evaluación previa)

### 5.1 Evaluación de arquitectura

- [ ] Comparar estrategias: tenant_id compartido vs schema por tenant vs DB por tenant
- [ ] Definir modelo Tenant/Company y clave de aislamiento
- [ ] Resolución de tenant: subdominio, path o header
- [ ] Plan de migración desde el single-tenant actual

### 5.2 Identidad y marca por cliente

- [ ] Logo, favicon e imágenes propias (bucket/prefix por tenant)
- [ ] Colorimetría y tipografía por tenant (theming con variables CSS)
- [ ] Textos y nombre de marca configurables
- [ ] Idioma por tenant (i18n) y formatos de moneda/fecha/número

### 5.3 Configuración operativa por cliente

- [ ] Hub de configuración (auto-cierre, motivos de merma, impuestos, reglas de menú)
- [ ] Menú, precios y disponibilidad por tenant
- [ ] Roles y permisos por tenant
- [ ] Feature flags por tenant

### 5.4 Aislamiento y seguridad

- [ ] Scoping de queries por tenant (manager + middleware)
- [ ] Pruebas de fuga de datos entre tenants
- [ ] Almacenamiento de imágenes aislado por tenant

---

## Resumen visual

```text
FASE 1: POS Completo         →  Competitivo con SIESA
FASE 2: Gestión de Negocio   →  Inteligencia de negocio
FASE 3: Back Office          →  Control financiero
FASE 4: Integraciones        →  Omnicanal
FASE 5: Multi-tenant         →  Un producto, muchos clientes
```

**Tiempo estimado total:** 8-11 semanas

## Prioridad del usuario

¿Por dónde empezar? Opciones:

1. Fase 1 (lo más urgente para competir)
2. Fase 2 (lo que más valor da al negocio)
3. Lo que tú creas mejor
