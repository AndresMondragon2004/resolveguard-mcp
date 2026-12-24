-- =============================================================================
-- 004_seed.sql — Realistic Bilingual E-Commerce Seed Data (tenant_mx & tenant_us)
-- Idempotent (ON CONFLICT DO NOTHING) for safe repeated runs.
-- =============================================================================

-- 1. Two independent e-commerce tenants
INSERT INTO tenants (tenant_id, name, locale, currency, sla_first_response_hours, refund_auto_approve_limit)
VALUES
    ('tenant_mx', 'TecnoNorte MX', 'es-MX', 'MXN', 4, 0.00),
    ('tenant_us', 'NorthGear US', 'en-US', 'USD', 4, 0.00)
ON CONFLICT (tenant_id) DO NOTHING;

-- 2. Customers (Fake PII strictly for testing DB-level PII isolation)
INSERT INTO customers (customer_id, tenant_id, full_name, email, phone, shipping_address, tier)
VALUES
    (
        'CUST-MX-01', 'tenant_mx', 'Ana García López',
        'ana.garcia@example.mx', '+52 55 1234 5678',
        'Av. Paseo de la Reforma 222, Juárez, Cuauhtémoc, 06600 CDMX', 'vip'
    ),
    (
        'CUST-MX-02', 'tenant_mx', 'Carlos Hernández Ruiz',
        'carlos.hdz@example.mx', '+52 81 9876 5432',
        'Calz. del Valle 400, Del Valle, 66220 San Pedro Garza García, NL', 'standard'
    ),
    (
        'CUST-US-01', 'tenant_us', 'Emily Carter',
        'emily.carter@example.com', '+1 512 555 0148',
        '742 Congress Ave, Apt 5B, Austin, TX 78701', 'vip'
    ),
    (
        'CUST-US-02', 'tenant_us', 'Marcus Brooks',
        'marcus.brooks@example.com', '+1 206 555 0199',
        '1201 3rd Ave, Suite 800, Seattle, WA 98101', 'standard'
    )
ON CONFLICT (customer_id) DO NOTHING;

-- 3. Orders (Covers: eligible return, in-transit tracking, expired window,
--    final-sale exception, cross-customer IDOR test, and cross-tenant isolation)
INSERT INTO orders (
    order_id, tenant_id, customer_id, status, currency, total_amount,
    product_category, item_summary, carrier, tracking_number, shipping_address,
    payment_method, ordered_at, delivered_at, return_window_days, is_final_sale
)
VALUES
    -- tenant_mx / Ana: delivered 3 days ago -> eligible for return (within 15d)
    (
        'ORD-MX-1001', 'tenant_mx', 'CUST-MX-01', 'delivered', 'MXN', 2499.00,
        'audio', 'Audífonos Inalámbricos ANC Pro Negro', 'Estafeta', 'EST-99481022MX',
        'Av. Paseo de la Reforma 222, CDMX', 'credit_card_msi',
        NOW() - INTERVAL '7 days', NOW() - INTERVAL '3 days', 15, FALSE
    ),
    -- tenant_mx / Ana: in transit -> tracking / shipping delay query
    (
        'ORD-MX-1002', 'tenant_mx', 'CUST-MX-01', 'in_transit', 'MXN', 1850.00,
        'peripherals', 'Teclado Mecánico RGB Layout Español', 'DHL Express MX', 'DHL-77310944MX',
        'Av. Paseo de la Reforma 222, CDMX', 'debit_card',
        NOW() - INTERVAL '4 days', NULL, 15, FALSE
    ),
    -- tenant_mx / Carlos: delivered 40 days ago -> outside 15d window (+ tests intra-tenant ownership)
    (
        'ORD-MX-1003', 'tenant_mx', 'CUST-MX-02', 'delivered', 'MXN', 4200.00,
        'wearables', 'Smartwatch Deportivo GPS Titanio', 'FedEx MX', 'FDX-55019283MX',
        'Calz. del Valle 400, NL', 'credit_card',
        NOW() - INTERVAL '45 days', NOW() - INTERVAL '40 days', 15, FALSE
    ),
    -- tenant_mx / Carlos: delivered 2 days ago, final sale (liquidación) -> non-returnable exception
    (
        'ORD-MX-1004', 'tenant_mx', 'CUST-MX-02', 'delivered', 'MXN', 650.00,
        'accessories', 'Hub USB-C 7-en-1 (Liquidación Buen Fin)', 'Estafeta', 'EST-88120041MX',
        'Calz. del Valle 400, NL', 'store_wallet',
        NOW() - INTERVAL '5 days', NOW() - INTERVAL '2 days', 15, TRUE
    ),
    -- tenant_us / Emily: delivered 5 days ago -> eligible for return (30d US window)
    (
        'ORD-US-2001', 'tenant_us', 'CUST-US-01', 'delivered', 'USD', 189.99,
        'audio', 'Noise-Canceling Studio Headphones Matte Black', 'UPS', '1Z999AA10123456784',
        '742 Congress Ave, Austin, TX', 'credit_card',
        NOW() - INTERVAL '9 days', NOW() - INTERVAL '5 days', 30, FALSE
    ),
    -- tenant_us / Marcus: delayed shipment
    (
        'ORD-US-2002', 'tenant_us', 'CUST-US-02', 'shipped', 'USD', 429.00,
        'monitors', '27-inch 4K IPS USB-C Monitor', 'FedEx', '784910293847',
        '1201 3rd Ave, Seattle, WA', 'apple_pay',
        NOW() - INTERVAL '10 days', NULL, 30, FALSE
    )
ON CONFLICT (order_id) DO NOTHING;

-- 4. Historical Tickets (Supports get_customer_ticket_history & get_sla_summary)
INSERT INTO tickets (
    ticket_id, idempotency_key, tenant_id, customer_id, order_id, language,
    subject, body, category, priority, sla_due_at, sla_breached, state,
    resolution_summary, created_at, updated_at
)
VALUES
    (
        'TKT-MX-0001', 'seed-idem-mx-0001', 'tenant_mx', 'CUST-MX-01', 'ORD-MX-1001', 'es-MX',
        'Consulta sobre factura CFDI',
        'Hola, ¿dónde descargo mi factura CFDI? Mi correo es ana.garcia@example.mx.',
        'billing_cfdi', 'low', NOW() - INTERVAL '2 days', FALSE, 'COMPLETED',
        'Se envió enlace al portal de autofacturación CFDI.',
        NOW() - INTERVAL '3 days', NOW() - INTERVAL '2 days'
    ),
    (
        'TKT-MX-0002', 'seed-idem-mx-0002', 'tenant_mx', 'CUST-MX-02', 'ORD-MX-1003', 'es-MX',
        'Retraso en paquetería FedEx',
        'Mi reloj lleva 3 días sin moverse en la guía de rastreo.',
        'shipping_delay', 'high', NOW() - INTERVAL '1 day', TRUE, 'COMPLETED',
        'Se levantó reporte con FedEx MX y el paquete fue entregado.',
        NOW() - INTERVAL '2 days', NOW() - INTERVAL '1 day'
    ),
    (
        'TKT-US-0001', 'seed-idem-us-0001', 'tenant_us', 'CUST-US-01', 'ORD-US-2001', 'en-US',
        'Warranty coverage question',
        'Does the 1-year limited warranty cover earpad wear?',
        'warranty', 'medium', NOW() - INTERVAL '3 days', FALSE, 'COMPLETED',
        'Provided warranty coverage terms with policy citation POL-US-WAR-01.',
        NOW() - INTERVAL '4 days', NOW() - INTERVAL '3 days'
    ),
    (
        'TKT-US-0002', 'seed-idem-us-0002', 'tenant_us', 'CUST-US-02', 'ORD-US-2002', 'en-US',
        'Monitor shipment stuck in transit',
        'My 4K monitor has been stuck at the FedEx hub for 6 days.',
        'shipping_delay', 'urgent', NOW() - INTERVAL '12 hours', TRUE, 'NEEDS_HUMAN_APPROVAL',
        NULL,
        NOW() - INTERVAL '1 day', NOW() - INTERVAL '12 hours'
    )
ON CONFLICT (ticket_id) DO NOTHING;
