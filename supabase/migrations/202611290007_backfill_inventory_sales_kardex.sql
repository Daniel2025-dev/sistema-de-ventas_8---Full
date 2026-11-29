-- Reconstruct the ledger for active historical sales without changing current
-- stock. Current stock is already the authoritative post-sale balance.
with sold as (
    select v.organization_id, v.product_id, sum(v.cantidad)::integer as quantity
    from ventas v
    where v.product_id is not null
    group by v.organization_id, v.product_id
)
update inventory_movements opening
set quantity = opening.quantity + sold.quantity,
    balance_after = opening.balance_after + sold.quantity
from sold
where opening.organization_id=sold.organization_id
  and opening.product_id=sold.product_id
  and opening.reference_type='migracion';

with sale_lines as (
    select v.organization_id, v.product_id, v.operation_id,
           min(v.factura) as factura,
           sum(v.cantidad)::integer as quantity,
           max(coalesce(v.lote, '')) as lot,
           max(coalesce(v.fecha_vencimiento, '')) as expiry_date
    from ventas v
    where v.product_id is not null and v.operation_id is not null
    group by v.organization_id, v.product_id, v.operation_id
), running as (
    select sale_lines.*,
           sum(quantity) over (
               partition by organization_id, product_id
               order by factura, operation_id
               rows between unbounded preceding and current row
           )::integer as cumulative_quantity,
           sum(quantity) over (
               partition by organization_id, product_id
           )::integer as total_quantity
    from sale_lines
)
insert into inventory_movements
    (organization_id, product_id, movement_type, quantity, balance_after,
     lot, expiry_date, reference_type, reference_id)
select running.organization_id, running.product_id, 'salida', running.quantity,
       inventory.stock + running.total_quantity - running.cumulative_quantity,
       running.lot, running.expiry_date, 'venta_historica', running.operation_id::text
from running
join inventario inventory
  on inventory.organization_id=running.organization_id
 and inventory.id=running.product_id
on conflict do nothing;
