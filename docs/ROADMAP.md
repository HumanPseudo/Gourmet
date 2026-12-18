# Roadmap: Gourmet → SIESA

Estado al 2026-12-17: **Fase 1 completa** (el envío automático por API pasa a Fase 4), **Fase 5 (multi-tenant) casi
completa**, Fases 2–4 con bases parciales. El plan de cierre está al final.

| Fase | Avance |
|---|---|
| 1 — POS completo | 32/32 |
| 2 — Gestión de negocio | 23/28 |
| 3 — Back office | 19/19 |
| 4 — Integraciones | 6/14 |
| 5 — Multi-tenant | 19/20 |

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
- [x] Hash de tokens API, límite al checkout QR, IDOR en división de cuenta
- [x] Filas sin tenant: 404 para el personal, prohibidas en producción y verificadas al arrancar
- [x] Redis en producción: límites de login/PIN/API compartidos entre workers, con degradación por proceso si Redis cae
- [x] MFA (TOTP) para superadmin: web, Django admin y API, con códigos de recuperación

---

## Fase 1 — POS Completo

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

### 1.3 Reservas ✅

- [x] CRUD de reservas (fecha, hora, personas, mesa)
- [x] Vista calendario de reservas
- [x] Recordatorios: cola "Por recordar" (hoy y mañana) con WhatsApp en un clic
- [x] Link público para reservas online (`/reservar/<slug>/`, límite por IP, aviso Ley 1581)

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

## Fase 2 — Gestión de Negocio

### 2.1 Reportes y Dashboard

- [x] Dashboard principal: ventas por rango de fechas (día, semana, mes)
- [x] Top 10 platos más vendidos
- [x] Ventas por mesero (la orden guarda quién la abre)
- [x] Ventas por categoría
- [x] Horas pico
- [x] Margen de ganancia por plato (costo de receta)
- [x] Exportar ventas a CSV
- [x] Corte de caja con pagos por medio y cuadre ventas vs. pagos
- [x] Exportar ventas a Excel (.xlsx)
- [x] Exportar ventas a PDF (mismos datos y totales que el CSV)

### 2.2 Multi-sucursal

La empresa ya es el tenant (ver Fase 5). Falta el nivel sucursal dentro de una empresa.

- [x] Modelo Company (Tenant) con datos aislados por empresa
- [x] Modelo Sucursal dentro de la empresa (cada empresa arranca con "Principal"; el superadmin crea más)
- [x] Datos aislados por sucursal: mesas, órdenes, caja, reservas, rockola y personal; menú, clientes y promociones compartidos
- [x] Vista consolidada: dashboard y exportaciones con "Todas" y ventas por sucursal
- [x] Permisos por sucursal: usuario de una sede o de todas (selector en la barra)
- [x] Links públicos por sede: pedidos, pantalla de cola y reservas
- [x] Stock de inventario por sucursal: cocina, compras, ajustes y mínimos por sede; insumos, recetas y costo promedio compartidos; traslados entre sedes
- [x] Menú compartido con disponibilidad y precio por sucursal (POS, QR, link y API)

### 2.3 Clientes y Fidelización ✅

- [x] Modelo Cliente (nombre, teléfono único por tenant, email); se crea solo desde reservas o al asignarlo en la orden
- [x] Historial de pedidos y reservas por cliente
- [x] Puntos de fidelidad: se ganan al cerrar la orden y se canjean como descuento (tasas globales o por tenant)
- [x] Clientes frecuentes (por visitas y por gasto)
- [x] Notas y alergias (las alergias salen en la comanda de cocina)
- [x] Borrado de datos personales del cliente (Ley 1581)

### 2.4 Promociones y Descuentos

- [x] Descuentos por porcentaje (ítem) o monto fijo (orden)
- [x] Happy hour (descuento por horario, también cruzando medianoche)
- [x] Descuento por día de la semana
- [x] Cupones (código, vigencia, tope de usos); una sola promoción por orden, la mayor
- [x] Sistema de promociones: condiciones (todas deben cumplirse) + un beneficio
  - Beneficios: %, monto fijo, compra X lleva Y (2x1, 3x2, segunda a mitad, producto distinto), combo a precio fijo
  - Condiciones: horario/días, vigencia, cupón, tope de usos, cliente frecuente, acción del cliente confirmada por el mesero (seguir en redes, reseña), mínimo de personas (combo parche), gasto mínimo, canal (caja/QR), semana de cumpleaños
- [x] Descuento por cliente frecuente (promoción con mínimo de visitas)

---

## Fase 3 — Back Office

### 3.1 Compras y Proveedores ✅

- [x] Modelo Proveedor (nombre, contacto, NIT, teléfono)
- [x] Órdenes de compra (borrador → pedida → recibida/cancelada), envío por WhatsApp, sugerencia desde stock bajo
- [x] Recepción de mercancía (cantidad y costo reales; suma stock y registra movimiento)
- [x] Historial de compras por proveedor
- [x] Costo promedio ponderado de ingredientes (dispara la alerta de alza)

### 3.2 Costos y Recetas mejorado

Base existente: costo por insumo (`InventoryItem.cost_price`) y recetas por producto.


- [x] Costo real por plato (ingredientes + mano de obra): minutos de preparación por producto × hora de cocina (promedio de cocineros × carga prestacional `PAYROLL_LABOR_LOAD`, 1,52)
- [x] Margen de ganancia por plato
- [x] Alerta cuando el costo de un insumo sube (30 días, con platos afectados)
- [x] Sugerencia de precio de venta (costo de receta / 30 %)
- [x] Waste tracking (merma): cancelar un ítem listo registra movimiento `waste` con motivo

### 3.3 Nómina básica ✅

- [x] Modelo Empleado (mesero, cocinero, cajero, otro), con o sin usuario del sistema
- [x] Turnos y horarios semanales
- [x] Registro de horas con PIN (pantalla Marcar) y corrección auditada
- [x] Liquidación básica (salario proporcional + horas extra sobre 42 h/semana), exportable a Excel
- [x] Propinas por empleado (según quién abrió la orden)

### 3.4 Cuentas por cobrar/pagar ✅

- [x] Venta a crédito con cupo por cliente y abonos
- [x] Cuentas por pagar a proveedores (plazo en días, vencimiento por compra, pagos)
- [x] Recordatorios de pago por WhatsApp desde la cartera
- [x] Estado de cuenta con saldo corrido (clientes y proveedores)

---

## Fase 4 — Integraciones

### 4.1 Canales de venta

- [ ] Pedidos por WhatsApp (bot básico)
- [ ] Recordatorios de reserva enviados automáticamente (API de WhatsApp/SMS)
- [ ] Pedidos por Instagram DM
- [ ] Integración con Rappi/DiDi (API)
- [x] Link de pedidos para redes sociales (`/pedir/<slug>/`: recoger o domicilio, llega a cocina a nombre del cliente, límite por IP, aviso Ley 1581, QR descargable, botón de WhatsApp)

### 4.2 Pagos

- [ ] QR Nequi/Daviplata
- [ ] Pasarela de pago (Stripe/MercadoPago)
- [ ] Pago con tarjeta (terminal física)
- [x] Pago por transferencia registrado como medio de pago
- [x] QR para transferencia (imagen del banco + datos de cuenta en cobro, orden y comprobante)

### 4.3 Hardware

- [x] Impresora de recibos térmica 80 mm (comprobante y comanda vía navegador)
- [ ] Impresión directa ESC/POS
- [x] Pantalla de cocina (KDS continuo por estados)
- [x] Display público de pedidos en cola (`/cola/<token>/` para TV: turno diario + primer nombre, en preparación / listos; URL secreta rotable; turno también en comprobante, KDS y estado del link)

---

## Fase 5 — Multi-tenant / White-label

### 5.1 Evaluación de arquitectura

- [x] Estrategia elegida: `tenant_id` compartido
- [x] Modelo Tenant y FK `tenant` en los modelos de negocio
- [x] Resolución de tenant por dominio/subdominio, usuario y selección de superadmin
- [x] Migración desde single-tenant (FK nullable, datos existentes sin tenant)

### 5.2 Identidad y marca por cliente

- [x] Logo por tenant (prefijo `tenants/<slug>/`)
- [x] Favicon (logo del tenant o uno por defecto)
- [x] Color de marca por tenant (variables CSS)
- [x] Tipografía por tenant (lista cerrada de pares de Google Fonts)
- [x] Nombre comercial y NIT por tenant
- [x] Comprobante y QR con nombre/NIT del tenant
- [ ] Idioma por tenant (i18n) y formatos de moneda/fecha/número

### 5.3 Configuración operativa por cliente

- [x] Auto-cierre configurable por tenant
- [x] Hub de configuración (`/pos/configuracion/`: marca y pagos, operación, motivos de merma, reglas de menú por categoría, accesos a canales; régimen tributario por tenant editable solo por el superadmin)
- [x] Menú, precios y disponibilidad por tenant
- [x] Roles por tenant
- [x] Módulos activables por tenant (feature flags) y panel de plataforma

### 5.4 Aislamiento y seguridad

- [x] Scoping por tenant en middleware y servicios (`current_tenant`)
- [x] Prueba de aislamiento del corte de caja
- [x] Pruebas de fuga para todos los módulos (barrido de URLs con dos tenants + guard central)
- [x] Almacenamiento de imágenes por tenant (`tenants/<slug>/`; requiere un subdominio por tenant para el QR público)

---

## Plan de cierre

Orden propuesto, de mayor valor y menor costo a mayor costo. Estimaciones para una
persona con el código actual.

| # | Bloque | Ítems | Días |
|---|---|---|---|
| 1 | Reportes que faltan | ✅ (queda PDF) | — |
| 2 | Cierre Fase 1 y 5 | 1.3 link público de reservas y recordatorios por email; comprobante con marca del tenant; logo/colores por tenant; pruebas de fuga por módulo; imágenes por tenant | 4–5 |
| 3 | Costos y merma | 3.2 costo y margen por plato, alerta de costo, precio sugerido, merma como movimiento de inventario con motivo | 3 |
| 4 | Clientes y promociones | 2.3 modelo Cliente, historial, frecuentes, notas/alergias, puntos; 2.4 happy hour, día de la semana, cupones, 2x1/combos, descuento a frecuentes | 6–8 |
| 5 | Compras y cuentas | 3.1 proveedores, órdenes de compra, recepción, costo promedio; 3.4 crédito, cuentas por pagar, estado de cuenta | 6–8 |
| 6 | Personal | 3.3 empleados, turnos, horas, propinas por empleado, liquidación básica | 4–5 |
| 7 | Multi-sucursal | 2.2 sucursal dentro del tenant, permisos, vista consolidada, menú compartido | 5–7 |
| 8 | Integraciones | 4.1 link de pedidos, WhatsApp, Rappi/DiDi; 4.2 QR Nequi/Daviplata, pasarela; 4.3 ESC/POS, display de cola | 10+ (depende de APIs externas) |

Bloques 1–3: ~2 semanas y dejan Fases 1, 2.1, 3.2 y 5 completas.
Bloques 4–7: ~4–5 semanas más. Bloque 8 depende de credenciales y contratos de terceros.

Fuera de alcance hasta que un cliente sea responsable de INC/IVA: DEE POS ante DIAN.

Decisión del equipo (2026-12-17): multi-sucursal (bloque 7) e integraciones externas
(bloque 8) quedan fuera del piloto. Se priorizan con lo que pida el restaurante en su
primer mes; las integraciones dependen de cuentas y contratos de terceros.

## Resumen visual

```text
FASE 1: POS Completo         →  Competitivo con SIESA
FASE 2: Gestión de Negocio   →  Inteligencia de negocio
FASE 3: Back Office          →  Control financiero
FASE 4: Integraciones        →  Omnicanal
FASE 5: Multi-tenant         →  Un producto, muchos clientes
```

**Tiempo restante estimado:** ~6–7 semanas sin integraciones externas.
