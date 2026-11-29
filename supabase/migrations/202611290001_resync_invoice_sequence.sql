-- Keep the legacy global sequence ahead of both invoice history sources.
-- The POS allocates per organization under an advisory transaction lock,
-- while this sequence remains safe for migrations and external SQL clients.
select setval(
    'public.factura_numero_seq',
    greatest(
        coalesce((select max(factura) from public.ventas), 0),
        coalesce((select max(factura) from public.sale_operations), 0),
        1
    ),
    true
);
