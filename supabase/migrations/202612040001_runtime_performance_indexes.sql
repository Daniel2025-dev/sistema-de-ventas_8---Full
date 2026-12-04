begin;

-- Hot paths shared by every tenant.  Every index starts with organization_id
-- so lookups stay isolated and efficient as more stores are added.
create index if not exists caja_org_estado_id_idx
    on public.caja (organization_id, estado, id desc);

create index if not exists ventas_org_fecha_id_idx
    on public.ventas (organization_id, fecha, id desc);

create index if not exists inventory_movements_org_product_id_idx
    on public.inventory_movements (organization_id, product_id, id desc);

create index if not exists proveedores_org_nombre_idx
    on public.proveedores (organization_id, nombre);

create index if not exists categorias_org_nombre_idx
    on public.categorias (organization_id, nombre);

create index if not exists sucursal_org_nombre_idx
    on public.sucursal (organization_id, nombre);

create index if not exists impuestos_org_nombre_idx
    on public.impuestos (organization_id, nombre);

create index if not exists pedidos_org_id_idx
    on public.pedidos (organization_id, id desc);

create index if not exists gastos_org_fecha_id_idx
    on public.gastos (organization_id, fecha, id desc);

commit;
